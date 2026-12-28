"""Tenant-scoped equipment reservations and allocation history."""
import datetime as _datetime
import json
import sqlite3
import uuid

_STATUSES = {"available", "maintenance", "unavailable", "damaged"}


def _now():
    return _datetime.datetime.now(_datetime.timezone.utc).isoformat()


def _dict(row):
    return dict(row) if row is not None else None


def _busy(conn):
    # This is harmless for connections which already have a larger timeout and
    # is important for connections created without one by application callers.
    conn.execute("PRAGMA busy_timeout = 15000")


def _begin(conn):
    _busy(conn)
    conn.execute("BEGIN IMMEDIATE")


def _equipment(conn, tenant_id, equipment_id):
    row = conn.execute(
        "SELECT equipment_id FROM equipment_locations "
        "WHERE tenant_id=? AND equipment_id=?", (tenant_id, equipment_id)
    ).fetchone()
    if row is None:
        raise LookupError("equipment not found")


def _project(conn, tenant_id, project_id):
    row = conn.execute(
        "SELECT id FROM business_projects WHERE tenant_id=? AND id=?",
        (tenant_id, project_id),
    ).fetchone()
    if row is None:
        raise LookupError("project not found")


def _event(conn, tenant_id, equipment_id, event, reservation_id="", actor="", detail=None):
    conn.execute(
        "INSERT INTO equipment_allocation_events "
        "(tenant_id,equipment_id,reservation_id,event,detail_json,actor,created_at) "
        "VALUES (?,?,?,?,?,?,?)",
        (tenant_id, equipment_id, reservation_id, event,
         json.dumps(detail or {}, sort_keys=True), actor, _now()),
    )


def set_equipment_status(conn, tenant_id, equipment_id, status, actor=""):
    if status not in _STATUSES:
        raise ValueError("invalid equipment status")
    _begin(conn)
    try:
        _equipment(conn, tenant_id, equipment_id)
        now = _now()
        conn.execute(
            "INSERT INTO equipment_states(tenant_id,equipment_id,status,updated_at) "
            "VALUES (?,?,?,?) ON CONFLICT(tenant_id,equipment_id) DO UPDATE SET "
            "status=excluded.status,updated_at=excluded.updated_at",
            (tenant_id, equipment_id, status, now),
        )
        _event(conn, tenant_id, equipment_id, "status_changed", actor=actor,
               detail={"status": status})
        conn.commit()
        return {"equipment_id": equipment_id, "status": status}
    except Exception:
        conn.rollback()
        raise


def _reservation_result(row, duplicate=False):
    result = _dict(row)
    result["reserved"] = True
    result["duplicate"] = duplicate
    return result


def _overlaps(conn, tenant_id, equipment_id, starts_at, ends_at):
    return conn.execute(
        "SELECT id FROM equipment_reservations WHERE tenant_id=? AND equipment_id=? "
        "AND status='active' AND starts_at < ? AND ends_at > ? ORDER BY starts_at,id",
        (tenant_id, equipment_id, ends_at, starts_at),
    ).fetchall()


def reserve_equipment(conn, tenant_id, equipment_id, project_id, starts_at, ends_at,
                      idempotency_key):
    if isinstance(starts_at, bool) or isinstance(ends_at, bool) or not isinstance(starts_at, int) or not isinstance(ends_at, int) or ends_at <= starts_at:
        raise ValueError("invalid reservation window")
    if not idempotency_key:
        raise ValueError("idempotency_key is required")
    _begin(conn)
    try:
        _equipment(conn, tenant_id, equipment_id)
        _project(conn, tenant_id, project_id)
        old = conn.execute(
            "SELECT * FROM equipment_reservations WHERE tenant_id=? AND idempotency_key=?",
            (tenant_id, idempotency_key),
        ).fetchone()
        if old is not None:
            conn.commit()
            return _reservation_result(old, True)
        state = conn.execute(
            "SELECT status FROM equipment_states WHERE tenant_id=? AND equipment_id=?",
            (tenant_id, equipment_id),
        ).fetchone()
        if state is not None and state["status"] != "available":
            conn.commit()
            return {"reserved": False, "duplicate": False,
                    "reason": "equipment_not_available", "conflicts": []}
        conflicts = _overlaps(conn, tenant_id, equipment_id, starts_at, ends_at)
        if conflicts:
            conn.commit()
            return {"reserved": False, "duplicate": False, "reason": "conflict",
                    "conflicts": [r["id"] for r in conflicts]}
        rid, now = str(uuid.uuid4()), _now()
        conn.execute(
            "INSERT INTO equipment_reservations "
            "(id,tenant_id,equipment_id,project_id,starts_at,ends_at,status,idempotency_key,created_by,created_at,updated_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (rid, tenant_id, equipment_id, project_id, starts_at, ends_at,
             "active", idempotency_key, "", now, now),
        )
        _event(conn, tenant_id, equipment_id, "reserved", rid,
               detail={"starts_at": starts_at, "ends_at": ends_at})
        row = conn.execute("SELECT * FROM equipment_reservations WHERE id=?", (rid,)).fetchone()
        conn.commit()
        return _reservation_result(row, False)
    except Exception:
        conn.rollback()
        raise


