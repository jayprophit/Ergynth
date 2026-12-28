"""Stage 108: evidence-aware requirements completion scheduler with dependency eligibility.

Derives eligible work strictly from requirements/registry.json and persistent
attempt/deferral/lease state. Never marks a requirement complete from scheduling
or documentation alone and preserves the 630 permanent scope.
"""
from __future__ import annotations

import json, secrets, time
from . import requirements as req_mod

COMPLETE_STATES = {"COMPLETE", "LIVE_VERIFIED", "INDEPENDENTLY_VERIFIED"}
ACTIVE_STATES = {"claimed", "in_progress"}
PRIORITY_WEIGHT = {"P0": 100.0, "P1": 60.0, "P2": 20.0}
STATUS_COVERAGE = {"PARTIAL": 50.0, "IMPLEMENTED": 75.0, "TESTED": 90.0, "INTEGRATED": 95.0,
                   "RESEARCHED": 10.0, "SPECIFIED": 20.0, "SIMULATED": 45.0, "BLOCKED": 0.0,
                   "NOT_STARTED": 0.0}


class SchedulerError(ValueError):
    pass


def _now_iso():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _list(v):
    if v is None: return []
    return list(v) if isinstance(v, (list, tuple)) else [v]


def inventory(reg: dict | None = None) -> list[dict]:
    reg = reg or req_mod.load_registry()
    weights = reg.get("status_weights", {})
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
    for r in reqs: wp_to_reqs.setdefault(r["wp_id"], []).append(r["id"])
    for r in reqs:
        if r["status"] in COMPLETE_STATES: continue
        for dep in r["depends_on"]:
            if dep in counts: counts[dep] += 1
    for wp in reg.get("work_packages", []):
        for dep_wp in _list(wp.get("depends_on")) + _list(wp.get("dependencies")):
            for rid in wp_to_reqs.get(wp["id"], []):
                if by_id[rid]["status"] in COMPLETE_STATES: continue
                for dep_rid in wp_to_reqs.get(dep_wp, []):
                    if by_id[dep_rid]["status"] not in COMPLETE_STATES:
                        counts[dep_rid] += 1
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


def _prerequisites(req: dict, by_id: dict, wp_members: dict, reg: dict) -> list[str]:
    reasons = []
    for dep in req.get("depends_on", []):
        if dep not in by_id:
            reasons.append("unresolved_prerequisite:" + dep)
        elif by_id[dep]["status"] not in COMPLETE_STATES:
            reasons.append("prerequisite_incomplete:%s:%s" % (dep, by_id[dep]["status"]))
    for wp in reg.get("work_packages", []):
        if wp["id"] != req["wp_id"]: continue
        for dep_wp in _list(wp.get("depends_on")) + _list(wp.get("dependencies")):
            if not isinstance(dep_wp, str):
                reasons.append("unresolved_work_package_prerequisite:" + str(dep_wp)); continue
            members = wp_members.get(dep_wp, [])
            if dep_wp not in wp_members:
                reasons.append("unresolved_work_package_prerequisite:" + dep_wp)
            else:
                incomplete = [rid for rid in members if by_id[rid]["status"] not in COMPLETE_STATES]
                if incomplete:
                    reasons.append("work_package_prerequisite_incomplete:%s:%d" % (dep_wp, len(incomplete)))
    return reasons


def _state_rows(conn, tenant_id: str) -> dict:
    """Read scheduler state; database errors are explicit and never reset state."""
    if conn is None:
        return {}
    try:
        rows = conn.execute("SELECT * FROM requirement_work_state WHERE tenant_id=?", (tenant_id,)).fetchall()
        return {r["requirement_id"]: dict(r) for r in rows}
    except Exception as exc:
        raise SchedulerError("scheduler state read failed: " + type(exc).__name__ + ": " + str(exc)[:160]) from exc


