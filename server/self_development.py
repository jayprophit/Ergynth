"""Stage 107 foundations: immutable snapshot, protected changesets, rollback and publication.

Publication credentials stay inside the trusted adapter and are never passed to
model context or generated code. Agents may not alter governance/evidence paths
listed in PROTECTED_PREFIXES to manufacture acceptance.
"""
from __future__ import annotations

import hashlib, json, os, re, secrets, shutil, time
from pathlib import Path
from . import ai_tools

PROTECTED_PREFIXES = tuple(dict.fromkeys(ai_tools.PROTECTED_PREFIXES + (
    "docs/evidence/", "requirements/", ".github/", "server/approvals.py", "server/budgets.py",
    "server/containment.py", "server/repo_execution.py", "server/self_development.py",
    "server/requirements.py", "server/requirements_scheduler.py", "server/enginering_teams.py",
    "server/engineering_teams.py", "server/native_tools.py", "server/tools.py",
)))
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv", "venv", "graphify-out"}
IGNORED_EXT = {".pyc", ".pyo"}
MAX_FILES = 5000
MAX_FILE_BYTES = 2_000_000
SECRET_RE = ai_tools.SECRET_RE


class SelfDevelopmentError(ValueError):
    pass


def _sha_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _sha_text(text: str) -> str:
    return _sha_bytes(text.encode("utf-8", "replace"))


def _iter_files(root: str):
    base = Path(root)
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(base).as_posix()
            if p.suffix in IGNORED_EXT: continue
            yield rel, p


def snapshot_manifest(root: str, *, max_files: int = MAX_FILES) -> dict:
    base = Path(root)
    if not base.is_dir():
        raise SelfDevelopmentError("snapshot root is not a directory")
    files = {}
    for rel, p in _iter_files(root):
        if len(files) >= max_files:
            raise SelfDevelopmentError("snapshot exceeds bounded file limit")
        if os.path.islink(p) or not p.is_file():
            raise SelfDevelopmentError("snapshot contains non-regular file: " + rel)
        if p.stat().st_size > MAX_FILE_BYTES:
            raise SelfDevelopmentError("snapshot file exceeds size bound: " + rel)
        data = p.read_bytes()
        files[rel] = {"sha256": _sha_bytes(data), "bytes": len(data)}
    digest_payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return {"schema": "ergynth.snapshot-manifest/v1", "files": files,
            "file_count": len(files), "digest": _sha_bytes(digest_payload)}


def copy_snapshot(source_root: str, workspace_root: str, manifest: dict | None = None) -> dict:
    manifest = manifest or snapshot_manifest(source_root)
    ws = Path(workspace_root)
    if ws.exists():
        raise SelfDevelopmentError("workspace destination already exists")
    ws.mkdir(parents=True)
    for rel, meta in manifest["files"].items():
        if ".." in rel.split("/") or rel.startswith("/"):
            raise SelfDevelopmentError("unsafe snapshot path")
        src = Path(source_root) / rel; dst = ws / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        data = src.read_bytes()
        if _sha_bytes(data) != meta["sha256"]:
            raise SelfDevelopmentError("snapshot source changed during copy: " + rel)
        dst.write_bytes(data)
    return manifest


def is_protected(path: str) -> bool:
    p = str(path).lstrip("./")
    return any(p == pre or p.startswith(pre) for pre in PROTECTED_PREFIXES)


def compute_changes(base_manifest: dict, workspace_root: str) -> dict:
    current = snapshot_manifest(workspace_root)
    base_files, cur_files = base_manifest["files"], current["files"]
    changes = []
    for path in sorted(set(base_files) | set(cur_files)):
        if ".." in path.split("/") or path.startswith("/"):
            raise SelfDevelopmentError("unsafe changeset path")
        if is_protected(path) and base_files.get(path, {}).get("sha256") != cur_files.get(path, {}).get("sha256"):
            raise SelfDevelopmentError("protected path cannot be modified by autonomous self-development: " + path)
        b, c = base_files.get(path), cur_files.get(path)
        if b == c:
            continue
        if b is None:
            action = "added"
        elif c is None:
            action = "deleted"
        else:
            action = "modified"
        content = (Path(workspace_root) / path).read_text(encoding="utf-8", errors="replace") if c else ""
        if SECRET_RE.search(content):
            raise SelfDevelopmentError("changeset contains apparent credential: " + path)
        changes.append({"path": path, "action": action, "base_sha256": b["sha256"] if b else None,
                        "new_sha256": c["sha256"] if c else None, "bytes": c["bytes"] if c else 0})
    return {"schema": "ergynth.self-dev-changeset/v1", "base_digest": base_manifest.get("digest"),
            "workspace_digest": current.get("digest"), "changes": changes,
            "changed_paths": [c["path"] for c in changes], "count": len(changes),
            "digest": _sha_bytes(json.dumps(changes, sort_keys=True).encode())}


