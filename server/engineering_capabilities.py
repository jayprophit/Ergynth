"""Stage 109B: bounded Ergynth engineering capabilities over an isolated workspace root.

These are deterministic, permission-scoped engineering operations that an AI team or
federated orchestrator can invoke through the Ergynth capability service
(tools/ergynth_capability_server.py). Genuine AI model inference stays in
``server.engineering_teams.run_native_engineering_team``; this module provides the
bounded tool surface around a repository root:

    engineering.discover       list files + sizes + digests (bounded)
    engineering.source_read    read one file (size capped, digest)
    engineering.test_discover  locate test files
    engineering.plan           deterministic engineering plan scaffold
    engineering.work_package   validate and digest a structured work package
    engineering.implement      apply bounded edits inside allowed paths only
    engineering.test_execute   run a restricted unittest argv (no shell)
    engineering.verify         verify a written checkpoint digest
    engineering.checkpoint     write a digest-bound checkpoint under the root

Every capability returns a structured envelope with an evidence digest binding
capability, task identity, payload and result. All filesystem access is confined to
the injected root and, for writes, to the work package's allowed path prefixes.
Path traversal, absolute paths, symlink escapes and writes to .git are refused.
"""
from __future__ import annotations

import fnmatch
import hashlib
import json
import re
import selectors
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCHEMA = "ergynth.engineering-capability/v1"
CHECKPOINT_DIR = ".aetherius/checkpoints"
MAX_INPUT_BYTES = 400_000
MAX_FILE_BYTES = 250_000
MAX_DISCOVER_FILES = 500
MAX_SANDBOX_FILES = 2000
MAX_SANDBOX_BYTES = 50 * 1024 * 1024
MAX_TEST_OUTPUT_BYTES = 1024 * 1024
TEST_OUTPUT_TAIL_BYTES = 2000
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", ".aetherius", ".pytest_cache"}
TEST_FILE_PATTERNS = (re.compile(r"^test_.*\.py$"), re.compile(r"^.*_test\.py$"), re.compile(r"^.*\.test\.(js|ts|tsx)$"))

CAPABILITIES = {
    "engineering.discover": {"permission": "repo.read", "writes": False},
    "engineering.source_read": {"permission": "repo.read", "writes": False},
    "engineering.test_discover": {"permission": "repo.read", "writes": False},
    "engineering.plan": {"permission": "engineering.plan", "writes": False},
    "engineering.work_package": {"permission": "engineering.plan", "writes": False},
    "engineering.implement": {"permission": "repo.write", "writes": True},
    "engineering.test_execute": {"permission": "test.execute", "writes": False},
    "engineering.verify": {"permission": "repo.read", "writes": False},
    "engineering.checkpoint": {"permission": "checkpoint.write", "writes": True},
}


class CapabilityError(ValueError):
    def __init__(self, message, code="capability_error"):
        super().__init__(message)
        self.code = code