def _active_leases(conn, tenant_id: str, now: float | None = None) -> dict:
    if conn is None:
        return {}
    now = time.time() if now is None else float(now)
    try:
        rows = conn.execute("SELECT * FROM requirement_work_leases WHERE tenant_id=? AND status='active'", (tenant_id,)).fetchall()
        return {r["requirement_id"]: dict(r) for r in rows if float(r["expires_at"]) > now}
    except Exception as exc:
        raise SchedulerError("scheduler lease read failed: " + type(exc).__name__ + ": " + str(exc)[:160]) from exc


def select_candidates(conn, tenant_id: str, *, registry: dict | None = None, limit: int = 10,
                      persist: bool = True, now: float | None = None) -> dict:
    reg = registry or req_mod.load_registry()
    reqs = inventory(reg)
    by_id = {r["id"]: r for r in reqs}
    wp_members = {}
    for r in reqs: wp_members.setdefault(r["wp_id"], []).append(r["id"])
    graph = validate_dependency_graph(reg)
    cycle_errors = [e for e in graph["errors"] if "cycle" in e]
    if cycle_errors:
        raise SchedulerError("dependency cycle blocks scheduling: " + "; ".join(cycle_errors[:5]))
    # Unresolved references block only the affected requirements via readiness reasons.
    unlock = _unlocked_map(reqs, reg)
    state_rows = _state_rows(conn, tenant_id)
    leases = _active_leases(conn, tenant_id, now=now)
    candidates, blocked = [], []
    for r in reqs:
        if r["status"] in COMPLETE_STATES:
            continue
        reasons = _prerequisites(r, by_id, wp_members, reg)
        st = state_rows.get(r["id"], {})
        deferrals = int(st.get("deferrals") or 0); attempts = int(st.get("attempts") or 0)
        lease = leases.get(r["id"])
        if lease is not None:
            reasons.append("active_assignment:%s" % lease.get("worker_id", ""))
        elif st.get("status") in ACTIVE_STATES and not lease:
            # A claimed/in-progress state without an active lease requires recovery, not double-claim.
            reasons.append("assignment_state_requires_lease_recovery")
        if st.get("status") == "blocked":
            reasons.append("state_blocked")
        coverage = STATUS_COVERAGE.get(r["status"], 0.0)
        priority = PRIORITY_WEIGHT.get(r["priority"], 50.0)
        # Capped deferral penalty prevents starvation/permanent exclusion while still reducing score.
        penalty = min(8.0, deferrals * 2.0)
        score = round(priority + coverage * 0.35 + min(30.0, unlock.get(r["id"], 0) * 5.0) - penalty
                      + (5.0 if r["evidence"] else 0.0), 2)
        item = {**r, "score": score, "unlocked": unlock.get(r["id"], 0),
                "attempts": attempts, "deferrals": deferrals, "escalated": deferrals >= 3,
                "next_action": _next_action(r), "eligible": not reasons,
                "ready": not reasons, "readiness_reasons": reasons,
                "implementation_may_begin": not reasons,
                "final_acceptance_requires_prerequisites_complete": True}
        if reasons:
            blocked.append(item)
        else:
            candidates.append(item)
    candidates.sort(key=lambda x: (-x["score"], x["priority"], x["id"]))
    chosen = candidates[:max(1, min(int(limit), 100))]
    if persist and conn is not None:
        now_iso = _now_iso()
        try:
            for c in chosen:
                conn.execute("INSERT INTO requirement_work_state (tenant_id,requirement_id,attempts,deferrals,status,assigned_role,last_note,updated_at) VALUES (?,?,?,?,?,?,?,?) "
                             "ON CONFLICT(tenant_id,requirement_id) DO UPDATE SET updated_at=excluded.updated_at, status=CASE WHEN requirement_work_state.status='queued' THEN 'selected' ELSE requirement_work_state.status END",
                             (tenant_id, c["id"], c["attempts"], c["deferrals"], "selected", "", "", now_iso))
            conn.commit()
        except Exception as exc:
            try: conn.rollback()
            except Exception: pass
            raise SchedulerError("scheduler state write failed: " + type(exc).__name__ + ": " + str(exc)[:160]) from exc
    return {"schema": "ergynth.requirements-scheduler/v1", "scope": len(reqs),
            "complete_excluded": sum(1 for r in reqs if r["status"] in COMPLETE_STATES),
            "eligible": len(candidates), "blocked_count": len(blocked), "selected": chosen,
            "blocked_sample": blocked[:20], "graph_validation": graph, "no_false_completion": True,
            "note": "Only dependency-ready requirements are selected; scheduling never marks requirements complete."}


