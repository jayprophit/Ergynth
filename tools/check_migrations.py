#!/usr/bin/env python3
"""Pre-publication migration invariant check (Stage 109A.2).

Run before committing any new migration, against the refreshed remote head:
    python3 tools/check_migrations.py
Exit code 0 only when versions are unique, contiguous from 1 and filenames valid.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server import migration_guard as mg  # noqa: E402


def main():
    directory = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "server" / "migrations"
    report = mg.scan(directory)
    summary = {"ok": report["ok"], "count": report["count"], "max_version": report["max_version"],
               "duplicates": report["duplicates"], "missing_versions": report["missing_versions"],
               "issues": report["issues"]}
    print(json.dumps(summary, indent=1, sort_keys=True))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