def _change(conn, tenant_id, reservation_id, new_status, actor, verb):
    _begin(conn)
    try:
        row = conn.execute(
            "SELECT * FROM equipment_reservations WHERE tenant_id=? AND id=?",
            (tenant_id, reservation_id),
        ).fetchone()
        if row is None or row["status"] != "active":
            conn.commit()
            return {verb: False, "status": row["status"] if row else None,
                    "id": reservation_id}
        now = _now()
        conn.execute("UPDATE equipment_reservations SET status=?,updated_at=? "
                     "WHERE tenant_id=? AND id=? AND status='active'",
                     (new_status, now, tenant_id, reservation_id))
        _event(conn, tenant_id, row["equipment_id"], new_status, reservation_id, actor)
        conn.commit()
        return {verb: True, "status": new_status, "id": reservation_id}
    except Exception:
        conn.rollback()
        raise


def cancel_reservation(conn, tenant_id, reservation_id, actor=""):
    return _change(conn, tenant_id, reservation_id, "cancelled", actor, "cancelled")


def release_reservation(conn, tenant_id, reservation_id, actor=""):
    return _change(conn, tenant_id, reservation_id, "released", actor, "released")


def availability(conn, tenant_id, equipment_id, starts_at, ends_at):
    if isinstance(starts_at, bool) or isinstance(ends_at, bool) or not isinstance(starts_at, int) or not isinstance(ends_at, int) or ends_at <= starts_at:
        raise ValueError("invalid reservation window")
    _equipment(conn, tenant_id, equipment_id)
    state = conn.execute("SELECT status FROM equipment_states WHERE tenant_id=? AND equipment_id=?",
                         (tenant_id, equipment_id)).fetchone()
    conflicts = _overlaps(conn, tenant_id, equipment_id, starts_at, ends_at)
    if state is not None and state["status"] != "available":
        return {"available": False, "conflicts": [r["id"] for r in conflicts], "reason": "equipment_not_available"}
    return {"available": not conflicts, "conflicts": [r["id"] for r in conflicts]}


def list_reservations(conn, tenant_id, equipment_id):
    _equipment(conn, tenant_id, equipment_id)
    rows = conn.execute("SELECT * FROM equipment_reservations WHERE tenant_id=? AND equipment_id=? "
                        "ORDER BY starts_at,id", (tenant_id, equipment_id)).fetchall()
    return [_dict(r) for r in rows]


def expire_reservations(conn, tenant_id, now):
    _begin(conn)
    try:
        rows = conn.execute("SELECT * FROM equipment_reservations WHERE tenant_id=? AND status='active' AND ends_at<=? ORDER BY ends_at,id",
                            (tenant_id, now)).fetchall()
        for row in rows:
            conn.execute("UPDATE equipment_reservations SET status='expired',updated_at=? WHERE tenant_id=? AND id=? AND status='active'",
                         (_now(), tenant_id, row["id"]))
            _event(conn, tenant_id, row["equipment_id"], "expired", row["id"])
        conn.commit()
        return {"expired": len(rows), "ids": [r["id"] for r in rows]}
    except Exception:
        conn.rollback()
        raise


def history(conn, tenant_id, equipment_id):
    _equipment(conn, tenant_id, equipment_id)
    rows = conn.execute("SELECT * FROM equipment_allocation_events WHERE tenant_id=? AND equipment_id=? ORDER BY id",
                        (tenant_id, equipment_id)).fetchall()
    return [_dict(r) for r in rows]
