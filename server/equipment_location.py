import sqlite3
from datetime import datetime, timezone


def _utcnow():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _validate_coords(latitude, longitude):
    if (latitude is None) != (longitude is None):
        raise ValueError("latitude and longitude must both be provided or both omitted")
    if latitude is not None:
        if not (-90 <= latitude <= 90):
            raise ValueError("latitude out of range")
        if not (-180 <= longitude <= 180):
            raise ValueError("longitude out of range")


def register_equipment(conn, tenant_id, equipment_id, name, location, latitude=None, longitude=None, actor=""):
    if not tenant_id or not equipment_id or not name or not location:
        raise ValueError("tenant_id, equipment_id, name and location are required")
    _validate_coords(latitude, longitude)
    now = _utcnow()
    try:
        conn.execute(
            "INSERT INTO equipment_locations (tenant_id, equipment_id, name, location, latitude, longitude, updated_by, updated_at) VALUES (?,?,?,?,?,?,?,?)",
            (tenant_id, equipment_id, name, location, latitude, longitude, actor, now),
        )
    except sqlite3.IntegrityError:
        raise LookupError("equipment already registered")
    conn.execute(
        "INSERT INTO equipment_location_history (tenant_id, equipment_id, location, latitude, longitude, changed_by, changed_at) VALUES (?,?,?,?,?,?,?)",
        (tenant_id, equipment_id, location, latitude, longitude, actor, now),
    )
    return get_equipment(conn, tenant_id, equipment_id)


def update_location(conn, tenant_id, equipment_id, location, latitude=None, longitude=None, actor=""):
    if not location:
        raise ValueError("location is required")
    _validate_coords(latitude, longitude)
    cur = conn.execute(
        "SELECT equipment_id FROM equipment_locations WHERE tenant_id=? AND equipment_id=?",
        (tenant_id, equipment_id),
    )
    if cur.fetchone() is None:
        raise LookupError("equipment not found")
    now = _utcnow()
    conn.execute(
        "UPDATE equipment_locations SET location=?, latitude=?, longitude=?, updated_by=?, updated_at=? WHERE tenant_id=? AND equipment_id=?",
        (location, latitude, longitude, actor, now, tenant_id, equipment_id),
    )
    conn.execute(
        "INSERT INTO equipment_location_history (tenant_id, equipment_id, location, latitude, longitude, changed_by, changed_at) VALUES (?,?,?,?,?,?,?)",
        (tenant_id, equipment_id, location, latitude, longitude, actor, now),
    )
    return get_equipment(conn, tenant_id, equipment_id)


def get_equipment(conn, tenant_id, equipment_id):
    cur = conn.execute(
        "SELECT tenant_id, equipment_id, name, location, latitude, longitude, updated_by, updated_at FROM equipment_locations WHERE tenant_id=? AND equipment_id=?",
        (tenant_id, equipment_id),
    )
    row = cur.fetchone()
    if row is None:
        raise LookupError("equipment not found")
    return dict(zip([c[0] for c in cur.description], row))


def list_equipment(conn, tenant_id, location_query=None):
    sql = "SELECT tenant_id, equipment_id, name, location, latitude, longitude, updated_by, updated_at FROM equipment_locations WHERE tenant_id=?"
    params = [tenant_id]
    if location_query:
        sql += " AND location LIKE ?"
        params.append("%" + location_query + "%")
    cur = conn.execute(sql + " ORDER BY name", params)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def get_history(conn, tenant_id, equipment_id):
    cur = conn.execute(
        "SELECT id, tenant_id, equipment_id, location, latitude, longitude, changed_by, changed_at FROM equipment_location_history WHERE tenant_id=? AND equipment_id=? ORDER BY changed_at, id",
        (tenant_id, equipment_id),
    )
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


def delete_equipment(conn, tenant_id, equipment_id, actor=""):
    cur = conn.execute(
        "DELETE FROM equipment_locations WHERE tenant_id=? AND equipment_id=?",
        (tenant_id, equipment_id),
    )
    if cur.rowcount == 0:
        raise LookupError("equipment not found")
    return True