def _canon(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def describe():
    return {"schema": SCHEMA, "capabilities": [
        {"name": name, **meta} for name, meta in sorted(CAPABILITIES.items())]}


def _root(root):
    if not root:
        raise CapabilityError("workspace root required", "invalid_root")
    path = Path(root).resolve()
    if not path.is_dir():
        raise CapabilityError("workspace root is not a directory", "invalid_root")
    return path


def _rel_path(root, rel):
    if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel:
        raise CapabilityError("invalid path", "invalid_path")
    candidate_path = Path(rel)
    if candidate_path.is_absolute() or ".." in candidate_path.parts:
        raise CapabilityError("path escapes workspace", "path_escape")
    candidate = (root / candidate_path).resolve()
    if candidate != root and root not in candidate.parents:
        raise CapabilityError("path escapes workspace", "path_escape")
    return candidate


def _within_allowed(rel_parts, allowed_paths):
    if not allowed_paths:
        return False
    normalised = rel_parts.as_posix()
    for prefix in allowed_paths:
        if not isinstance(prefix, str) or not prefix:
            continue
        p = prefix.rstrip("/")
        if normalised == p or normalised.startswith(p + "/"):
            return True
    return False


def _walk(root, max_files=MAX_DISCOVER_FILES):
    out = []
    truncated = False
    for path in sorted(root.rglob("*")):
        if path.is_dir():
            continue
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
            continue
        if len(out) >= max_files:
            truncated = True
            break
        out.append(path)
    return out, truncated


def _file_entry(root, path):
    rel = path.relative_to(root).as_posix()
    data = path.read_bytes() if path.is_file() and not path.is_symlink() else b""
    digest = _sha_bytes(data) if len(data) <= MAX_FILE_BYTES else None
    return {"path": rel, "bytes": len(data), "sha256": digest}


def _discover(root, payload):
    _check_input(payload)
    max_files = int((payload or {}).get("max_files", 200))
    if max_files < 1 or max_files > MAX_DISCOVER_FILES:
        raise CapabilityError("max_files out of range", "invalid_request")
    files, truncated = _walk(root, max_files)
    entries = [_file_entry(root, p) for p in files]
    tree_digest = "sha256:" + _sha_bytes(_canon([[e["path"], e["bytes"], e["sha256"]] for e in entries]))
    return {"files": entries, "count": len(entries), "truncated": truncated, "tree_digest": tree_digest}


def _source_read(root, payload):
    _check_input(payload)
    payload = payload or {}
    path = _rel_path(root, payload.get("path"))
    if not path.is_file() or path.is_symlink():
        raise CapabilityError("file not found", "not_found")
    limit = int(payload.get("max_bytes", 200_000))
    if limit < 1 or limit > MAX_FILE_BYTES:
        raise CapabilityError("max_bytes out of range", "invalid_request")
    data = path.read_bytes()
    truncated = len(data) > limit
    data = data[:limit]
    if b"\x00" in data:
        raise CapabilityError("binary file refused", "binary_file")
    text = data.decode("utf-8", "replace")
    return {"path": path.relative_to(root).as_posix(), "content": text, "bytes": len(data),
            "sha256": _sha_bytes(data), "truncated": truncated}


def _test_discover(root, payload):
    _check_input(payload)
    files, truncated = _walk(root)
    tests = []
    for path in files:
        rel = path.relative_to(root)
        if any(p.search(path.name) for p in TEST_FILE_PATTERNS):
            tests.append(rel.as_posix())
    return {"tests": tests, "count": len(tests), "truncated": truncated,
            "tests_digest": "sha256:" + _sha_bytes(_canon(tests))}


def _plan(root, payload):
    _check_input(payload)
    payload = payload or {}
    goal = payload.get("goal")
    criteria = payload.get("acceptance_criteria")
    if not isinstance(goal, str) or not (10 <= len(goal) <= 2000):
        raise CapabilityError("goal must be 10..2000 characters", "invalid_request")
    if not isinstance(criteria, list) or not criteria or any(not isinstance(c, str) or not c for c in criteria):
        raise CapabilityError("acceptance_criteria must be a non-empty list of strings", "invalid_request")
    steps = [
        {"idx": 0, "role": "requirements_analyst", "action": "inspect repository and restate acceptance criteria", "depends_on": []},
        {"idx": 1, "role": "backend_engineer", "action": "implement the bounded change inside allowed paths", "depends_on": [0]},
        {"idx": 2, "role": "test_engineer", "action": "execute the relevant tests and report observed results", "depends_on": [1]},
        {"idx": 3, "role": "independent_reviewer", "action": "review the actual diff and evidence against criteria", "depends_on": [2]},
    ]
    plan = {"goal": goal, "acceptance_criteria": list(criteria), "steps": steps,
            "note": "deterministic planning scaffold; model execution occurs via run_native_engineering_team"}
    return {"plan": plan, "plan_digest": "sha256:" + _sha_bytes(_canon(plan))}


_COMMIT_RE = re.compile(r"^[0-9a-f]{7,64}$")


def _work_package(root, payload):
    _check_input(payload)
    payload = payload or {}
    required = ("task_id", "requirement_id", "goal", "repository", "allowed_paths",
                "acceptance_criteria", "capabilities")
    for key in required:
        if key not in payload:
            raise CapabilityError("work package missing " + key, "invalid_request")
    if not isinstance(payload["task_id"], str) or not payload["task_id"]:
        raise CapabilityError("task_id required", "invalid_request")
    if not isinstance(payload["requirement_id"], str) or not payload["requirement_id"]:
        raise CapabilityError("requirement_id required", "invalid_request")
    if not isinstance(payload["goal"], str) or len(payload["goal"]) < 10 or len(payload["goal"]) > 4000:
        raise CapabilityError("goal must be 10..4000 characters", "invalid_request")
    base_commit = str(payload.get("base_commit") or "")
    if base_commit and not _COMMIT_RE.match(base_commit):
        raise CapabilityError("base_commit must be a hex commit id", "invalid_request")
    allowed = payload["allowed_paths"]
    if not isinstance(allowed, list) or not allowed or any(not isinstance(p, str) or not p or p.startswith("/") or ".." in p for p in allowed):
        raise CapabilityError("allowed_paths must be safe relative prefixes", "invalid_request")
    capabilities = payload["capabilities"]
    if not isinstance(capabilities, list) or not capabilities or any(c not in CAPABILITIES for c in capabilities):
        raise CapabilityError("capabilities must be a subset of the registered capabilities", "invalid_request")
    criteria = payload["acceptance_criteria"]
    if not isinstance(criteria, list) or not criteria or any(not isinstance(c, str) or not c for c in criteria):
        raise CapabilityError("acceptance_criteria must be a non-empty list of strings", "invalid_request")
    budget = payload.get("budget") or {}
    max_steps = budget.get("max_steps", 10)
    if isinstance(max_steps, bool) or not isinstance(max_steps, int) or not (1 <= max_steps <= 50):
        raise CapabilityError("budget.max_steps must be 1..50", "invalid_request")
    deadline = payload.get("deadline_seconds", 600)
    if isinstance(deadline, bool) or not isinstance(deadline, int) or not (1 <= deadline <= 3600):
        raise CapabilityError("deadline_seconds must be 1..3600", "invalid_request")
    normalised = {"task_id": payload["task_id"], "requirement_id": payload["requirement_id"],
                  "goal": payload["goal"], "repository": str(payload["repository"]),
                  "base_commit": base_commit, "allowed_paths": sorted(set(allowed)),
                  "acceptance_criteria": list(criteria), "capabilities": sorted(set(capabilities)),
                  "budget": {"max_steps": max_steps}, "deadline_seconds": deadline,
                  "source_runtime": "Ergynth", "protocol_version": "ergynth.engineering-capability/v1"}
    digest = "sha256:" + _sha_bytes(_canon(normalised))
    return {"work_package": normalised, "work_package_id": "wp_" + digest.split(":")[1][:16],
            "work_package_digest": digest}


def _implement(root, payload):
    _check_input(payload)
    payload = payload or {}
    edits = payload.get("edits")
    if not isinstance(edits, list) or not edits or len(edits) > 50:
        raise CapabilityError("edits must be a non-empty list (max 50)", "invalid_request")
    allowed = payload.get("allowed_paths")
    if not isinstance(allowed, list) or not allowed:
        raise CapabilityError("allowed_paths required for writes", "permission_denied")
    staged = {}
    changed = []
    for edit in edits:
        if not isinstance(edit, dict):
            raise CapabilityError("edit must be an object", "invalid_request")
        rel = edit.get("path")
        path = _rel_path(root, rel)
        rel_norm = path.relative_to(root).as_posix()
        if not _within_allowed(Path(rel_norm), allowed):
            raise CapabilityError("path outside allowed_paths: " + rel_norm, "permission_denied")
        if ".git" in Path(rel_norm).parts:
            raise CapabilityError("refusing to modify .git", "permission_denied")
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise CapabilityError("target is not a regular file", "invalid_path")
        original = path.read_text(encoding="utf-8") if path.exists() else ""
        if "content" in edit:
            if not isinstance(edit["content"], str) or len(edit["content"]) > MAX_FILE_BYTES:
                raise CapabilityError("content must be text <= 250000 bytes", "invalid_request")
            updated = edit["content"]
        else:
            find = edit.get("find")
            replace = edit.get("replace")
            if not isinstance(find, str) or not find or not isinstance(replace, str):
                raise CapabilityError("edit requires content or find/replace strings", "invalid_request")
            occurrences = original.count(find)
            if occurrences == 0:
                raise CapabilityError("find string not present in " + rel_norm, "edit_not_applicable")
            expected = int(edit.get("expected_occurrences", 1))
            if occurrences != expected:
                raise CapabilityError("find string occurs %d times (expected %d) in %s" % (occurrences, expected, rel_norm),
                                      "edit_not_applicable")
            updated = original.replace(find, replace)
        if "\x00" in updated:
            raise CapabilityError("refusing to write binary content", "invalid_request")
        if rel_norm in staged and staged[rel_norm]["content"] != updated:
            raise CapabilityError("conflicting staged edit for " + rel_norm, "conflict")
        staged[rel_norm] = {"path": path, "content": updated,
                            "before_sha256": _sha_bytes(original.encode("utf-8")),
                            "after_sha256": _sha_bytes(updated.encode("utf-8")),
                            "existed": path.exists()}
    for rel_norm, item in sorted(staged.items()):
        item["path"].parent.mkdir(parents=True, exist_ok=True)
        item["path"].write_text(item["content"], encoding="utf-8")
        changed.append({"path": rel_norm, "existed": item["existed"],
                        "before_sha256": item["before_sha256"], "after_sha256": item["after_sha256"]})
    diff_material = [[c["path"], c["before_sha256"], c["after_sha256"]] for c in changed]
    return {"changed": changed, "diff_digest": "sha256:" + _sha_bytes(_canon(diff_material)),
            "files_changed": len(changed)}


_UNITTEST_TARGET = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_./-]{0,200}$")


