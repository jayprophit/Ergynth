"""Controlled versioned project file mutations (Wave 8 batch 7).

Every mutation validates path safety, size bounds, optional digest preconditions,
creates a new immutable checkpoint version and syncs the development graph.
Deletion and patch operations require the project and path to exist; secret and
protected-policy enforcement is applied by the tool registry layer.
"""
from __future__ import annotations

import difflib
import hashlib
import json
from . import creation


def _safe_new_path(path: str) -> str:
    p = str(path or "").replace("\\", "/").lstrip("./")
    if not p or p.startswith("/") or ".." in p.split("/") or p.startswith(".git"):
        raise creation.CreationError("unsafe project path")
    if any(part in (".env", ".ssh", "node_modules") for part in p.split("/")):
        raise creation.CreationError("forbidden project path")
    if len(p) > 160:
        raise creation.CreationError("project path too long")
    return p


def _apply_version(conn, tenant_id, project_id, r, files, checkpoint, event, detail, summary, changed):
    digest = creation._digest_files(files)
    now = creation._now()
    with creation._write(conn):
        conn.execute("UPDATE creation_projects SET files=?, digest=?, checkpoint=?, status='edited', updated_at=? WHERE id=? AND tenant_id=?",
                     (json.dumps(files, sort_keys=True), digest, checkpoint, now, project_id, tenant_id))
        creation._event(conn, project_id, tenant_id, event, detail)
        creation._record_version_in_tx(conn, project_id, tenant_id, checkpoint, files, digest, summary)
        creation._set_block_dimension_in_tx(conn, project_id, "tested", False)
        creation._set_block_dimension_in_tx(conn, project_id, "verified", False)
        creation._sync_graph(conn, tenant_id, project_id, files=files, reason=event, changed_paths=changed)
    return digest


def create_file(conn, tenant_id: str, project_id: str, path: str, content: str) -> dict:
    r = creation._row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    p = _safe_new_path(path)
    if p in files:
        raise creation.CreationError("file already exists: " + p)
    if not isinstance(content, str) or len(content) > 200_000:
        raise creation.CreationError("file content must be text up to 200000 chars")
    files[p] = content
    checkpoint = int(r["checkpoint"]) + 1
    digest = _apply_version(conn, tenant_id, project_id, r, files, checkpoint, "file_created",
                            {"path": p, "checkpoint": checkpoint}, "Created " + p, [p])
    return {"project_id": project_id, "path": p, "checkpoint": checkpoint, "digest": digest,
            "status": "edited", "file_digest": "sha256:" + hashlib.sha256(content.encode()).hexdigest()}


def delete_file(conn, tenant_id: str, project_id: str, path: str, expected_digest: str | None = None) -> dict:
    r = creation._row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    if path not in files:
        raise creation.CreationError("unknown project file: " + str(path))
    actual = "sha256:" + hashlib.sha256(files[path].encode()).hexdigest()
    if expected_digest and actual != expected_digest:
        raise creation.CreationError("file digest precondition failed: expected %s actual %s" % (expected_digest, actual))
    if len(files) <= 1:
        raise creation.CreationError("cannot delete the last project file")
    del files[path]
    checkpoint = int(r["checkpoint"]) + 1
    digest = _apply_version(conn, tenant_id, project_id, r, files, checkpoint, "file_deleted",
                            {"path": path, "checkpoint": checkpoint}, "Deleted " + path, [path])
    return {"project_id": project_id, "path": path, "checkpoint": checkpoint, "digest": digest,
            "deleted_sha256": actual}


def apply_patch(conn, tenant_id: str, project_id: str, path: str, expected_digest: str, patches: list) -> dict:
    r = creation._row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    if path not in files:
        raise creation.CreationError("unknown project file: " + str(path))
    current = files[path]
    actual = "sha256:" + hashlib.sha256(current.encode()).hexdigest()
    if actual != expected_digest:
        raise creation.CreationError("file digest precondition failed (stale write): expected %s actual %s" % (expected_digest, actual))
    if not isinstance(patches, list) or not patches or len(patches) > 20:
        raise creation.CreationError("patches must be a non-empty list (max 20)")
    updated = current
    for i, patch in enumerate(patches):
        if not isinstance(patch, dict) or not isinstance(patch.get("find"), str) or not isinstance(patch.get("replace"), str):
            raise creation.CreationError("patch %d requires find and replace strings" % i)
        find = patch["find"]
        if not find or len(find) > 20000 or len(patch["replace"]) > 20000:
            raise creation.CreationError("patch sizes out of bounds")
        count = updated.count(find)
        if count != 1:
            raise creation.CreationError("patch %d find string must match exactly once (matched %d)" % (i, count))
        updated = updated.replace(find, patch["replace"], 1)
    if len(updated) > 200_000:
        raise creation.CreationError("patched file exceeds size limit")
    files[path] = updated
    checkpoint = int(r["checkpoint"]) + 1
    digest = _apply_version(conn, tenant_id, project_id, r, files, checkpoint, "file_patched",
                            {"path": path, "patches": len(patches), "prior_file_digest": actual,
                             "checkpoint": checkpoint}, "Patched " + path, [path])
    return {"project_id": project_id, "path": path, "checkpoint": checkpoint, "digest": digest,
            "prior_file_digest": actual, "new_file_digest": "sha256:" + hashlib.sha256(updated.encode()).hexdigest(),
            "status": "edited"}


def compare_versions(conn, tenant_id: str, project_id: str, version_a: int, version_b: int) -> dict:
    creation._row(conn, tenant_id, project_id)
    va = conn.execute("SELECT files FROM creation_versions WHERE project_id=? AND tenant_id=? AND version=?",
                      (project_id, tenant_id, int(version_a))).fetchone()
    vb = conn.execute("SELECT files FROM creation_versions WHERE project_id=? AND tenant_id=? AND version=?",
                      (project_id, tenant_id, int(version_b))).fetchone()
    if va is None or vb is None:
        raise creation.CreationError("version not found")
    fa, fb = json.loads(va["files"]), json.loads(vb["files"])
    diffs = []; out = {}
    for path in sorted(set(fa) | set(fb)):
        a = fa.get(path, ""); b = fb.get(path, "")
        if a != b:
            out[path] = {"before_sha256": "sha256:" + hashlib.sha256(a.encode()).hexdigest(),
                         "after_sha256": "sha256:" + hashlib.sha256(b.encode()).hexdigest(),
                         "diff": "".join(difflib.unified_diff(a.splitlines(True), b.splitlines(True),
                                                              fromfile="v%d/%s" % (int(version_a), path),
                                                              tofile="v%d/%s" % (int(version_b), path)))[:12000]}
            diffs.append(path)
    return {"project_id": project_id, "version_a": int(version_a), "version_b": int(version_b),
            "changed_paths": diffs, "diffs": out}
