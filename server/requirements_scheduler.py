"""Stage 108: evidence-aware autonomous requirements completion scheduler.

Derives eligible work strictly from requirements/registry.json and persistent
attempt/deferral state. Never marks a requirement complete from scheduling or
documentation alone and preserves the 630 permanent scope.
"""
from __future__ import annotations

import json
from . import requirements as req_mod

COMPLETE_STATES = {"COMPLETE", "LIVE_VERIFIED", "INDEPENDENTLY_VERIFIED"}
PRIORITY_WEIGHT = {"P0": 100.0, "P1": 60.0, "P2": 20.0}
STATUS_COVERAGE = {"PARTIAL": 50.0, "IMPLEMENTED": 75.0, "TESTED": 90.0, "INTEGRATED": 95.0,
                   "RESEARCHED": 10.0, "SPECIFIED": 20.0, "SIMULATED": 45.0, "BLOCKED": 0.0,
                   "NOT_STARTED": 0.0}


class SchedulerError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _list(v):
    if v is None: return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def inventory(reg: dict | None = None) -> list[dict]:
    reg = reg or req_mod.load_registry()
    weights = reg.get("status_weights", {})
    wp_by_id = {wp["id"]: wp for wp in reg.get("work_packages", [])}
    wp_deps = {}
    for wp in reg.get("work_packages", []):
        wp_deps[wp["id"]] = [d for d in _list(wp.get("depends_on")) + _list(wp.get("dependencies")) if isinstance(d, str)]
    reqs = []
    for wp in reg.get("work_packages", []):
        for r in wp.get("requirements", []):
            reqs.append({"id": r["id"], "title": r.get("title", ""), "status": r.get("status", "NOT_STARTED"),
                         "evidence": r.get("evidence", ""), "wp_id": wp["id"], "wp_title": wp.get("title", ""),
                         "priority": wp.get("priority", "P1"), "weight": float(weights.get(r.get("status"), 0.0)),
                         "depends_on": [x for x in _list(r.get("depends_on")) + _list(r.get("dependencies")) + _list(r.get("parent")) if isinstance(x, str)],
                         "children": [x for x in _list(r.get("children")) if isinstance(x, str)]})
    return reqs


def validate_dependency_graph(reg: dict | None = None) -> dict:
    reg = reg or req_mod.load_registry()
    reqs = inventory(reg)
    req_ids = {r["id"] for r in reqs}
    wp_ids = {wp["id"] for wp in reg.get("work_packages", [])}
    errors = []
    graph = {}
    for wp in reg.get("work_packages", []):
        deps = [d for d in _list(wp.get("depends_on")) + _list(wp.get("dependencies")) if isinstance(d, str)]
        graph["WP:" + wp["id"]] = ["WP:" + d for d in deps if d in wp_ids]
        for d in deps:
            if d not in wp_ids:
                errors.append("unresolved work package dependency %s -> %s" % (wp["id"], d))
    for r in reqs:
        graph[r["id"]] = [d for d in r["depends_on"] if d in req_ids]
        for d in r["depends_on"]:
            if d not in req_ids:
                errors.append("unresolved requirement dependency %s -> %s" % (r["id"], d))
    visiting, done = set(), set()
    def cycle(node, stack):
        if node in done: return False
        if node in stack: return True
        stack.add(node)
        for dep in graph.get(node, []):
            if cycle(dep, stack): return True
        stack.remove(node); done.add(node); return False
    cycles = [n for n in graph if cycle(n, set())]
    if cycles: errors.append("dependency cycle detected involving " + cycles[0])
    return {"ok": not errors, "errors": errors, "requirements": len(reqs), "work_packages": len(wp_ids)}


def _unlocked_map(reqs: list[dict], reg: dict) -> dict[str, int]:
    counts = {r["id"]: 0 for r in reqs}
    by_id = {r["id"]: r for r in reqs}
    wp_to_reqs = {}
    for r in reqs:
        wp_to_reqs.setdefault(r["wp_id"], []).append(r["id"])
    for r in reqs:
        if r["status"] in COMPLETE_STATES:
            continue
        for dep in r["depends_on"]:
            if dep in counts: counts[dep] += 1
    for wp in reg.get("work_packages", []):
        for dep_wp in _list(wp.get("depends_on")) + _list(wp.get("dependencies")):
            for rid in wp_to_reqs.get(wp["id"], []):
                if by_id[rid]["status"] in COMPLETE_STATES: continue
                if dep_wp in wp_to_reqs:
                    counts[dep_wp] += 1
    return counts


def _next_action(req: dict) -> str:
    st = req["status"]
    if st == "NOT_STARTED":
        return "Specify acceptance criteria from authoritative requirement, then implement and test evidence-backed change."
    if st == "PARTIAL":
        return "Identify missing criteria from requirement evidence and complete implementation/tests before any acceptance claim."
    if st == "IMPLEMENTED":
        return "Add or execute qualifying tests and live/independent verification evidence; update registry only on actual evidence."
    if st == "TESTED":
        return "Connect to runtime/integration, qualify operational use and obtain independent verification where required."
    if st == "SIMULATED":
        return "Replace simulation/fixture with genuine implementation and live qualification; do not count as operational completion."
    return "Review evidence and advance only with corresponding implementation, tests and qualification."