def _validate_test_argv(argv):
    if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
        raise CapabilityError("argv must be a list of strings", "invalid_request")
    if argv[0] not in ("python3", "python"):
        raise CapabilityError("only python executables are allowed", "permission_denied")
    if len(argv) < 4 or argv[1:3] != ["-m", "unittest"]:
        raise CapabilityError("only 'python -m unittest' invocations are allowed", "permission_denied")
    rest = argv[3:]
    cleaned = ["-m", "unittest"]
    i = 0
    while i < len(rest):
        token = rest[i]
        if token == "-v":
            cleaned.append(token); i += 1; continue
        if token == "discover":
            cleaned.append(token); i += 1
            while i < len(rest):
                flag = rest[i]
                if flag in ("-s", "-p", "-t") and i + 1 < len(rest):
                    value = rest[i + 1]
                    pattern_ok = bool(re.match(r"^[A-Za-z0-9_*?.\-]{1,100}$", value))
                    if not (pattern_ok if flag == "-p" else _UNITTEST_TARGET.match(value)):
                        raise CapabilityError("unsafe discover argument", "permission_denied")
                    cleaned.extend([flag, value]); i += 2
                else:
                    raise CapabilityError("unsupported discover argument", "permission_denied")
            break
        if not _UNITTEST_TARGET.match(token) or ".." in token:
            raise CapabilityError("unsafe unittest target", "permission_denied")
        cleaned.append(token); i += 1
    return cleaned


