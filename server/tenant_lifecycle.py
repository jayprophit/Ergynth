"""Tenant-scoped export, erasure and database integrity lifecycle operations.

Erasure removes every row belonging to a tenant in FK-safe child-before-parent
order inside one serialised transaction, and writes a durable receipt outside
the tenant scope. Export is bounded and deterministic. All operations are
tenant-scoped and never expose another tenant's rows.
"""
from __future__ import annotations

import hashlib, json, secrets, time

GLOBAL_TABLES = {"schema_migrations", "tenant_erasure_receipts"}
MAX_EXPORT_ROWS = 100000


class TenantLifecycleError(Exception):
    pass


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _table_meta(conn):
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    meta = {}
    for t in tables:
        if t in GLOBAL_TABLES:
            continue
        cols = [r[1] for r in conn.execute("PRAGMA table_info(%s)" % _q(t))]
        fks = [{"from": r[3], "parent": r[2], "to": r[4], "on_delete": r[6]}
               for r in conn.execute("PRAGMA foreign_key_list(%s)" % _q(t))]
        meta[t] = {"columns": cols, "fks": fks}
    return meta


def tenant_inventory(conn) -> dict:
    meta = _table_meta(conn)
    direct = sorted(t for t, m in meta.items() if "tenant_id" in m["columns"])
    has_tenants = "tenants" in meta
    owned = set(direct) | ({"tenants"} if has_tenants else set())
    dependents = []
    for t, m in meta.items():
        if t in owned:
            continue
        rel = [f for f in m["fks"] if f["parent"] in owned]
        if rel:
            dependents.append({"table": t, "foreign_keys": rel})
    return {"tenant_tables": len(direct), "tables": direct, "tenants_table": has_tenants,
            "dependent_tables": dependents}


def _delete_plan(conn):
    meta = _table_meta(conn)
    owned = {t for t, m in meta.items() if "tenant_id" in m["columns"]}
    if "tenants" in meta:
        owned.add("tenants")
    plan = {}
    for t in owned:
        if t == "tenants":
            plan[t] = ("DELETE FROM \"tenants\" WHERE \"id\" = ?", [t])
        else:
            plan[t] = ("DELETE FROM %s WHERE \"tenant_id\" = ?" % _q(t), [t])
    # Tables without tenant_id but with a FK to an owner: filter via tenant's parent rows.
    for t, m in meta.items():
        if t in owned:
            continue
        conditions, params = [], []
        for fk in m["fks"]:
            parent = fk["parent"]
            if parent not in owned:
                continue
            pcol = fk["to"] or "id"
            if parent == "tenants":
                sub = 'SELECT "id" FROM "tenants" WHERE "id" = ?'
            else:
                sub = 'SELECT %s FROM %s WHERE "tenant_id" = ?' % (_q(pcol), _q(parent))
            conditions.append('%s IN (%s)' % (_q(fk["from"]), sub))
            params.append(parent)
        if conditions:
            plan[t] = ('DELETE FROM %s WHERE ' % _q(t) + " OR ".join(conditions), params)
    # Edges child -> parent for FK relationships in the plan.
    edges = {t: set() for t in plan}
    for t in plan:
        for fk in meta[t]["fks"]:
            if fk["parent"] in plan and fk["parent"] != t:
                edges[fk["parent"]].add(t)
    # Kahn children-first: a parent waits until all referencing children are handled.
    order, remaining = [], dict(edges)
    while remaining:
        ready = sorted(t for t, deps in remaining.items() if not deps)
        if not ready:
            raise TenantLifecycleError("cyclic FK dependency prevents safe tenant erasure: " + ",".join(sorted(remaining)))
        for t in ready:
            order.append(t); remaining.pop(t)
        for deps in remaining.values():
            deps.difference_update(ready)
    return plan, order