def record_attempt(conn, tenant_id: str, requirement_id: str, *, status: str = "in_progress",
                   assigned_role: str = "", note: str = "", defer: bool = False) -> dict:
    ids = {r["id"] for r in inventory()}
    if requirement_id not in ids:
        raise SchedulerError("unknown requirement id: " + str(requirement_id))
    if status not in ("queued", "selected", "in_progress", "deferred", "escalated", "blocked", "claimed"):
        raise SchedulerError("invalid scheduler status")
    now = _now_iso()
    try:
        conn.execute("INSERT INTO requirement_work_state (tenant_id,requirement_id,attempts,deferrals,status,assigned_role,last_note,updated_at) VALUES (?,?,1,?,?,?,?,?) "
                     "ON CONFLICT(tenant_id,requirement_id) DO UPDATE SET attempts=requirement_work_state.attempts+1, deferrals=requirement_work_state.deferrals+?, status=?, assigned_role=?, last_note=?, updated_at=?",
                     (tenant_id, requirement_id, int(defer), "deferred" if defer else status, assigned_role, str(note)[:500], now,
                      int(defer), "deferred" if defer else status, assigned_role, str(note)[:500], now))
        conn.commit()
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise SchedulerError("scheduler attempt write failed: " + type(exc).__name__) from exc
    row = conn.execute("SELECT * FROM requirement_work_state WHERE tenant_id=? AND requirement_id=?", (tenant_id, requirement_id)).fetchone()
    return dict(row)


def claim_requirement(conn, tenant_id: str, requirement_id: str, worker_id: str, *,
                      lease_seconds: float = 60.0, registry: dict | None = None,
                      note: str = "") -> dict:
    """Atomically claim one eligible requirement with a renewable lease."""
    if not isinstance(worker_id, str) or not worker_id.strip() or len(worker_id) > 120:
        raise SchedulerError("worker_id required")
    reg = registry or req_mod.load_registry()
    reqs = inventory(reg); by_id = {r["id"]: r for r in reqs}
    wp_members = {}
    for r in reqs: wp_members.setdefault(r["wp_id"], []).append(r["id"])
    if requirement_id not in by_id:
        raise SchedulerError("unknown requirement id: " + str(requirement_id))
    r = by_id[requirement_id]
    if r["status"] in COMPLETE_STATES:
        return {"claimed": False, "reason": "already_complete"}
    now = time.time(); iso = _now_iso()
    reason = None
    lease_id = "rql_" + secrets.token_hex(8)
    try:
        conn.execute("BEGIN IMMEDIATE")
        # Re-check state inside transaction.
        row = conn.execute("SELECT * FROM requirement_work_state WHERE tenant_id=? AND requirement_id=?", (tenant_id, requirement_id)).fetchone()
        existing_lease = conn.execute("SELECT * FROM requirement_work_leases WHERE tenant_id=? AND requirement_id=?", (tenant_id, requirement_id)).fetchone()
        if existing_lease and existing_lease["status"] == "active" and float(existing_lease["expires_at"]) > now:
            reason = "already_claimed"
        if reason is None and row and row["status"] in ACTIVE_STATES and not (existing_lease and float(existing_lease["expires_at"]) <= now):
            reason = "assignment_state_requires_lease_recovery"
        if reason is None:
            prereq = _prerequisites(r, by_id, wp_members, reg)
            if prereq:
                reason = prereq[0]
        if reason is not None:
            conn.rollback()
            return {"claimed": False, "reason": reason, "requirement_id": requirement_id}
        if existing_lease:
            conn.execute("UPDATE requirement_work_leases SET lease_id=?,worker_id=?,status='active',acquired_at=?,heartbeat_at=?,expires_at=? WHERE tenant_id=? AND requirement_id=?",
                         (lease_id, worker_id, iso, iso, now + float(lease_seconds), tenant_id, requirement_id))
        else:
            conn.execute("INSERT INTO requirement_work_leases (tenant_id,requirement_id,lease_id,worker_id,status,acquired_at,heartbeat_at,expires_at) VALUES (?,?,?,?,?,?,?,?)",
                         (tenant_id, requirement_id, lease_id, worker_id, "active", iso, iso, now + float(lease_seconds)))
        conn.execute("INSERT INTO requirement_work_state (tenant_id,requirement_id,attempts,deferrals,status,assigned_role,last_note,updated_at) VALUES (?,?,1,0,'in_progress',?,?,?) "
                     "ON CONFLICT(tenant_id,requirement_id) DO UPDATE SET attempts=requirement_work_state.attempts+1,status='in_progress',assigned_role=?,last_note=?,updated_at=?",
                     (tenant_id, requirement_id, worker_id, str(note)[:500], iso, worker_id, str(note)[:500], iso))
        conn.commit()
    except SchedulerError:
        try: conn.rollback()
        except Exception: pass
        raise
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise SchedulerError("atomic claim failed: " + type(exc).__name__ + ": " + str(exc)[:160]) from exc
    return {"claimed": True, "lease_id": lease_id, "worker_id": worker_id, "requirement_id": requirement_id,
            "acquired_at": iso, "expires_at": now + float(lease_seconds), "lease_seconds": float(lease_seconds)}


