"""Execution containment for project code.

Set ERGYNTH_CONTAINMENT=linux-namespace on a dedicated Linux worker with
unshare, prlimit, bubblewrap, user namespaces and /usr/bin/python3.
Qualify with ERGYNTH_REQUIRE_NAMESPACE=1 python3 -m unittest server.tests.test_namespace_runner.
Inputs are read-only. Use /tmp for scratch. This does not enforce a process
count or total disk quota. Apply worker-level cgroup and storage limits.
The default restricted-subprocess mode is for trusted jobs only.

Provides a restricted child-process runner where the host Python supports
subprocesses and POSIX resource limits (Linux CI/workers). It uses isolated
Python mode, a minimal environment with no parent secrets, a fresh temporary
working directory, wall-clock timeout with process-group kill and CPU/address/
file-size limits. This is process/resource containment, NOT a chroot/container:
absolute filesystem/network isolation is not claimed unless a stronger backend
is explicitly available. On iOS where subprocess is unavailable it fails closed
and reports no execution.
"""
from __future__ import annotations

import ntpath
import hashlib, json, os, shutil, signal, sys, tempfile, time

try:
    import subprocess  # type: ignore
    import resource  # type: ignore
except Exception:  # pragma: no cover - iOS/iPad Python
    subprocess = None  # type: ignore
    resource = None  # type: ignore

BACKEND = "restricted-subprocess"
_PROBE = {"done": False, "available": False, "reason": "not probed"}


def _probe():
    if _PROBE["done"]:
        return _PROBE["available"], _PROBE["reason"]
    _PROBE["done"] = True
    if subprocess is None:
        _PROBE["reason"] = "Python subprocess/resource modules unavailable on this device; untrusted code execution disabled"
        return False, _PROBE["reason"]
    try:
        p = subprocess.run([sys.executable, "-I", "-c", "pass"], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=3, close_fds=True)
        if p.returncode == 0:
            _PROBE["available"] = True; _PROBE["reason"] = None
        else:
            _PROBE["reason"] = "subprocess probe exited with code %s" % p.returncode
    except Exception as exc:
        _PROBE["reason"] = "subprocess execution unavailable on this platform: %s" % str(exc)[:120]
    return _PROBE["available"], _PROBE["reason"]


NAMESPACE = "linux-namespace"


def _namespace_command(root):
    # A fresh network namespace has no host interfaces or loopback listener.
    # Only expose the system runtime and the per-job read-only inputs.
    cmd = ["/usr/bin/unshare", "--user", "--map-root-user", "--net",
           "/usr/bin/bwrap", "--unshare-pid", "--unshare-ipc", "--unshare-uts",
           "--die-with-parent", "--cap-drop", "ALL",
           "--ro-bind", "/usr/lib", "/usr/lib", "--symlink", "usr/lib", "lib"]
    if os.path.isdir("/usr/lib64"):
        cmd += ["--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib64", "lib64"]
    return cmd + ["--ro-bind", "/usr/bin/python3", "/usr/bin/python3",
                  "--dev", "/dev", "--tmpfs", "/tmp", "--ro-bind", root, "/work",
                  "--chdir", "/work", "--", "/usr/bin/python3", "-ISB"]


def _namespace_probe():
    if not sys.platform.startswith("linux") or subprocess is None or resource is None:
        return False, "Linux subprocess and resource support required"
    if not os.access("/usr/bin/prlimit", os.X_OK):
        return False, "prlimit unavailable"
    try:
        with tempfile.TemporaryDirectory() as td:
            probe = subprocess.run(_namespace_command(td) + ["-c", "import sqlite3, unittest, socket"],
                                   env={"PATH": "/usr/bin:/bin"}, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=5)
        if probe.returncode:
            return False, probe.stderr[:180].decode("utf-8", "replace") or "namespace probe failed"
        return True, None
    except (OSError, subprocess.SubprocessError) as exc:
        return False, str(exc)[:180]


