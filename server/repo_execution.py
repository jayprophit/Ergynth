"""Fail-closed execution of imported repository snapshots under OS containment.

Imported code is untrusted. Tests run only through a backend reporting
os_containment=True (currently ERGYNTH_CONTAINMENT=linux-namespace). There is
deliberately no fallback to restricted-subprocess or in-process execution.
"""
from __future__ import annotations

import hashlib
import os
from . import containment

MAX_FILES = 2000
MAX_FILE_BYTES = 1_000_000
MAX_TOTAL_BYTES = 8_000_000
ALLOWED_TEST_PREFIXES = ("test", "tests/", "server/tests/", "app/tests/", "web/tests/")


class RepoExecutionError(Exception):
    pass


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _safe_path(path: str) -> bool:
    if not isinstance(path, str) or not path or len(path) > 400 or "\\" in path or "\x00" in path:
        return False
    if path.startswith("/") or any(p in ("", ".", "..") for p in path.split("/")):
        return False
    return True


def stage_repository(conn, tenant_id: str, repo_id: str, *, commit_sha: str | None = None,
                     max_files: int = MAX_FILES) -> dict:
    """Create an integrity-checked snapshot from pinned imported files.

    No code is executed here. Any commit, path, size or hash mismatch fails closed.
    """
    repo = conn.execute("SELECT * FROM repositories WHERE id=? AND tenant_id=?", (repo_id, tenant_id)).fetchone()
    if not repo:
        raise RepoExecutionError("repository not found")
    pinned = repo["commit_sha"] or ""
    if commit_sha is not None and str(commit_sha) != pinned:
        raise RepoExecutionError("requested commit does not match pinned repository revision")
    rows = conn.execute(
        "SELECT path,sha256,size,content FROM repository_files WHERE repository_id=? AND tenant_id=? ORDER BY path",
        (repo_id, tenant_id)).fetchall()
    if not rows:
        raise RepoExecutionError("repository has no imported files")
    if len(rows) > int(max_files):
        raise RepoExecutionError("repository exceeds staged file limit")
    files, manifest, total = {}, [], 0
    for row in rows:
        path = row["path"]
        if not _safe_path(path) or path.startswith(".git/"):
            raise RepoExecutionError("unsafe repository path in snapshot")
        content = row["content"]
        if not isinstance(content, str):
            raise RepoExecutionError("repository file content is not text")
        raw = content.encode("utf-8", "replace")
        if len(raw) > MAX_FILE_BYTES:
            raise RepoExecutionError("repository file exceeds staged size limit: " + path)
        total += len(raw)
        if total > MAX_TOTAL_BYTES:
            raise RepoExecutionError("repository exceeds staged total byte limit")
        actual = "sha256:" + hashlib.sha256(raw).hexdigest()
        if row["sha256"] and row["sha256"] != actual:
            raise RepoExecutionError("content integrity mismatch: " + path)
        if row["size"] is not None and int(row["size"]) != len(raw):
            raise RepoExecutionError("size integrity mismatch: " + path)
        files[path] = content
        manifest.append({"path": path, "sha256": actual, "bytes": len(raw)})
    snapshot_digest = "sha256:" + _sha("\n".join(x["path"] + ":" + x["sha256"] for x in manifest))
    return {"repository_id": repo_id, "name": repo["name"], "provider": repo["provider"],
            "commit_sha": pinned, "pinned_revision": pinned, "files": files, "manifest": manifest,
            "file_count": len(files), "total_bytes": total, "snapshot_sha256": snapshot_digest,
            "licence": repo["licence"]}


def select_test_files(files: dict, requested: list[str] | None = None) -> list[str]:
    if requested is not None:
        if not isinstance(requested, list) or not requested:
            raise RepoExecutionError("test files must be a non-empty list")
        out = []
        for p in requested:
            if not isinstance(p, str) or p not in files or not p.endswith(".py"):
                raise RepoExecutionError("requested test file not present in pinned snapshot")
            if not (os.path.basename(p).startswith("test") or "/tests/" in "/" + p):
                raise RepoExecutionError("requested file is not a test module")
            out.append(p)
        return sorted(set(out))
    return sorted(p for p in files if p.endswith(".py") and os.path.basename(p) != "__init__.py"
                  and (os.path.basename(p).startswith("test") or "/tests/" in "/" + p or p.startswith("tests/")))