_CREDENTIAL_PATTERNS = (".env", ".env.*", "*.pem", "*.key", "*.p12", "*.pfx", "id_rsa*", "id_ed25519*",
                        "credentials", "credentials.*", "secrets.json", ".netrc", ".npmrc", ".pypirc")


def _is_credential_name(name):
    lname = name.lower()
    return any(fnmatch.fnmatch(lname, pat) for pat in _CREDENTIAL_PATTERNS)


def _isolation_required():
    return os.environ.get("ERG_CAP_REQUIRE_ISOLATION", "1") != "0"


def _copy_selected(src, dst, stats):
    """Explicit-safety copy: never follows symlinks, skips credential-shaped names."""
    if os.path.islink(src):
        stats["symlinks_skipped"] += 1
        return True
    if os.path.basename(os.path.normpath(src)).lower() in SKIP_DIRS:
        stats["excluded_dirs"] += 1
        return True
    if _is_credential_name(os.path.basename(src)):
        stats["excluded_credentials"] += 1
        return True
    if os.path.isdir(src):
        os.makedirs(dst, exist_ok=True)
        for entry in sorted(os.listdir(src)):
            sp = os.path.join(src, entry)
            if entry.lower() in SKIP_DIRS:
                stats["excluded_dirs"] += 1
                continue
            if not _copy_selected(sp, os.path.join(dst, entry), stats):
                return False
        return True
    if os.path.isfile(src):
        size = os.path.getsize(src)
        stats["files"] += 1
        stats["bytes"] += size
        if stats["files"] > MAX_SANDBOX_FILES or stats["bytes"] > MAX_SANDBOX_BYTES:
            return False
        shutil.copyfile(src, dst)
        return True
    return True


_BWRAP_PROBE = {}