def status() -> dict:
    mode = os.environ.get("ERGYNTH_CONTAINMENT", BACKEND)
    if mode != BACKEND:
        ok, reason = _namespace_probe() if mode == NAMESPACE else (False, "unknown containment mode")
        return {"available": ok, "backend": NAMESPACE if ok else "unavailable",
                "os_containment": ok, "reason_unavailable": reason,
                "filesystem_boundary": "read-only runtime and workspace, private tmpfs" if ok else "no execution",
                "network_isolation": "private Linux network namespace" if ok else "no execution",
                "enforced_if_available": ["PID, IPC, UTS, mount, user and network namespaces",
                                          "resource limits", "minimal environment"] if ok else [],
                "note": "Linux namespace mode requires unshare, bubblewrap and system Python. No fallback."}

    available, reason = _probe()
    return {"available": available, "backend": BACKEND if available else "unavailable",
            "os_containment": False,
            "filesystem_boundary": "fresh temporary working directory (not chroot; absolute paths remain host-visible)" if available else "no execution",
            "network_isolation": "not enforced (no namespace backend qualified)",
            "enforced_if_available": ["isolated Python -I", "minimal environment excluding parent secrets",
                                      "wall-clock timeout with process-group termination", "CPU seconds limit",
                                      "address-space limit", "file-size limit", "temporary workspace cleanup"],
            "reason_unavailable": None if available else (reason or "unavailable"),
            "note": "Do not describe this as OS-level containment without container/namespace negative tests."}


def _limits(cpu_seconds: int, memory_mb: int, fsize_mb: int = 16):
    def _apply():
        try:
            os.setsid()
        except Exception:
            pass
        if resource is None:
            return
        try: resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_seconds), int(cpu_seconds)))
        except Exception: pass
        try:
            b = int(memory_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (b, b))
        except Exception: pass
        try:
            f = int(fsize_mb) * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_FSIZE, (f, f))
        except Exception:
            pass
    return _apply


