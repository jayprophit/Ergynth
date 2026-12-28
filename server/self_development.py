"""Stage 107 foundations: immutable streaming snapshots, protected changesets,
exact staged-content publication and strict test/check/head qualification.

Publication credentials stay inside the trusted adapter and are never passed to
model context or generated code. Agents cannot alter governance/evidence paths.
"""
from __future__ import annotations

import hashlib, json, os, re, secrets, shutil, stat, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from . import ai_tools

PROTECTED_PREFIXES = tuple(dict.fromkeys(ai_tools.PROTECTED_PREFIXES + (
    "docs/evidence/", "requirements/", ".github/", "server/approvals.py", "server/budgets.py",
    "server/containment.py", "server/repo_execution.py", "server/self_development.py",
    "server/requirements.py", "server/requirements_scheduler.py", "server/engineering_teams.py",
    "server/project_profiles.py", "server/native_tools.py", "server/tools.py", "server/providers.py",
    "server/repo_intel.py", "server/ai_tools.py", "server/ai_runtime.py", "server/ai_teams.py",
)))
IGNORED_DIRS = {".git", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache", ".venv", "venv", "graphify-out"}
IGNORED_EXT = {".pyc", ".pyo"}
MAX_FILES = 5000
MAX_FILE_BYTES = 64_000_000
MAX_TOTAL_BYTES = 256_000_000
HASH_CHUNK = 1 << 20
SECRET_RE = ai_tools.SECRET_RE


class SelfDevelopmentError(ValueError):
    pass


def _sha_bytes(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _hash_file(path: Path) -> tuple[str, int]:
    if os.path.islink(path) or not path.is_file():
        raise SelfDevelopmentError("non-regular or symlink path rejected: " + str(path))
    h = hashlib.sha256(); size = 0
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SelfDevelopmentError("non-regular file rejected: " + str(path))
        with os.fdopen(fd, "rb", closefd=False) as fh:
            for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
                size += len(chunk)
                if size > MAX_FILE_BYTES:
                    raise SelfDevelopmentError("file exceeds per-file size bound: " + str(path))
                h.update(chunk)
    finally:
        os.close(fd)
    return "sha256:" + h.hexdigest(), size


def _scan_secret_file(path: Path):
    fd = os.open(str(path), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    try:
        overlap = ""
        with os.fdopen(fd, "rb", closefd=False) as fh:
            for chunk in iter(lambda: fh.read(HASH_CHUNK), b""):
                text = overlap + chunk.decode("utf-8", "ignore")
                if SECRET_RE.search(text):
                    raise SelfDevelopmentError("changeset contains apparent credential: " + str(path))
                overlap = text[-128:]
    finally:
        os.close(fd)


def _iter_files(root: str):
    base = Path(root)
    for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
        dirnames[:] = sorted(d for d in dirnames if d not in IGNORED_DIRS and not os.path.islink(os.path.join(dirpath, d)))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            rel = p.relative_to(base).as_posix()
            if p.suffix in IGNORED_EXT: continue
            yield rel, p


def snapshot_manifest(root: str, *, max_files: int = MAX_FILES, max_file_bytes: int = MAX_FILE_BYTES,
                      max_total_bytes: int = MAX_TOTAL_BYTES) -> dict:
    base = Path(root)
    if not base.is_dir():
        raise SelfDevelopmentError("snapshot root is not a directory")
    files = {}; total = 0
    for rel, p in _iter_files(root):
        if len(files) >= max_files:
            raise SelfDevelopmentError("snapshot exceeds bounded file limit")
        if ".." in rel.split("/") or rel.startswith("/"):
            raise SelfDevelopmentError("unsafe snapshot path")
        sha, size = _hash_file(p)
        if size > max_file_bytes:
            raise SelfDevelopmentError("snapshot file exceeds per-file bound: " + rel)
        total += size
        if total > max_total_bytes:
            raise SelfDevelopmentError("snapshot exceeds aggregate byte bound")
        files[rel] = {"sha256": sha, "bytes": size,
                      "mode": "100755" if (os.stat(p, follow_symlinks=False).st_mode & 0o111) else "100644"}
    digest_payload = json.dumps(files, sort_keys=True, separators=(",", ":")).encode()
    return {"schema": "ergynth.snapshot-manifest/v2", "files": files, "file_count": len(files),
            "total_bytes": total, "digest": _sha_bytes(digest_payload),
            "limits": {"max_files": max_files, "max_file_bytes": max_file_bytes,
                       "max_total_bytes": max_total_bytes},
            "excluded_policy": {"directories": sorted(IGNORED_DIRS), "extensions": sorted(IGNORED_EXT)}}


def copy_snapshot(source_root: str, workspace_root: str, manifest: dict | None = None) -> dict:
    manifest = manifest or snapshot_manifest(source_root)
    ws = Path(workspace_root)
    if ws.exists():
        raise SelfDevelopmentError("workspace destination already exists")
    ws.mkdir(parents=True)
    total = 0
    for rel, meta in manifest["files"].items():
        if ".." in rel.split("/") or rel.startswith("/"):
            raise SelfDevelopmentError("unsafe snapshot path")
        src = Path(source_root) / rel; dst = ws / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        h = hashlib.sha256(); size = 0
        with open(src, "rb") as inf, open(dst, "wb") as outf:
            for chunk in iter(lambda: inf.read(HASH_CHUNK), b""):
                size += len(chunk); h.update(chunk); outf.write(chunk)
        if "sha256:" + h.hexdigest() != meta["sha256"] or size != meta["bytes"]:
            raise SelfDevelopmentError("snapshot source changed during copy: " + rel)
        total += size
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
        if b == c: continue
        action = "added" if b is None else ("deleted" if c is None else "modified")
        if c is not None:
            _scan_secret_file(Path(workspace_root) / path)
        changes.append({"path": path, "action": action, "base_sha256": b["sha256"] if b else None,
                        "new_sha256": c["sha256"] if c else None, "bytes": c["bytes"] if c else 0,
                        "base_mode": b.get("mode", "100644") if b else None,
                        "new_mode": c.get("mode", "100644") if c else None})
    return {"schema": "ergynth.self-dev-changeset/v2", "base_digest": base_manifest.get("digest"),
            "workspace_digest": current.get("digest"), "changes": changes,
            "changed_paths": [c["path"] for c in changes], "count": len(changes),
            "digest": _sha_bytes(json.dumps(changes, sort_keys=True).encode())}


def verify_changeset(changeset: dict, base_manifest: dict, workspace_root: str) -> dict:
    recomputed = compute_changes(base_manifest, workspace_root)
    ok = (recomputed["digest"] == changeset.get("digest")
          and recomputed["workspace_digest"] == changeset.get("workspace_digest")
          and recomputed["changed_paths"] == changeset.get("changed_paths"))
    return {"ok": ok, "recomputed_digest": recomputed["digest"], "expected_digest": changeset.get("digest")}


def stage_changeset_content(base_manifest: dict, workspace_root: str, changeset: dict) -> dict:
    """Read and hash each changed file once; return exact bytes to publish."""
    if not changeset.get("changes"):
        raise SelfDevelopmentError("empty changeset")
    staged = {}
    for ch in changeset["changes"]:
        path = ch["path"]
        if ".." in path.split("/") or path.startswith("/") or is_protected(path):
            raise SelfDevelopmentError("unsafe/protected path in changeset: " + path)
        fp = Path(workspace_root) / path
        if ch["action"] == "deleted":
            if fp.exists() or os.path.islink(fp):
                raise SelfDevelopmentError("deleted file reappeared before staging: " + path)
            staged[path] = None
            continue
        if not fp.exists() or os.path.islink(fp):
            raise SelfDevelopmentError("changed file disappeared or became symlink: " + path)
        sha, size = _hash_file(fp)
        if sha != ch.get("new_sha256") or size != int(ch.get("bytes", -1)):
            raise SelfDevelopmentError("workspace changed after changeset verification: " + path)
        data = fp.read_bytes()
        if _sha_bytes(data) != sha:
            raise SelfDevelopmentError("workspace read race detected: " + path)
        staged[path] = data
    # Detect unexpected workspace modifications that are not represented in the verified changeset.
    current = snapshot_manifest(workspace_root)
    if current["digest"] != changeset.get("workspace_digest"):
        raise SelfDevelopmentError("workspace changed outside verified changeset")
    return staged


def rollback_workspace(base_root: str, workspace_root: str) -> dict:
    base_manifest = snapshot_manifest(base_root)
    ws = Path(workspace_root)
    if ws.exists(): shutil.rmtree(ws)
    copy_snapshot(base_root, str(ws), base_manifest)
    cur = snapshot_manifest(str(ws)); changes = compute_changes(base_manifest, str(ws))
    return {"ok": cur["digest"] == base_manifest["digest"] and changes["count"] == 0,
            "digest": cur["digest"], "base_digest": base_manifest["digest"]}


class PublicationError(RuntimeError):
    pass


def _parse_iso(value) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise PublicationError("missing timestamp")
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise PublicationError("invalid timestamp") from exc


EVIDENCE_MAX_AGE_SECONDS = 3600
CLOCK_SKEW_SECONDS = 300


def build_test_evidence(*, repository: str, base_commit: str, changeset: dict, environment: str,
                        commands: list[str], exit_codes: list[int], tests_run: int, failures: int = 0,
                        errors: int = 0, started_at: str | None = None, finished_at: str | None = None,
                        receipt: str | None = None, runner_id: str = "ergynth-trusted-runner",
                        attempt_id: str = "attempt-1") -> dict:
    started_at = started_at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    finished_at = finished_at or started_at
    payload = {"repository": repository, "base_commit": base_commit, "changeset_digest": changeset.get("digest"),
               "tested_tree_digest": changeset.get("workspace_digest"), "environment": environment,
               "commands": list(commands), "exit_codes": list(exit_codes), "tests_run": int(tests_run),
               "failures": int(failures), "errors": int(errors), "started_at": started_at, "finished_at": finished_at,
               "runner_id": runner_id, "attempt_id": attempt_id}
    digest = _sha_bytes(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode())
    payload.update({"passed": bool(int(tests_run) > 0 and not failures and not errors and all(x == 0 for x in exit_codes)),
                    "receipt": receipt or digest})
    return payload


def _evidence_receipt_payload(ev: dict) -> dict:
    return {k: ev.get(k) for k in ("repository", "base_commit", "changeset_digest", "tested_tree_digest",
                                   "environment", "commands", "exit_codes", "tests_run", "failures", "errors",
                                   "started_at", "finished_at", "runner_id", "attempt_id")}


def validate_test_evidence(expected_tests, repository: str, base_commit: str, changeset: dict, *,
                           trusted_runner_ids: list[str] | None = None, current_attempt_id: str | None = None,
                           now: datetime | None = None, max_age_seconds: float = EVIDENCE_MAX_AGE_SECONDS,
                           clock_skew_seconds: float = CLOCK_SKEW_SECONDS) -> list[str]:
    errors = []
    if not isinstance(expected_tests, list) or not expected_tests:
        return ["non-empty test evidence collection required"]
    if not isinstance(trusted_runner_ids, list) or not trusted_runner_ids or any(not isinstance(x, str) or not x for x in trusted_runner_ids):
        return ["trusted_runner_ids must be a non-empty allowlist"]
    if now is None:
        now = datetime.now(timezone.utc)
    elif now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    for i, ev in enumerate(expected_tests):
        if not isinstance(ev, dict):
            errors.append("test evidence %d must be object" % i); continue
        if ev.get("repository") != repository: errors.append("test evidence %d repository mismatch" % i)
        if ev.get("base_commit") != base_commit: errors.append("test evidence %d base_commit mismatch" % i)
        if ev.get("changeset_digest") != changeset.get("digest"): errors.append("test evidence %d changeset mismatch" % i)
        if ev.get("tested_tree_digest") != changeset.get("workspace_digest"): errors.append("test evidence %d tested tree mismatch" % i)
        if ev.get("runner_id") not in trusted_runner_ids: errors.append("test evidence %d untrusted runner_id" % i)
        if not isinstance(ev.get("attempt_id"), str) or not ev["attempt_id"].strip(): errors.append("test evidence %d attempt_id missing" % i)
        elif current_attempt_id is not None and ev.get("attempt_id") != current_attempt_id:
            errors.append("test evidence %d superseded attempt_id" % i)
        if not isinstance(ev.get("environment"), str) or not ev["environment"].strip(): errors.append("test evidence %d environment missing" % i)
        cmds = ev.get("commands")
        if not isinstance(cmds, list) or not cmds or any(not isinstance(c, str) or not c.strip() for c in cmds):
            errors.append("test evidence %d commands invalid" % i)
        exits = ev.get("exit_codes")
        if not isinstance(exits, list) or not exits or len(exits) != len(cmds) or any(type(c) is not int or c != 0 for c in exits):
            errors.append("test evidence %d exit codes invalid" % i)
        for k in ("tests_run", "failures", "errors"):
            if type(ev.get(k)) is not int or ev[k] < 0: errors.append("test evidence %d %s invalid" % (i, k))
        if type(ev.get("tests_run")) is not int or ev["tests_run"] <= 0: errors.append("test evidence %d tests_run must be > 0" % i)
        if ev.get("failures") != 0 or ev.get("errors") != 0: errors.append("test evidence %d has failures/errors" % i)
        if ev.get("passed") is not True: errors.append("test evidence %d not passed" % i)
        try:
            st = _parse_iso(ev.get("started_at")); fn = _parse_iso(ev.get("finished_at"))
            if st.tzinfo is None: st = st.replace(tzinfo=timezone.utc)
            if fn.tzinfo is None: fn = fn.replace(tzinfo=timezone.utc)
            if fn < st: errors.append("test evidence %d finished before started" % i)
            if fn > now + timedelta(seconds=float(clock_skew_seconds)):
                errors.append("test evidence %d timestamp in the future" % i)
            if (now - fn).total_seconds() > float(max_age_seconds):
                errors.append("test evidence %d expired" % i)
        except PublicationError as exc:
            errors.append("test evidence %d %s" % (i, exc))
        # Receipt must exactly match recomputed digest over trusted-runner-attested payload.
        expected_receipt = _sha_bytes(json.dumps(_evidence_receipt_payload(ev), sort_keys=True, separators=(",", ":")).encode())
        if ev.get("receipt") != expected_receipt:
            errors.append("test evidence %d receipt digest mismatch" % i)
    return errors


def _git_blob_sha(data: bytes) -> str:
    """Git SHA-256 object id for a blob (GitHub SHA-256 repositories report these)."""
    return "sha256:" + hashlib.sha256(b"blob " + str(len(data)).encode("ascii") + b"\0" + data).hexdigest()


def _remote_tree_expected(base_manifest: dict, staged: dict, changeset: dict, workspace_root: str | None = None) -> dict:
    tree = {}
    for path, meta in base_manifest.get("files", {}).items():
        tree[path] = {"sha256": meta["sha256"], "bytes": meta.get("bytes"), "mode": meta.get("mode", "100644")}
    for ch in changeset.get("changes", []):
        path = ch["path"]
        if ch["action"] == "deleted":
            tree.pop(path, None)
        else:
            data = staged[path]
            tree[path] = {"sha256": _sha_bytes(data), "bytes": len(data),
                          "mode": ch.get("new_mode", "100644")}
    if workspace_root is not None:
        for path, meta in tree.items():
            if path in staged and staged[path] is not None:
                data = staged[path]
            else:
                raw = Path(workspace_root) / path
                if raw.is_symlink() or not raw.is_file():
                    raise PublicationError("expected tree file unavailable: " + path)
                data = raw.read_bytes()
            meta["git_sha256"] = _git_blob_sha(data)
    return tree


def _normalise_remote_tree(remote: dict) -> dict:
    if not isinstance(remote, dict):
        raise PublicationError("remote tree manifest invalid")
    out = {}
    for p, meta in remote.items():
        if not isinstance(p, str) or not isinstance(meta, dict):
            raise PublicationError("remote tree manifest entry invalid")
        parts = p.split("/")
        if any(part in IGNORED_DIRS for part in parts[:-1]) or Path(p).suffix in IGNORED_EXT:
            continue
        sha = meta.get("sha256", meta.get("sha"))
        if isinstance(sha, str) and not sha.startswith("sha256:"):
            sha = "sha256:" + sha
        entry = {"sha256": sha, "bytes": meta.get("bytes"), "mode": meta.get("mode", "100644")}
        if isinstance(meta.get("digest_format"), str):
            entry["digest_format"] = meta["digest_format"]
        out[p] = entry
    return out


def _remote_tree_matches(remote: dict, expected: dict) -> bool:
    if set(remote) != set(expected):
        return False
    for p, want in expected.items():
        got = remote[p]
        if got.get("bytes") != want.get("bytes") or got.get("mode", "100644") != want.get("mode", "100644"):
            return False
        if got.get("digest_format") == "git_blob_sha256":
            if got.get("sha256") != want.get("git_sha256"):
                return False
        elif got.get("sha256") != want.get("sha256"):
            return False
    return True


def publish_changeset(adapter, *, repository: str, base_commit: str, branch: str, manifest: dict,
                      workspace_root: str, changeset: dict, title: str, body: str,
                      expected_tests: list[dict] | None = None, trusted_runner_ids: list[str] | None = None,
                      current_attempt_id: str | None = None, target_branch: str = "main",
                      now: datetime | None = None, max_age_seconds: float = EVIDENCE_MAX_AGE_SECONDS) -> dict:
    """Trusted publication orchestration with strict evidence, remote integrity and PR binding."""
    if not isinstance(expected_tests, list) or not expected_tests:
        raise PublicationError("expected_tests evidence is required for autonomous publication")
    if not verify_changeset(changeset, manifest, workspace_root)["ok"]:
        raise PublicationError("changeset verification failed")
    ev_errors = validate_test_evidence(expected_tests, repository, base_commit, changeset,
                                       trusted_runner_ids=trusted_runner_ids, current_attempt_id=current_attempt_id,
                                       now=now, max_age_seconds=max_age_seconds)
    if ev_errors:
        raise PublicationError("test evidence invalid: " + "; ".join(ev_errors[:5]))
    if not changeset.get("changes"):
        raise PublicationError("empty changeset")
    if not adapter.verify_repository(repository, base_commit):
        raise PublicationError("repository identity/base revision verification failed")
    if adapter.get_head(repository) != base_commit:
        raise PublicationError("expected-head mismatch; concurrent work would be overwritten")
    staged = stage_changeset_content(manifest, workspace_root, changeset)
    expected_tree = _remote_tree_expected(manifest, staged, changeset, workspace_root)
    if not adapter.create_branch(repository, branch, base_commit):
        raise PublicationError("branch creation failed")
    committed = adapter.commit_files(repository, branch, staged, title)
    commit_sha = committed.get("sha") if isinstance(committed, dict) else committed
    if not isinstance(commit_sha, str) or not commit_sha:
        raise PublicationError("adapter returned invalid commit identity")
    if adapter.get_branch_head(repository, branch) != commit_sha:
        raise PublicationError("remote branch head does not match published commit")
    remote_tree = _normalise_remote_tree(adapter.get_remote_tree_manifest(repository, commit_sha))
    if not _remote_tree_matches(remote_tree, expected_tree):
        raise PublicationError("remote tree does not match approved base plus staged changeset")
    pr = adapter.open_pull_request(repository, branch, target_branch, title, body)
    pr_full = adapter.get_pull_request(repository, pr["number"])
    head = pr_full.get("head") or {}
    base = pr_full.get("base") or {}
    if head.get("ref") != branch or head.get("sha") != commit_sha:
        raise PublicationError("opened PR head does not match published branch/commit")
    if base.get("ref") != target_branch or base.get("sha") != base_commit:
        raise PublicationError("opened PR base does not match approved target/base revision")
    if adapter.get_pr_head(repository, pr["number"]) != commit_sha:
        raise PublicationError("PR head check mismatch")
    if adapter.get_head(repository, target_branch) != base_commit:
        raise PublicationError("target branch advanced during publication")
    checks = adapter.get_checks(repository, commit_sha)
    return {"schema": "ergynth.publication-result/v1", "repository": repository, "base_commit": base_commit,
            "target_branch": target_branch, "branch": branch, "commit": commit_sha,
            "pull_request": {"number": pr["number"], "sha": commit_sha, "head": head, "base": base},
            "checks": checks, "published_paths": changeset["changed_paths"],
            "published_blob_digests": {p: (_sha_bytes(b) if b is not None else None) for p, b in staged.items()},
            "remote_tree_digest": _sha_bytes(json.dumps(remote_tree, sort_keys=True).encode()),
            "changeset_digest": changeset["digest"],
            "test_evidence_receipts": [e["receipt"] for e in expected_tests],
            "status": "pr_opened_checks_pending"}


def merge_if_green(adapter, repository: str, pr: dict, *, required_checks: list[str] | None = None,
                   policy: dict | None = None, target_branch: str = "main") -> dict:
    if required_checks is None:
        if hasattr(adapter, "get_required_checks"):
            try:
                required_checks = adapter.get_required_checks(repository, target_branch)
            except Exception as exc:
                return {"merged": False, "reason": "required_check_discovery_failed", "error": type(exc).__name__}
        else:
            return {"merged": False, "reason": "required_checks_not_specified"}
    if not isinstance(required_checks, list) or not required_checks or any(not isinstance(x, str) or not x for x in required_checks):
        return {"merged": False, "reason": "required_checks_not_specified"}
    policy = policy or {}
    allowed_non_success = policy.get("allowed_non_success") or {}
    trusted_issuers = policy.get("trusted_issuers")
    require_issuer = bool(policy.get("require_issuer", False))
    checks = adapter.get_checks(repository, pr.get("sha"))
    check_list = checks.get("checks") if isinstance(checks, dict) else None
    if not isinstance(check_list, list):
        return {"merged": False, "reason": "checks_unavailable", "checks": checks}
    if checks.get("pending"):
        return {"merged": False, "reason": "checks_pending", "checks": checks}
    if checks.get("repository") not in (None, repository) or checks.get("head_sha") not in (None, pr.get("sha")):
        return {"merged": False, "reason": "checks_revision_mismatch"}
    by_name = {}
    for c in check_list:
        if isinstance(c, dict) and isinstance(c.get("name"), str):
            by_name.setdefault(c["name"], []).append(c)
    failures = []
    for name in required_checks:
        entries = by_name.get(name, [])
        if not entries:
            failures.append(name + ":missing"); continue
        for c in entries:
            head_sha = c.get("head_sha")
            if not isinstance(head_sha, str) or not head_sha:
                failures.append(name + ":missing_head_sha"); continue
            if head_sha != pr.get("sha"):
                failures.append(name + ":stale_head"); continue
            if c.get("repository") not in (None, repository):
                failures.append(name + ":repository_mismatch"); continue
            if require_issuer and not c.get("issuer"):
                failures.append(name + ":missing_issuer"); continue
            if isinstance(trusted_issuers, list) and c.get("issuer") and c.get("issuer") not in trusted_issuers:
                failures.append(name + ":untrusted_issuer"); continue
            conclusion = c.get("conclusion")
            if conclusion == "success": continue
            allowed = allowed_non_success.get(name)
            if isinstance(allowed, list) and conclusion in allowed and conclusion in ("skipped", "neutral"):
                continue
            failures.append(name + ":" + str(conclusion))
    if failures:
        return {"merged": False, "reason": "required_checks_not_green", "failures": failures, "checks": checks}
    if not hasattr(adapter, "get_pr_head"):
        return {"merged": False, "reason": "pr_head_verification_unavailable"}
    if adapter.get_pr_head(repository, pr.get("number")) != pr.get("sha"):
        return {"merged": False, "reason": "pr_head_changed"}
    expected_base = (pr.get("base") or {}).get("sha") or pr.get("base_commit")
    if expected_base and adapter.get_head(repository, target_branch) != expected_base:
        return {"merged": False, "reason": "target_branch_changed", "expected_base": expected_base}
    merged = adapter.merge_pull_request(repository, pr["number"], pr["sha"])
    return {"merged": bool(merged.get("merged")), "merge_commit": merged.get("sha"),
            "checks": checks, "required_checks": required_checks}
