#!/usr/bin/env python3
"""Production SQLite lifecycle operations for Ergynth (backup/verify/restore/audit/export/erase).

Restore is fail-closed: manifest digest + integrity + schema version must pass,
a pre-restore safety backup is created, and readiness failure rolls back.
"""
import argparse, json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import db, tenant_lifecycle as tl


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.environ.get("POLSIA_DB") or "polsia.db")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("backup"); b.add_argument("--target", required=True)
    v = sub.add_parser("verify"); v.add_argument("--backup", required=True); v.add_argument("--expected-schema", type=int)
    r = sub.add_parser("restore"); r.add_argument("--backup", required=True); r.add_argument("--expected-schema", type=int); r.add_argument("--pre-restore-backup")
    sub.add_parser("audit")
    e = sub.add_parser("export"); e.add_argument("--tenant", required=True); e.add_argument("--output", required=True)
    x = sub.add_parser("erase"); x.add_argument("--tenant", required=True); x.add_argument("--confirm-tenant", required=True); x.add_argument("--requested-by", default="")
    a = ap.parse_args()
    d = db.Database(a.db)
    if a.cmd == "backup":
        out = d.backup_with_manifest(a.target)
    elif a.cmd == "verify":
        out = db.Database.verify_backup_manifest(a.backup, expected_schema_version=a.expected_schema)
    elif a.cmd == "restore":
        out = d.restore(a.backup, expected_schema_version=a.expected_schema, pre_restore_backup=a.pre_restore_backup)
    elif a.cmd == "audit":
        if not os.path.exists(a.db):
            raise db.DatabaseError("database does not exist")
        conn = d.connect()
        try:
            out = {"readiness": d.readiness(), "integrity": tl.integrity_audit(conn)}
        finally:
            conn.close()
    elif a.cmd in ("export", "erase"):
        conn = d.connect()
        try:
            out = (tl.export_tenant_data(conn, a.tenant) if a.cmd == "export" else
                   tl.erase_tenant_data(conn, a.tenant, confirm_tenant_id=a.confirm_tenant, requested_by=a.requested_by))
        finally:
            conn.close()
        if a.cmd == "export":
            fd = os.open(a.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(out, fh, sort_keys=True, indent=1); fh.flush(); os.fsync(fh.fileno())
            out = {k: v for k, v in out.items() if k != "data"}
    else:
        raise SystemExit(2)
    print(json.dumps(out, sort_keys=True, indent=1))
    raise SystemExit(0 if out.get("ok", True) else 1)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(json.dumps({"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:300]}, sort_keys=True))
        raise SystemExit(1)