def _sandbox_available():
    """Return a working bubblewrap path, or None. Probes once: bwrap may be installed
    but unable to create user namespaces on some hosts."""
    if os.environ.get("ERG_CAP_USE_BWRAP", "1") == "0":
        return None
    if "path" in _BWRAP_PROBE:
        return _BWRAP_PROBE["path"]
    bwrap = shutil.which("bwrap")
    working = None
    if bwrap:
        try:
            probe = subprocess.run([bwrap, "--unshare-net", "--unshare-pid", "--die-with-parent",
                                    "--ro-bind", "/", "/", "true"],
                                   capture_output=True, timeout=10)
            if probe.returncode == 0:
                working = bwrap
        except Exception:
            working = None
    _BWRAP_PROBE["path"] = working
    return working


def _bwrap_argv(bwrap, sandbox_dir, python, argv):
    cmd = [bwrap, "--unshare-net", "--unshare-pid", "--die-with-parent", "--new-session",
           "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
           "--ro-bind", "/usr", "/usr"]
    for extra in ("/bin", "/lib", "/lib64", "/sbin"):
        if os.path.exists(extra):
            cmd += ["--ro-bind", extra, extra]
    prefix = os.path.dirname(os.path.dirname(os.path.realpath(python)))
    cmd += ["--ro-bind", prefix, prefix]
    cmd += ["--bind", str(sandbox_dir), "/work", "--chdir", "/work", python] + list(argv)
    return cmd


def _limit_child(timeout):
    def _apply():
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_CPU, (int(timeout) + 1, int(timeout) + 2))
            resource.setrlimit(resource.RLIMIT_FSIZE, (50 * 1024 * 1024, 50 * 1024 * 1024))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            try:
                resource.setrlimit(resource.RLIMIT_NOFILE, (64, 128))
            except Exception:
                pass
            try:
                resource.setrlimit(resource.RLIMIT_NPROC, (128, 256))
            except Exception:
                pass
            soft, hard = resource.getrlimit(resource.RLIMIT_AS)
            cap = 2 * 1024 * 1024 * 1024
            resource.setrlimit(resource.RLIMIT_AS, (min(cap, hard) if hard != resource.RLIM_INFINITY else cap,
                                                    hard))
        except Exception:
            pass
    return _apply


