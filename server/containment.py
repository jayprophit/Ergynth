"""Execution containment for untrusted project code (Wave 8 batch 9).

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


def status() -> dict:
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


def _workspace_path(path: str) -> str:
    """Require a canonical relative path; never strip unsafe leading components."""
    if not isinstance(path, str) or not path or "\x00" in path or "\\" in path or ":" in path:
        raise ValueError("unsafe workspace path")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise ValueError("unsafe workspace path")
    return path


def run_script(files: dict, script: str, *args: str, timeout: float = 10.0, memory_mb: int = 256,
               cpu_seconds: int = 8, max_output_bytes: int = 200_000) -> dict:
    st = status()
    result = {"available": st["available"], "backend": st["backend"], "os_containment": False,
              "filesystem_boundary": st["filesystem_boundary"], "network_isolation": st["network_isolation"],
              "resource_limits": {"wall_timeout_seconds": float(timeout), "memory_mb": int(memory_mb),
                                  "cpu_seconds": int(cpu_seconds), "max_output_bytes": int(max_output_bytes)},
              "ran": False, "exit_code": None, "timed_out": False, "stdout": "", "stderr": "",
              "stdout_sha256": "", "stderr_sha256": "", "workspace_cleaned": False, "duration_ms": 0}
    if not st["available"]:
        result["reason"] = st["reason_unavailable"]
        return result
    if not isinstance(files, dict):
        result["reason"] = "script not present in files"
        return result
    try:
        script = _workspace_path(script)
        staged = {_workspace_path(path): content for path, content in files.items()}
    except ValueError as exc:
        result["reason"] = str(exc)
        return result
    if script not in staged:
        result["reason"] = "script not present in files"
        return result
    td = tempfile.mkdtemp(prefix="ergynth_contained_")
    t0 = time.monotonic()
    try:
        for path, content in staged.items():
            fp = os.path.join(td, path); os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as fh: fh.write(str(content))
        env = {"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8",
               "PYTHONDONTWRITEBYTECODE": "1", "HOME": td, "TMPDIR": td, "LANG": "C.UTF-8"}
        cmd = [sys.executable, "-I", os.path.join(td, script)] + [str(a) for a in args]
        proc = subprocess.Popen(cmd, cwd=td, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                preexec_fn=_limits(cpu_seconds, memory_mb), close_fds=True)
        result["ran"] = True
        try:
            out, err = proc.communicate(timeout=float(timeout))
            rc = proc.returncode
        except subprocess.TimeoutExpired:
            result["timed_out"] = True
            try: os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try: proc.kill()
                except Exception: pass
            try: out, err = proc.communicate(timeout=2)
            except Exception: out, err = b"", b""
            rc = -9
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


def run_project_tests(conn, tenant_id: str, project_id: str, *, timeout: float = 20.0) -> dict:
    """Execute Python unittest tests of a creation project in contained child process."""
    from . import creation
    p = creation.get_project(conn, tenant_id, project_id)
    files = p.get("files", {})
    test_files = [path for path in files if os.path.basename(path).lower().startswith("test") and path.endswith(".py")]
    if not test_files:
        return {"available": status()["available"], "ran": False, "passed": False, "reason": "no Python test files found",
                "execution_environment": "restricted-subprocess" if status()["available"] else "unavailable"}
    # build a small runner inside the contained workspace
    runner = ("import sys, unittest\n"
              "loader = unittest.defaultTestLoader\n"
              "suite = loader.discover('.')\n"
              "res = unittest.TextTestRunner(verbosity=1).run(suite)\n"
              "print('TESTS_RUN', res.testsRun, 'FAILURES', len(res.failures), 'ERRORS', len(res.errors))\n"
              "sys.exit(0 if res.wasSuccessful() and res.testsRun > 0 else 1)\n")
    payload = dict(files); payload["__containment_runner__.py"] = runner
    res = run_script(payload, "__containment_runner__.py", timeout=timeout)
    res["passed"] = bool(res.get("ran") and not res.get("timed_out") and res.get("exit_code") == 0)
    res["test_files"] = test_files
    res["execution_environment"] = BACKEND if res["available"] else "unavailable"
    res["note"] = "Contained subprocess with resource limits and minimal env; not OS/network containment."
    return res
