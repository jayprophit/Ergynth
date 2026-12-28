"""Stage 109A.2: permanent migration coordination invariant for concurrent sessions.

Multiple engineering sessions push to Ergynth concurrently. Twice, two different
migrations claimed the same numeric version (031 and 033). This module makes that
class of collision a hard, fast failure:

- ``scan`` inspects the migrations directory and reports duplicates, gaps,
  ordering and per-file checksums;
- ``assert_valid`` raises ``MigrationGuardError`` when the invariant is broken;
- ``Database.migrate`` calls the invariant check before applying anything;
- the CLI ``tools/check_migrations.py`` allows pre-publication validation.

Interim distributed coordination rule (documented limitation): because independent
GitHub sessions cannot share a local lock, the reservation protocol is
"claim the next version in the same push as the migration, verify
``scan()`` reports ok against the refreshed remote head, and never reuse a
published version number". The merge-time invariant is the uniqueness check
enforced here and in CI.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

FILENAME_RE = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")


class MigrationGuardError(ValueError):
    pass


def scan(migrations_dir):
    directory = Path(migrations_dir)
    files = sorted(directory.glob("*.sql"))
    versions = {}
    issues = []
    entries = []
    for path in files:
        match = FILENAME_RE.match(path.name)
        if not match:
            issues.append({"code": "invalid_filename", "file": path.name})
            continue
        version = int(match.group(1))
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        entries.append({"version": version, "file": path.name, "sha256": digest})
        if version in versions:
            issues.append({"code": "duplicate_version", "version": version,
                           "files": sorted([versions[version], path.name])})
        else:
            versions[version] = path.name
    ordered = sorted(entries, key=lambda e: (e["version"], e["file"]))
    expected = list(range(1, max(versions) + 1)) if versions else []
    missing = [v for v in expected if v not in versions]
    for v in missing:
        issues.append({"code": "missing_version", "version": v})
    out_of_order = any(ordered[i]["version"] > ordered[i + 1]["version"] for i in range(len(ordered) - 1))
    return {"schema": "ergynth.migration-guard/v1", "directory": str(directory),
            "count": len(entries), "max_version": max(versions) if versions else 0,
            "unique_versions": len(versions), "duplicates": [i for i in issues if i["code"] == "duplicate_version"],
            "missing_versions": missing, "out_of_order": out_of_order,
            "issues": issues, "ok": not issues and not out_of_order, "entries": ordered}


def assert_valid(migrations_dir):
    report = scan(migrations_dir)
    if not report["ok"]:
        raise MigrationGuardError("migration invariant violated: " + json.dumps(report["issues"])[:500])
    return report


def checksum_manifest(migrations_dir):
    report = scan(migrations_dir)
    return {"schema": "ergynth.migration-checksums/v1",
            "checksums": {e["file"]: e["sha256"] for e in report["entries"]}}


def compare_checksums(previous_manifest, migrations_dir):
    """Detect post-publication edits to already-applied migration files."""
    current = checksum_manifest(migrations_dir)["checksums"]
    changed = []
    for name, old in sorted((previous_manifest or {}).get("checksums", {}).items()):
        if name in current and current[name] != old:
            changed.append({"file": name, "previous": old, "current": current[name]})
    removed = sorted(name for name in (previous_manifest or {}).get("checksums", {}) if name not in current)
    return {"ok": not changed and not removed, "changed": changed, "removed": removed}