def verify_changeset(changeset: dict, base_manifest: dict, workspace_root: str) -> dict:
    recomputed = compute_changes(base_manifest, workspace_root)
    ok = recomputed["digest"] == changeset.get("digest") and recomputed["changed_paths"] == changeset.get("changed_paths")
    return {"ok": ok, "recomputed_digest": recomputed["digest"], "expected_digest": changeset.get("digest")}


def rollback_workspace(base_root: str, workspace_root: str) -> dict:
    """Restore workspace exactly to base snapshot and verify zero diff."""
    base_manifest = snapshot_manifest(base_root)
    ws = Path(workspace_root)
    if ws.exists():
        shutil.rmtree(ws)
    copy_snapshot(base_root, str(ws), base_manifest)
    cur = snapshot_manifest(str(ws))
    changes = compute_changes(base_manifest, str(ws))
    return {"ok": cur["digest"] == base_manifest["digest"] and changes["count"] == 0,
            "digest": cur["digest"], "base_digest": base_manifest["digest"]}


class PublicationError(RuntimeError):
    pass


def publish_changeset(adapter, *, repository: str, base_commit: str, branch: str, manifest: dict,
                      workspace_root: str, changeset: dict, title: str, body: str,
                      expected_tests: list[dict] | None = None) -> dict:
    """Trusted publication orchestration through an adapter owning credentials.

    Adapter methods: verify_repository, get_head, create_branch, commit_files,
    open_pull_request, get_checks, merge_pull_request. No credentials are passed
    to generated code or models.
    """
    if not verify_changeset(changeset, manifest, workspace_root)["ok"]:
        raise PublicationError("changeset verification failed")
    if not changeset.get("changes"):
        raise PublicationError("empty changeset")
    if expected_tests is not None and not all(t.get("passed") is True for t in expected_tests):
        raise PublicationError("tests are not all passing; refusing publication")
    if not adapter.verify_repository(repository, base_commit):
        raise PublicationError("repository identity/base revision verification failed")
    if adapter.get_head(repository) != base_commit:
        raise PublicationError("expected-head mismatch; concurrent work would be overwritten")
    created = adapter.create_branch(repository, branch, base_commit)
    files = {}
    for ch in changeset["changes"]:
        if ch["action"] == "deleted":
            files[ch["path"]] = None
        else:
            files[ch["path"]] = (Path(workspace_root) / ch["path"]).read_bytes()
    committed = adapter.commit_files(repository, branch, files, title)
    pr = adapter.open_pull_request(repository, branch, title, body)
    checks = adapter.get_checks(repository, pr["sha"])
    return {"schema": "ergynth.publication-result/v1", "repository": repository, "base_commit": base_commit,
            "branch": branch, "branch_created": created, "commit": committed, "pull_request": pr,
            "checks": checks, "status": "pr_opened_checks_pending"}


def merge_if_green(adapter, repository: str, pr: dict, *, required_checks: int = 1) -> dict:
    checks = adapter.get_checks(repository, pr["sha"])
    failed = [c for c in checks.get("checks", []) if c.get("conclusion") not in ("success", "neutral", "skipped")]
    passed = [c for c in checks.get("checks", []) if c.get("conclusion") in ("success", "neutral", "skipped")]
    if checks.get("pending") or failed or len(passed) < required_checks:
        return {"merged": False, "reason": "checks_not_green", "checks": checks}
    merged = adapter.merge_pull_request(repository, pr["number"], pr["sha"])
    return {"merged": bool(merged.get("merged")), "merge_commit": merged.get("sha"), "checks": checks}