def run_repository_tests(conn, tenant_id: str, repo_id: str, *, commit_sha: str | None = None,
                         test_files: list[str] | None = None, timeout: float = 30.0,
                         memory_mb: int = 256, cpu_seconds: int = 10) -> dict:
    """Execute only selected tests from an integrity-checked snapshot, OS-contained.

    The caller cannot request restricted-subprocess or in-process fallback. If OS
    containment is unavailable, no repository code runs and available=False.
    """
    st = containment.status()
    if not st.get("os_containment"):
        return {"available": False, "ran": False, "passed": False, "backend": st.get("backend"),
                "os_containment": False, "reason": "OS containment unavailable; imported repository code not executed",
                "snapshot": None, "execution": None}
    try:
        snap = stage_repository(conn, tenant_id, repo_id, commit_sha=commit_sha)
        tests = select_test_files(snap["files"], test_files)
    except RepoExecutionError as exc:
        return {"available": True, "ran": False, "passed": False, "backend": st.get("backend"),
                "os_containment": True, "reason": str(exc), "snapshot": None, "execution": None}
    if not tests:
        return {"available": True, "ran": False, "passed": False, "backend": st.get("backend"),
                "os_containment": True, "reason": "no Python test modules found",
                "snapshot": {"commit_sha": snap["commit_sha"], "snapshot_sha256": snap["snapshot_sha256"]},
                "execution": None}
    # Runner lives in the read-only staged root; scratch writes go to the private /tmp tmpfs.
    runner = (
        "import json, os, sys, unittest\n"
        "sys.path.insert(0, os.getcwd())\n"
        "names = json.loads(os.environ.get('ERGYNTH_TEST_FILES', '[]'))\n"
        "loader = unittest.defaultTestLoader\n"
        "suite = loader.loadTestsFromNames([])\n"
        "for name in names:\n"
        "    mod = name[:-3].replace('/', '.')\n"
        "    if mod.endswith('.__init__'): mod = mod[:-9]\n"
        "    suite.addTests(loader.loadTestsFromName(mod))\n"
        "res = unittest.TextTestRunner(verbosity=1).run(suite)\n"
        "print('TESTS_RUN', res.testsRun, 'FAILURES', len(res.failures), 'ERRORS', len(res.errors))\n"
        "sys.exit(0 if res.wasSuccessful() and res.testsRun > 0 else 1)\n"
    )
    # Pass the test list as argv; environment is deliberately minimal and secret-free.
    runner = runner.replace("json.loads(os.environ.get('ERGYNTH_TEST_FILES', '[]'))", "json.loads(sys.argv[1])")
    payload = dict(snap["files"])
    payload["__ergynth_repo_runner__.py"] = runner
    args = (__import__("json").dumps(tests),)
    res = containment.run_script(payload, "__ergynth_repo_runner__.py", *args, timeout=timeout,
                                 memory_mb=memory_mb, cpu_seconds=cpu_seconds,
                                 require_os_containment=True)
    passed = bool(res.get("ran") and not res.get("timed_out") and res.get("exit_code") == 0)
    return {"available": res.get("available", False), "ran": bool(res.get("ran")), "passed": passed,
            "backend": res.get("backend"), "os_containment": bool(res.get("os_containment")),
            "reason": res.get("reason"), "snapshot": {"repository_id": repo_id, "commit_sha": snap["commit_sha"],
            "snapshot_sha256": snap["snapshot_sha256"], "file_count": snap["file_count"],
            "test_files": tests}, "execution": res,
            "evidence": {"stdout_sha256": res.get("stdout_sha256"), "stderr_sha256": res.get("stderr_sha256"),
                         "workspace_cleaned": res.get("workspace_cleaned"), "timed_out": res.get("timed_out")}}
