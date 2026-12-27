"""Authenticated business planning routes. The caller checks the session and write role."""
from . import equipment_location as equipment, project_dependencies as dependencies


def _text(data, field, limit=120):
    value = data.get(field)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{field} must be 1–{limit} characters")
    return value.strip()


def handle(conn, user, path, method, data, query):
    tenant, actor = user["tenant_id"], user["user_id"]
    if method == "GET":
        if path == "equipment":
            return equipment.list_equipment(conn, tenant, query.get("q", [""])[0][:200])
        if path == "equipment/history":
            eid = query.get("id", [""])[0]
            equipment.get_equipment(conn, tenant, eid)
            return equipment.get_history(conn, tenant, eid)
        if path == "dependencies":
            rows = conn.execute(
                "SELECT p.id, p.customer_name, p.brief, p.status, b.name AS business "
                "FROM business_projects p JOIN businesses b ON b.id=p.business_id AND b.tenant_id=p.tenant_id "
                "WHERE p.tenant_id=? ORDER BY b.name,p.customer_name,p.id", (tenant,))
            projects = [dict(row) for row in rows]
            pid = query.get("id", [""])[0]
            if pid and pid not in {p["id"] for p in projects}:
                raise LookupError("project not found")
            return {"projects": projects,
                    "links": dependencies.list_dependencies(conn, tenant, pid) if pid else [],
                    "blocked_by": dependencies.blocked_status(conn, tenant).get(pid, []),
                    "prerequisites": dependencies.prerequisites(conn, tenant, pid) if pid else [],
                    "dependents": dependencies.dependents(conn, tenant, pid) if pid else []}
    if method != "POST":
        raise LookupError("unknown operation")
    if "tenant_id" in data or "actor" in data:
        raise ValueError("Identity is supplied by the session")
    with conn:
        # Serialise the check for cycles with edge insertion, and moves with history writes.
        conn.execute("BEGIN IMMEDIATE")
        if path in ("equipment", "equipment/move"):
            eid, location = _text(data, "equipment_id"), _text(data, "location", 300)
            coords = [data.get(k) for k in ("latitude", "longitude")]
            if any(v is not None and type(v) not in (float, int) for v in coords):
                raise ValueError("Coordinates must be numeric")
            if path == "equipment":
                return equipment.register_equipment(conn, tenant, eid, _text(data, "name"), location, *coords, actor=actor)
            return equipment.update_location(conn, tenant, eid, location, *coords, actor=actor)
        if path in ("dependencies", "dependencies/remove"):
            pid, target = _text(data, "project_id"), _text(data, "depends_on_project_id")
            if path == "dependencies/remove":
                return dependencies.remove_dependency(conn, tenant, pid, target)
            return dependencies.add_dependency(conn, tenant, pid, target, _text(data, "relation_type"), actor)
        raise LookupError("unknown operation")