def _kill_group(proc):
    try:
        import signal
        os.killpg(proc.pid, signal.SIGKILL)  # start_new_session=True, even if leader exited
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _capture_bounded(proc, timeout, limit=MAX_TEST_OUTPUT_BYTES):
    """Drain both POSIX pipes with one combined byte limit and monotonic deadline.

    Only the last TEST_OUTPUT_TAIL_BYTES per stream are retained. An over-limit
    or timed-out process is killed and reaped before a result can be accepted.
    """
    deadline = time.monotonic() + timeout
    tails = {"stdout": b"", "stderr": b""}
    count = 0
    status = "finished"
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(proc.stdout, selectors.EVENT_READ, "stdout")
            selector.register(proc.stderr, selectors.EVENT_READ, "stderr")
            while selector.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    status = "timeout"
                    break
                events = selector.select(remaining)
                for key, _ in events:
                    if time.monotonic() >= deadline:
                        status = "timeout"
                        break
                    data = os.read(key.fd, min(65536, limit - count + 1))
                    if not data:
                        selector.unregister(key.fileobj)
                        continue
                    name = key.data
                    count += len(data)
                    tails[name] = (tails[name] + data)[-TEST_OUTPUT_TAIL_BYTES:]
                    if count > limit:
                        status = "output_limit_exceeded"
                        break
                if status != "finished":
                    break
        if status == "finished":
            try:
                proc.wait(timeout=max(0, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                status = "timeout"
    except (OSError, ValueError):
        status = "output_capture_failed"
    finally:
        if status != "finished" or proc.poll() is None:
            _kill_group(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                status = "cleanup_failed"
        proc.stdout.close()
        proc.stderr.close()
    return {"status": status, "exit_code": proc.returncode, "output_bytes": count,
            "stdout_tail": tails["stdout"].decode("utf-8", errors="replace"),
            "stderr_tail": tails["stderr"].decode("utf-8", errors="replace")}


def _explicit_test_inputs(root, include):
    """Validate explicitly selected existing paths before probing or starting a child."""
    if include is None:
        raise CapabilityError("include_paths required; no implicit workspace copy", "input_selection_required")
    if not isinstance(include, list) or not include or len(include) > 100:
        raise CapabilityError("include_paths must be a nonempty bounded list", "invalid_request")
    selected = []
    for rel in include:
        if not isinstance(rel, str) or not rel or "\x00" in rel or "\\" in rel or ":" in rel:
            raise CapabilityError("unsafe include path", "invalid_path")
        parts = Path(rel).parts
        if not parts or Path(rel).is_absolute() or ".." in parts:
            raise CapabilityError("include_paths must be explicit relative files or directories", "invalid_path")
        if any(part.lower() in SKIP_DIRS or _is_credential_name(part) for part in parts):
            raise CapabilityError("credential/state paths cannot be selected", "permission_denied")
        lexical = root
        for part in parts:
            lexical = lexical / part
            if lexical.is_symlink():
                raise CapabilityError("explicit symlink inputs refused", "permission_denied")
        candidate = _rel_path(root, rel)
        if candidate == root or candidate != lexical or not candidate.exists() or not (candidate.is_file() or candidate.is_dir()):
            raise CapabilityError("include path missing, unsafe or not a file/directory", "invalid_path")
        if any(candidate == prior or prior in candidate.parents or candidate in prior.parents for prior in selected):
            raise CapabilityError("duplicate or overlapping include paths", "invalid_request")
        selected.append(candidate)
    return selected


def _test_execute(root, payload, limits):
    """Run a restricted unittest argv inside an isolated sandbox copy of the workspace.

    Layered isolation:
      always: explicitly selected workspace copy (no implicit workspace traversal,
              no .git/.aetherius), minimal environment allowlist,
              CPU/file-size/memory rlimits, new session + process-group kill on timeout;
      when bubblewrap (bwrap) is installed and ERG_CAP_USE_BWRAP != "0":
              user-namespace sandbox with --unshare-net (no network) and --unshare-pid,
              read-only system binds, only the sandbox copy writable at /work.
    Path/argv validation remains enforced as defence in depth. The result reports the
    sandbox mode actually used; it never claims network isolation in fallback mode.
    """
    _check_input(payload)
    payload = payload or {}
    argv = _validate_test_argv(payload.get("argv"))
    timeout = int(payload.get("timeout_seconds", (limits or {}).get("timeout_seconds", 120)))
    if timeout < 1 or timeout > 300:
        raise CapabilityError("timeout_seconds must be 1..300", "invalid_request")
    selected = _explicit_test_inputs(root, payload.get("include_paths"))
    python = shutil.which("python3") or shutil.which("python") or sys.executable
    if not python:
        raise CapabilityError("python interpreter not available", "execution_unavailable")
    if os.name != "posix":
        return {"status": "execution_unavailable", "exit_code": None, "verified": False,
                "executed": False, "error_code": "bounded_capture_unavailable",
                "stdout_tail": "", "stderr_tail": "", "duration_ms": 0,
                "argv_sha256": _sha_bytes(_canon(argv)),
                "sandbox": {"mode": "none", "network": "not_isolated", "workspace": "none",
                            "required_isolation": _isolation_required()}}
    bwrap = _sandbox_available()
    if bwrap is None and _isolation_required():
        return {"status": "isolation_unavailable", "exit_code": None, "verified": False,
                "error_code": "isolation_unavailable", "executed": False,
                "stdout_tail": "", "stderr_tail": "",
                "duration_ms": 0, "argv_sha256": _sha_bytes(_canon(argv)),
                "sandbox": {"mode": "none", "network": "not_isolated", "workspace": "none",
                            "required_isolation": True,
                            "note": "fail-closed: bubblewrap isolation unavailable and ERG_CAP_REQUIRE_ISOLATION is enabled"}}
    sandbox = tempfile.mkdtemp(prefix="erg-cap-sandbox-")
    try:
        stats = {"files": 0, "bytes": 0, "symlinks_skipped": 0, "excluded_credentials": 0,
                 "excluded_dirs": 0}
        for src in selected:
            dest = os.path.join(sandbox, src.relative_to(root).as_posix())
            if not _copy_selected(str(src), dest, stats):
                shutil.rmtree(sandbox, ignore_errors=True)
                return {"status": "sandbox_limit_exceeded", "exit_code": None, "verified": False,
                        "error_code": "sandbox_limit_exceeded", "executed": False,
                        "stdout_tail": "", "stderr_tail": "",
                        "duration_ms": 0, "argv_sha256": _sha_bytes(_canon(argv)),
                        "sandbox": {"mode": "none", "network": "not_isolated", "workspace": "none",
                                    "limits": {"max_files": MAX_SANDBOX_FILES, "max_bytes": MAX_SANDBOX_BYTES},
                                    "stats": stats, "required_isolation": _isolation_required()}}
        env = {"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": sandbox, "TMPDIR": sandbox,
               "PYTHONDONTWRITEBYTECODE": "1", "LANG": "C.UTF-8",
               "ERG_CAP_SANDBOX": "1"}
        mode = "bwrap" if bwrap else "workspace-copy+rlimit+process-group"
        if bwrap:
            cmd = _bwrap_argv(bwrap, sandbox, python, argv)
            run_kwargs = {"cwd": sandbox, "env": env}
        else:
            cmd = [python] + argv
            import subprocess as _sp
            run_kwargs = {"cwd": sandbox, "env": env, "preexec_fn": _limit_child(timeout)}
        started = time.monotonic()
        try:
            import subprocess as _sp
            proc = _sp.Popen(cmd, stdout=_sp.PIPE, stderr=_sp.PIPE, stdin=_sp.DEVNULL,
                             close_fds=True, start_new_session=True, **run_kwargs)
        except OSError as exc:
            return {"status": "execution_unavailable", "exit_code": None, "verified": False,
                    "error_code": "processes_unsupported" if getattr(exc, "errno", None) == 45 else "os_error",
                    "error_message": type(exc).__name__, "stdout_tail": "", "stderr_tail": "",
                    "duration_ms": int((time.monotonic() - started) * 1000), "executed": False,
                    "argv_sha256": _sha_bytes(_canon(argv)),
                    "sandbox": {"mode": mode, "network": "isolated" if bwrap else "not_isolated",
                                "workspace": "copy"}}
        capture = _capture_bounded(proc, timeout)
        duration_ms = int((time.monotonic() - started) * 1000)
        sandbox_info = {"mode": mode, "network": "isolated" if bwrap else "not_isolated",
                        "workspace": "copy", "git_dir_absent": not os.path.isdir(os.path.join(sandbox, ".git")),
                        "aetherius_state_absent": not os.path.isdir(os.path.join(sandbox, ".aetherius")),
                        "writes_contained": True, "explicit_selection": True,
                        "files_copied": stats["files"], "bytes_copied": stats["bytes"],
                        "symlinks_skipped": stats["symlinks_skipped"],
                        "excluded_credentials": stats["excluded_credentials"],
                        "required_isolation": _isolation_required()}
        sandbox_info["max_combined_output_bytes"] = MAX_TEST_OUTPUT_BYTES
        sandbox_info["observed_output_bytes"] = capture["output_bytes"]
        status = capture["status"]
        if status != "finished":
            return {"status": ("sandbox_limit_exceeded" if status == "output_limit_exceeded"
                               else status if status == "timeout" else "error"),
                    "error_code": status, "exit_code": None, "verified": False,
                    "stdout_tail": capture["stdout_tail"], "stderr_tail": capture["stderr_tail"],
                    "duration_ms": duration_ms, "executed": True,
                    "argv_sha256": _sha_bytes(_canon(argv)), "sandbox": sandbox_info}
        passed = capture["exit_code"] == 0
        return {"status": "passed" if passed else "failed", "exit_code": capture["exit_code"],
                "verified": passed, "stdout_tail": capture["stdout_tail"],
                "stderr_tail": capture["stderr_tail"],
                "duration_ms": duration_ms, "executed": True,
                "argv_sha256": _sha_bytes(_canon(argv)), "sandbox": sandbox_info}
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def _checkpoint_id(task_id):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", str(task_id or "task"))[:80] or "task"
    return "cp_" + safe + "_" + time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())


def _checkpoint(root, payload, identity):
    _check_input(payload)
    payload = payload or {}
    task_id = payload.get("task_id") or identity.get("task_id")
    if not isinstance(task_id, str) or not task_id:
        raise CapabilityError("task_id required", "invalid_request")
    note = str(payload.get("note") or "")[:2000]
    files = payload.get("files") or []
    if not isinstance(files, list):
        raise CapabilityError("files must be a list", "invalid_request")
    digests = {}
    for rel in files[:200]:
        path = _rel_path(root, rel)
        if path.is_file() and not path.is_symlink():
            digests[path.relative_to(root).as_posix()] = _sha_bytes(path.read_bytes())
    cp_id = _checkpoint_id(task_id)
    body = {"schema": "ergynth.engineering-checkpoint/v1", "checkpoint_id": cp_id,
            "task_id": task_id, "agent_id": identity.get("agent_id", ""), "note": note,
            "file_digests": digests, "created_at": _now()}
    body["digest"] = "sha256:" + _sha_bytes(_canon(body))
    directory = root / CHECKPOINT_DIR
    directory.mkdir(parents=True, exist_ok=True)
    (directory / (cp_id + ".json")).write_text(json.dumps(body, sort_keys=True, indent=1), encoding="utf-8")
    return {"checkpoint": body}


def _verify(root, payload):
    _check_input(payload)
    payload = payload or {}
    cp_id = payload.get("checkpoint_id")
    if not isinstance(cp_id, str) or not re.match(r"^cp_[A-Za-z0-9_.-]+$", cp_id):
        raise CapabilityError("checkpoint_id required", "invalid_request")
    path = _rel_path(root, CHECKPOINT_DIR + "/" + cp_id + ".json")
    if not path.is_file():
        raise CapabilityError("checkpoint not found", "not_found")
    body = json.loads(path.read_text(encoding="utf-8"))
    claimed = body.get("digest")
    recomputed = "sha256:" + _sha_bytes(_canon({k: v for k, v in body.items() if k != "digest"}))
    return {"checkpoint_id": cp_id, "digest_valid": claimed == recomputed,
            "checkpoint": body, "valid": claimed == recomputed}


def _check_input(payload):
    if payload is not None and len(_canon(payload)) > MAX_INPUT_BYTES:
        raise CapabilityError("payload too large", "payload_too_large")


_HANDLERS = {
    "engineering.discover": _discover,
    "engineering.source_read": _source_read,
    "engineering.test_discover": _test_discover,
    "engineering.plan": _plan,
    "engineering.work_package": _work_package,
    "engineering.implement": _implement,
    "engineering.test_execute": _test_execute,
    "engineering.verify": _verify,
    "engineering.checkpoint": _checkpoint,
}


def dispatch(capability, payload, *, root, task_id="", agent_id="", limits=None):
    """Execute one bounded capability. Returns a structured envelope."""
    payload = payload if isinstance(payload, dict) else {}
    if capability not in CAPABILITIES:
        return {"ok": False, "capability": str(capability), "error": {
            "code": "capability_unavailable", "message": "unknown capability: " + str(capability)[:80]}}
    payload_sha = _sha_bytes(_canon(payload))
    try:
        workspace = _root(root)
        handler = _HANDLERS[capability]
        if capability == "engineering.test_execute":
            result = handler(workspace, payload, limits)
        elif capability == "engineering.checkpoint":
            result = handler(workspace, payload, {"task_id": task_id, "agent_id": agent_id})
        else:
            result = handler(workspace, payload)
    except CapabilityError as exc:
        return {"ok": False, "capability": capability, "task_id": task_id, "agent_id": agent_id,
                "error": {"code": exc.code, "message": str(exc)[:500]},
                "evidence": {"schema": SCHEMA, "payload_sha256": payload_sha}}
    except (OSError, ValueError) as exc:
        return {"ok": False, "capability": capability, "task_id": task_id, "agent_id": agent_id,
                "error": {"code": "io_error", "message": type(exc).__name__ + ": " + str(exc)[:300]},
                "evidence": {"schema": SCHEMA, "payload_sha256": payload_sha}}
    result_sha = _sha_bytes(_canon(result))
    evidence = {"schema": SCHEMA, "capability": capability, "task_id": task_id, "agent_id": agent_id,
                "payload_sha256": payload_sha, "result_sha256": result_sha,
                "permission": CAPABILITIES[capability]["permission"],
                "writes": CAPABILITIES[capability]["writes"], "recorded_at": _now()}
    evidence["evidence_digest"] = "sha256:" + _sha_bytes(_canon(evidence))
    return {"ok": True, "capability": capability, "task_id": task_id, "agent_id": agent_id,
            "result": result, "evidence": evidence, "evidence_digest": evidence["evidence_digest"]}