def heartbeat_requirement_lease(conn, tenant_id: str, requirement_id: str, lease_id: str,
                                lease_seconds: float = 60.0) -> dict:
    now = time.time(); iso = _now_iso()
    cur = conn.execute("UPDATE requirement_work_leases SET heartbeat_at=?, expires_at=? WHERE tenant_id=? AND requirement_id=? AND lease_id=? AND status='active'",
                       (iso, now + float(lease_seconds), tenant_id, requirement_id, lease_id))
    conn.commit()
    return {"ok": cur.rowcount == 1, "expires_at": now + float(lease_seconds), "updated": cur.rowcount}


def release_requirement(conn, tenant_id: str, requirement_id: str, lease_id: str, *,
                        status: str = "queued", note: str = "") -> dict:
    if status not in ("queued", "deferred", "blocked"):
        raise SchedulerError("invalid release status")
    iso = _now_iso()
    cur = conn.execute("UPDATE requirement_work_leases SET status='released' WHERE tenant_id=? AND requirement_id=? AND lease_id=? AND status='active'",
                       (tenant_id, requirement_id, lease_id))
    if cur.rowcount:
        conn.execute("UPDATE requirement_work_state SET status=?, last_note=?, updated_at=? WHERE tenant_id=? AND requirement_id=?",
                     (status, str(note)[:500], iso, tenant_id, requirement_id))
    conn.commit()
    return {"released": cur.rowcount == 1}


def recover_requirement_leases(conn, tenant_id: str, *, now: float | None = None) -> dict:
    now = time.time() if now is None else float(now); iso = _now_iso()
    rows = conn.execute("SELECT requirement_id,lease_id,worker_id FROM requirement_work_leases WHERE tenant_id=? AND status='active' AND expires_at <= ?",
                        (tenant_id, now)).fetchall()
    recovered = []
    for r in rows:
        conn.execute("UPDATE requirement_work_leases SET status='expired' WHERE tenant_id=? AND requirement_id=? AND lease_id=?",
                     (tenant_id, r["requirement_id"], r["lease_id"]))
        conn.execute("UPDATE requirement_work_state SET status='queued', last_note=?, updated_at=? WHERE tenant_id=? AND requirement_id=? AND status IN ('claimed','in_progress')",
                     ("lease expired recovery", iso, tenant_id, r["requirement_id"]))
        recovered.append(r["requirement_id"])
    conn.commit()
    return {"recovered": recovered, "count": len(recovered)}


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