def select_candidates(conn, tenant_id: str, *, registry: dict | None = None, limit: int = 10,
                      persist: bool = True) -> dict:
    reg = registry or req_mod.load_registry()
    reqs = inventory(reg)
    unlock = _unlocked_map(reqs, reg)
    state_rows = {}
    if conn is not None:
        try:
            state_rows = {r["requirement_id"]: dict(r) for r in conn.execute(
                "SELECT * FROM requirement_work_state WHERE tenant_id=?", (tenant_id,)).fetchall()}
        except Exception:
            state_rows = {}
    candidates = []
    for r in reqs:
        if r["status"] in COMPLETE_STATES:
            continue
        st = state_rows.get(r["id"], {})
        deferrals = int(st.get("deferrals") or 0); attempts = int(st.get("attempts") or 0)
        coverage = STATUS_COVERAGE.get(r["status"], 0.0)
        # Prioritise critical path, high readiness, downstream unlocked work, penalise deferral loops.
        score = (PRIORITY_WEIGHT.get(r["priority"], 50.0) + coverage * 0.35
                 + min(30.0, unlock.get(r["id"], 0) * 5.0) - min(20.0, deferrals * 4.0)
                 + (5.0 if r["evidence"] else 0.0))
        candidates.append({**r, "score": round(score, 2), "unlocked": unlock.get(r["id"], 0),
                           "attempts": attempts, "deferrals": deferrals,
                           "escalated": deferrals >= 3, "next_action": _next_action(r),
                           "eligible": True})
    candidates.sort(key=lambda x: (-x["score"], x["priority"], x["id"]))
    chosen = candidates[:max(1, min(int(limit), 100))]
    if persist and conn is not None:
        now = _now()
        for c in chosen:
            conn.execute("INSERT INTO requirement_work_state (tenant_id,requirement_id,attempts,deferrals,status,assigned_role,last_note,updated_at) VALUES (?,?,?,?,?,?,?,?) "
                         "ON CONFLICT(tenant_id,requirement_id) DO UPDATE SET updated_at=excluded.updated_at, status=CASE WHEN requirement_work_state.status='queued' THEN 'selected' ELSE requirement_work_state.status END",
                         (tenant_id, c["id"], c["attempts"], c["deferrals"], "selected", "", "", now))
        conn.commit()
    return {"schema": "ergynth.requirements-scheduler/v1", "scope": len(reqs),
            "complete_excluded": sum(1 for r in reqs if r["status"] in COMPLETE_STATES),
            "eligible": len(candidates), "selected": chosen,
            "graph_validation": validate_dependency_graph(reg),
            "no_false_completion": True,
            "note": "Scheduling never marks requirements complete; completion requires evidence-backed registry reconciliation."}


def record_attempt(conn, tenant_id: str, requirement_id: str, *, status: str = "in_progress",
                   assigned_role: str = "", note: str = "", defer: bool = False) -> dict:
    reg = req_mod.load_registry()
    ids = {r["id"] for r in inventory(reg)}
    if requirement_id not in ids:
        raise SchedulerError("unknown requirement id: " + str(requirement_id))
    if status not in ("queued", "selected", "in_progress", "deferred", "escalated", "blocked"):
        raise SchedulerError("invalid scheduler status")
    now = _now()
    conn.execute("INSERT INTO requirement_work_state (tenant_id,requirement_id,attempts,deferrals,status,assigned_role,last_note,updated_at) VALUES (?,?,1,?,?,?,?,?) "
                 "ON CONFLICT(tenant_id,requirement_id) DO UPDATE SET attempts=requirement_work_state.attempts+1, deferrals=requirement_work_state.deferrals+?, status=?, assigned_role=?, last_note=?, updated_at=?",
                 (tenant_id, requirement_id, int(defer), "deferred" if defer else status, assigned_role, str(note)[:500], now,
                  int(defer), "deferred" if defer else status, assigned_role, str(note)[:500], now))
    conn.commit()
    row = conn.execute("SELECT * FROM requirement_work_state WHERE tenant_id=? AND requirement_id=?", (tenant_id, requirement_id)).fetchone()
    return dict(row)


def completion_report(reg: dict | None = None) -> dict:
    reg = reg or req_mod.load_registry()
    reqs = inventory(reg)
    weights = reg.get("status_weights", {})
    total = len(reqs)
    weighted = sum(float(weights.get(r["status"], 0.0)) for r in reqs)
    by_priority = {}
    for r in reqs:
        p = by_priority.setdefault(r["priority"], {"requirements": 0, "weighted": 0.0, "complete": 0})
        p["requirements"] += 1; p["weighted"] += float(weights.get(r["status"], 0.0))
        if r["status"] in COMPLETE_STATES: p["complete"] += 1
    for p in by_priority.values():
        p["weighted_pct"] = round(100.0 * p["weighted"] / p["requirements"], 2) if p["requirements"] else 0.0
    status_counts = {}
    for r in reqs: status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    return {"scope": total, "weighted_completion_pct": round(100.0 * weighted / total, 2) if total else 0.0,
            "remaining_pct": round(100.0 - (100.0 * weighted / total), 2) if total else 0.0,
            "fully_completed_pct": round(100.0 * sum(1 for r in reqs if r["status"] in COMPLETE_STATES) / total, 2),
            "by_priority": by_priority, "by_status": status_counts,
            "operational_complete_states": sorted(COMPLETE_STATES)}