def export_tenant_data(conn, tenant_id: str, *, max_rows: int = MAX_EXPORT_ROWS) -> dict:
    """Export all tenant-scoped rows deterministically with counts and digest."""
    if not tenant_id:
        raise TenantLifecycleError("tenant_id required")
    row = conn.execute("SELECT * FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
    if not row:
        raise TenantLifecycleError("tenant not found")
    plan, order = _delete_plan(conn)
    # Read parent-owned tables before dependents to collect lookup ids.
    export = {"tenants": [dict(row)]}
    counts, total = {"tenants": 1}, 1
    lookup = {"tenants": {"id": [tenant_id]}}
    meta = _table_meta(conn)
    # Build deterministic order parents before children (reverse delete order).
    for t in reversed(order):
        if t == "tenants":
            continue
        conditions, params = [], []
        if "tenant_id" in meta[t]["columns"]:
            conditions.append('"tenant_id" = ?'); params.append(tenant_id)
        else:
            for fk in meta[t]["fks"]:
                parent = fk["parent"]
                if parent not in export:
                    continue
                vals = lookup.get(parent, {}).get(fk["to"] or "id", [])
                if vals:
                    conditions.append('%s IN (%s)' % (_q(fk["from"]), ",".join("?" * len(vals))))
                    params.extend(vals)
        if not conditions:
            continue
        where = " OR ".join(conditions)
        rows = conn.execute("SELECT * FROM %s WHERE %s LIMIT ?" % (_q(t), where), params + [max_rows + 1]).fetchall()
        if len(rows) > max_rows or total + len(rows) > max_rows:
            raise TenantLifecycleError("tenant export exceeds bounded row limit")
        data = [dict(r) for r in rows]
        if data:
            export[t] = data; counts[t] = len(data); total += len(data)
            for key in meta[t]["columns"]:
                if key in ("id",) or key in {f["to"] for f in meta[t]["fks"]}:
                    vals = sorted({r[key] for r in data if r.get(key) is not None})
                    lookup.setdefault(t, {})[key] = vals
    canonical = json.dumps(export, sort_keys=True, separators=(",", ":"), default=str)
    return {"schema": "ergynth.tenant-export/v1", "tenant_id": tenant_id, "exported_at":
            time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "counts": counts,
            "total_rows": total, "sha256": "sha256:" + hashlib.sha256(canonical.encode()).hexdigest(),
            "data": export}


def erase_tenant_data(conn, tenant_id: str, *, confirm_tenant_id: str, requested_by: str = "") -> dict:
    """Delete every tenant-owned row atomically and write a durable receipt."""
    if not tenant_id or confirm_tenant_id != tenant_id:
        raise TenantLifecycleError("confirmation must exactly match tenant_id")
    if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
        raise TenantLifecycleError("tenant not found")
    plan, order = _delete_plan(conn)
    counts = {}
    conn.execute("BEGIN IMMEDIATE")
    try:
        for t in order:
            sql, params = plan[t]
            bound = []
            for p in params:
                bound.append(tenant_id if p != "tenants" else tenant_id)
            cur = conn.execute(sql, bound)
            if cur.rowcount:
                counts[t] = int(cur.rowcount)
        total = sum(counts.values())
        tenant_hash = "sha256:" + hashlib.sha256(tenant_id.encode()).hexdigest()
        canonical = json.dumps({"tenant_hash": tenant_hash, "counts": counts, "total": total}, sort_keys=True, separators=(",", ":"))
        receipt_id = "ter_" + secrets.token_hex(8)
        digest = "sha256:" + hashlib.sha256(canonical.encode()).hexdigest()
        conn.execute("INSERT INTO tenant_erasure_receipts (id,tenant_id_hash,tables_cleared,rows_deleted,counts_json,receipt_sha256,requested_by) VALUES (?,?,?,?,?,?,?)",
                     (receipt_id, tenant_hash, len(counts), total, json.dumps(counts, sort_keys=True), digest, str(requested_by or "")[:120]))
        conn.execute("COMMIT")
    except Exception:
        try: conn.execute("ROLLBACK")
        except Exception: pass
        raise
    return {"ok": True, "receipt_id": receipt_id, "tenant_id_hash": tenant_hash,
            "tables_cleared": len(counts), "rows_deleted": total, "counts": counts,
            "receipt_sha256": digest, "verified_absent": conn.execute("SELECT 1 FROM tenants WHERE id=?", (tenant_id,)).fetchone() is None}


def integrity_audit(conn) -> dict:
    quick = conn.execute("PRAGMA quick_check").fetchone()[0]
    fk = [list(r) for r in conn.execute("PRAGMA foreign_key_check").fetchall()[:50]]
    tenants = [r[0] for r in conn.execute("SELECT id FROM tenants ORDER BY id")]
    meta = _table_meta(conn)
    tenant_tables = [t for t, m in meta.items() if "tenant_id" in m["columns"]]
    orphans = []
    for t in tenant_tables:
        # SQLite does not guarantee FK declarations for every tenant_id; explicit orphan check.
        bad = conn.execute("SELECT COUNT(*) FROM %s x WHERE x.tenant_id IS NOT NULL AND NOT EXISTS (SELECT 1 FROM tenants t WHERE t.id=x.tenant_id)" % _q(t)).fetchone()[0]
        if bad:
            orphans.append({"table": t, "orphan_rows": bad})
    return {"ok": quick == "ok" and not fk and not orphans, "quick_check": quick,
            "foreign_key_violations": fk, "tenant_orphans": orphans,
            "tenants": len(tenants), "tenant_tables": len(tenant_tables),
            "receipts": conn.execute("SELECT COUNT(*) FROM tenant_erasure_receipts").fetchone()[0]}