def run_script(files: dict, script: str, *args: str, timeout: float = 10.0, memory_mb: int = 256,
               cpu_seconds: int = 8, max_output_bytes: int = 200_000,
               require_os_containment: bool = False) -> dict:
    max_output_bytes = max(0, min(int(max_output_bytes), 16 * 1024 * 1024))
    st = status()
    result = {"available": st["available"], "backend": st["backend"], "os_containment": st["os_containment"],
              "filesystem_boundary": st["filesystem_boundary"], "network_isolation": st["network_isolation"],
              "resource_limits": {"wall_timeout_seconds": float(timeout), "memory_mb": int(memory_mb),
                                  "cpu_seconds": int(cpu_seconds), "max_output_bytes": int(max_output_bytes)},
              "ran": False, "exit_code": None, "timed_out": False, "stdout": "", "stderr": "",
              "stdout_sha256": "", "stderr_sha256": "", "workspace_cleaned": False, "duration_ms": 0}
    if not st["available"]:
        result["reason"] = st["reason_unavailable"]
        return result
    if require_os_containment and not st.get("os_containment"):
        result["available"] = False
        result["reason"] = ("OS containment required for untrusted repository execution; "
                            "restricted-subprocess is not an OS boundary and no fallback is allowed")
        return result
    if not isinstance(files, dict) or script not in files:
        result["reason"] = "script not present in files"
        return result
    for path in files:
        if (not isinstance(path, str) or ntpath.splitdrive(path)[0] or chr(92) in path
                or chr(0) in path or any(part in ("", ".", "..") for part in path.split("/"))):
            result["reason"] = "unsafe workspace path"
            return result
    td = tempfile.mkdtemp(prefix="ergynth_contained_")
    t0 = time.monotonic()
    try:
        for path, content in files.items():
            p = path
            fp = os.path.join(td, p); os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as fh: fh.write(str(content))
        env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8",
               "PYTHONDONTWRITEBYTECODE": "1", "HOME": td, "TMPDIR": td, "LANG": "C.UTF-8"}
        cmd = [sys.executable, "-I", os.path.join(td, script)] + [str(a) for a in args]
        launch = {"start_new_session": True}
        if st["backend"] == NAMESPACE:
            env.update(HOME="/tmp", TMPDIR="/tmp")
            cmd = ["/usr/bin/prlimit", "--cpu=" + str(int(cpu_seconds)),
                   "--as=" + str(int(memory_mb) * 1024 * 1024), "--fsize=16777216", "--"]
            cmd += _namespace_command(td) + ["/work/" + script] + [str(a) for a in args]
        else:
            launch = {"preexec_fn": _limits(cpu_seconds, memory_mb)}
        # Keep untrusted output out of unbounded communicate() buffers.
        with tempfile.TemporaryFile() as stdout_file, tempfile.TemporaryFile() as stderr_file:
            proc = subprocess.Popen(cmd, cwd=td, env=env, stdin=subprocess.DEVNULL,
                                    stdout=stdout_file, stderr=stderr_file,
                                    close_fds=True, **launch)
            result["ran"] = True
            try:
                rc = proc.wait(timeout=float(timeout))
            except subprocess.TimeoutExpired:
                result["timed_out"] = True
                try: os.killpg(proc.pid, signal.SIGKILL)
                except OSError: proc.kill()
                proc.wait(timeout=2)
                rc = -9
            stdout_file.seek(0)
            stderr_file.seek(0)
            out = stdout_file.read(max_output_bytes)
            err = stderr_file.read(max_output_bytes)
        result["exit_code"] = rc
        stdout = (out or b"")[:max_output_bytes].decode("utf-8", "replace")
        stderr = (err or b"")[:max_output_bytes].decode("utf-8", "replace")
        result["stdout"] = stdout; result["stderr"] = stderr
        result["stdout_sha256"] = "sha256:" + hashlib.sha256(stdout.encode()).hexdigest()
        result["stderr_sha256"] = "sha256:" + hashlib.sha256(stderr.encode()).hexdigest()
        return result
    except Exception as exc:
        result["reason"] = type(exc).__name__ + ": " + str(exc)[:200]
        return result
    finally:
        result["duration_ms"] = int((time.monotonic() - t0) * 1000)
        shutil.rmtree(td, ignore_errors=True)
        result["workspace_cleaned"] = not os.path.exists(td)


def run_project_tests(conn, tenant_id: str, project_id: str, *, timeout: float = 20.0,
                      require_os_containment: bool = False) -> dict:
    """Execute Python unittest tests of a creation project in contained child process."""
    from . import creation
    p = creation.get_project(conn, tenant_id, project_id)
    files = p.get("files", {})
    test_files = [path for path in files if os.path.basename(path).lower().startswith("test") and path.endswith(".py")]
    if not test_files:
        return {"available": status()["available"], "ran": False, "passed": False, "reason": "no Python test files found",
                "execution_environment": status()["backend"]}
    # build a small runner inside the contained workspace
    runner = ("import sys, unittest\n"
              "loader = unittest.defaultTestLoader\n"
              "suite = loader.discover('.')\n"
              "res = unittest.TextTestRunner(verbosity=1).run(suite)\n"
              "print('TESTS_RUN', res.testsRun, 'FAILURES', len(res.failures), 'ERRORS', len(res.errors))\n"
              "sys.exit(0 if res.wasSuccessful() and res.testsRun > 0 else 1)\n")
    payload = dict(files); payload["__containment_runner__.py"] = runner
    res = run_script(payload, "__containment_runner__.py", timeout=timeout,
                     require_os_containment=require_os_containment)
    res["passed"] = bool(res.get("ran") and not res.get("timed_out") and res.get("exit_code") == 0)
    res["test_files"] = test_files
    res["execution_environment"] = res["backend"]
    res["note"] = res["filesystem_boundary"] + " / " + res["network_isolation"]
    return res
