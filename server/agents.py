"""Agent manager and coordinator (POL-WP-052c / WP-052d).

Registration is a trusted server-side operation, not a grant issued by a plan.
Assignments are serialised with SQLite writer transactions; each assignment is
scoped to an approved plan revision and its declared capability. Execution
must obtain an authoritative grant for the exact live job lease. Preassignment
of dependent pending steps is allowed; dependencies still gate execution.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import secrets
import sqlite3
from datetime import datetime, timezone


class AgentError(ValueError):
    pass


_ACTIVE_AGENT = frozenset({"idle", "working"})
_ASSIGNABLE_STEP = frozenset({"pending", "queued"})
_TERMINAL_STEP = {"done": "completed", "failed": "failed", "cancelled": "cancelled"}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@contextmanager
def _write(conn):
    # These service functions own their transaction. Reject a caller's existing
    # transaction rather than committing its unrelated writes or nesting BEGIN.
    if conn.in_transaction:
        raise AgentError("agent operation requires its own transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _caps(value):
    if not isinstance(value, (list, tuple, set, frozenset)) or len(value) > 256:
        raise AgentError("capabilities must be a bounded collection of names")
    if any(not isinstance(c, str) or not c or len(c) > 128 or c.strip() != c
           or any(ord(ch) < 32 for ch in c) for c in value):
        raise AgentError("invalid capability name")
    return sorted(set(value))


def _stored_caps(raw):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise AgentError("invalid stored agent capabilities") from exc
    if not isinstance(value, list):
        raise AgentError("invalid stored agent capabilities")
    return _caps(value)


def register_agent(conn, tenant_id: str, name: str, role: str, capabilities, model: str = "",
                   agent_id: str | None = None) -> dict:
    """Register a server-authorised capability set; never call with plan grants."""
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 64:
        raise AgentError("agent name required (max 64 chars)")
    if not isinstance(role, str) or not role.strip() or len(role.strip()) > 64:
        raise AgentError("agent role required (max 64 chars)")
    if not isinstance(model, str) or len(model) > 100:
        raise AgentError("invalid agent model label")
    if agent_id is not None and (not isinstance(agent_id, str) or not agent_id or len(agent_id) > 128):
        raise AgentError("invalid agent id")
    name, role = name.strip(), role.strip()
    caps = _caps([] if capabilities is None else capabilities)
    aid = agent_id or "ag_" + secrets.token_hex(8)
    with _write(conn):
        if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
            raise AgentError("unknown tenant")
        try:
            conn.execute("INSERT INTO agents (id, tenant_id, name, role, model, status, capabilities, created_at) VALUES (?, ?, ?, ?, ?, 'idle', ?, ?)",
                         (aid, tenant_id, name, role, model, json.dumps(caps), _now()))
        except sqlite3.IntegrityError as exc:
            raise AgentError("agent name or id already exists") from exc
    return {"agent_id": aid, "name": name, "role": role, "capabilities": caps}


def list_agents(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, name, role, model, status, capabilities FROM agents WHERE tenant_id = ? ORDER BY name", (tenant_id,)).fetchall()
    return [{"agent_id": r["id"], "name": r["name"], "role": r["role"], "model": r["model"],
             "status": r["status"], "capabilities": _stored_caps(r["capabilities"])} for r in rows]


def _approved_plan(conn, tenant_id, plan_id, revision=None):
    plan = conn.execute("SELECT revision, status FROM plans WHERE id = ? AND tenant_id = ?", (plan_id, tenant_id)).fetchone()
    if plan is None:
        raise AgentError("plan not found for tenant")
    if plan["status"] != "approved":
        raise AgentError("plan is not approved")
    if revision is not None and (type(revision) is not int or revision != plan["revision"]):
        raise AgentError("plan revision is stale")
    return plan


def _step(conn, tenant_id, plan_id, step_key):
    step = conn.execute("SELECT step_key, capability, status, depends_on, job_id FROM plan_steps WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                        (plan_id, tenant_id, step_key)).fetchone()
    if step is None:
        raise AgentError("plan step not found for tenant")
    return step


def _active_agent(conn, tenant_id, agent_id, capability):
    a = conn.execute("SELECT id, status, capabilities FROM agents WHERE id = ? AND tenant_id = ?", (agent_id, tenant_id)).fetchone()
    if a is None or a["status"] not in _ACTIVE_AGENT:
        raise AgentError("agent is missing or inactive for tenant")
    if capability not in _stored_caps(a["capabilities"]):
        raise AgentError("agent lacks required step capability")
    return a


def _assignments(conn, tenant_id, plan_id, revision, step_key):
    rows = conn.execute("SELECT id, agent_id, capability, job_id FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND step_key = ? AND status = 'assigned' ORDER BY id",
                        (tenant_id, plan_id, revision, step_key)).fetchall()
    # Legacy DBs may contain duplicates from the old racy coordinator. Never
    # pick a winner silently if authority is ambiguous.
    if len(rows) > 1:
        raise AgentError("ambiguous active step assignment; reconciliation required")
    return rows[0] if rows else None


def _reconcile_stale(conn, tenant_id, plan_id, revision):
    """Retire stale rows without deleting audit history; caller owns the lock."""
    rows = conn.execute("SELECT a.id, a.revision, a.capability, a.job_id, s.status AS step_status, s.capability AS step_capability, s.job_id AS step_job_id, g.status AS agent_status, g.capabilities AS agent_capabilities "
                        "FROM agent_assignments a LEFT JOIN plan_steps s ON s.tenant_id=a.tenant_id AND s.plan_id=a.plan_id AND s.step_key=a.step_key "
                        "LEFT JOIN agents g ON g.tenant_id=a.tenant_id AND g.id=a.agent_id "
                        "WHERE a.tenant_id=? AND a.plan_id=? AND a.status='assigned'", (tenant_id, plan_id)).fetchall()
    for row in rows:
        status = None
        if row["revision"] != revision:
            status = "cancelled"
        elif row["step_status"] in _TERMINAL_STEP:
            status = _TERMINAL_STEP[row["step_status"]]
        elif (row["step_status"] not in _ASSIGNABLE_STEP or row["capability"] != row["step_capability"]
              or row["agent_status"] not in _ACTIVE_AGENT
              or row["capability"] not in _stored_caps(row["agent_capabilities"])
              or (row["job_id"] is not None and row["job_id"] != row["step_job_id"])):
            status = "cancelled"
        if status:
            conn.execute("UPDATE agent_assignments SET status=?, updated_at=? WHERE id=? AND tenant_id=? AND status='assigned'",
                         (status, _now(), row["id"], tenant_id))


def _assign_locked(conn, tenant_id, plan_id, revision, agent_id, step_key, capability):
    step = _step(conn, tenant_id, plan_id, step_key)
    if step["status"] not in _ASSIGNABLE_STEP or capability != step["capability"]:
        raise AgentError("step is not assignable with requested capability")
    _active_agent(conn, tenant_id, agent_id, capability)
    current = _assignments(conn, tenant_id, plan_id, revision, step_key)
    if current is not None:
        if current["agent_id"] != agent_id or current["capability"] != capability:
            raise AgentError("step is already assigned to another agent")
        return {"assignment_id": current["id"], "agent_id": agent_id, "step_key": step_key, "status": "assigned"}
    if _live_job(conn, tenant_id, step["job_id"]):
        raise AgentError("cannot reassign a step with an active job lease")
    now = _now()
    cur = conn.execute("INSERT INTO agent_assignments (tenant_id, plan_id, revision, step_key, capability, agent_id, status, job_id, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, 'assigned', ?, ?, ?)",
                       (tenant_id, plan_id, revision, step_key, capability, agent_id, step["job_id"], now, now))
    return {"assignment_id": cur.lastrowid, "agent_id": agent_id, "step_key": step_key, "status": "assigned"}


def assign(conn, tenant_id: str, plan_id: str, revision: int, agent_id: str, step_key: str, capability: str) -> dict:
    if type(revision) is not int:
        raise AgentError("plan revision required")
    with _write(conn):
        plan = _approved_plan(conn, tenant_id, plan_id, revision)
        _reconcile_stale(conn, tenant_id, plan_id, plan["revision"])
        return _assign_locked(conn, tenant_id, plan_id, plan["revision"], agent_id, step_key, capability)


def _live_job(conn, tenant_id, job_id):
    if job_id is None:
        return False
    return conn.execute("SELECT 1 FROM jobs WHERE id=? AND tenant_id=? AND status='running' AND lease_expires > ?",
                        (job_id, tenant_id, _now())).fetchone() is not None


def coordinator_assign(conn, tenant_id: str, plan_id: str) -> dict:
    """Preassign pending/queued steps to a least-loaded active capable agent.

    Candidate choice and insertion happen inside the same SQLite writer lock.
    Preassignment does not bypass job creation or dependency checks.
    """
    with _write(conn):
        plan = _approved_plan(conn, tenant_id, plan_id)
        revision = plan["revision"]
        _reconcile_stale(conn, tenant_id, plan_id, revision)
        steps = conn.execute("SELECT step_key, capability, status, job_id FROM plan_steps WHERE plan_id = ? AND tenant_id = ? ORDER BY position", (plan_id, tenant_id)).fetchall()
        agents = [a for a in list_agents(conn, tenant_id) if a["status"] in _ACTIVE_AGENT]
        load = {}
        for a in agents:
            load[a["agent_id"]] = conn.execute("SELECT COUNT(*) FROM agent_assignments a JOIN plans p ON p.id=a.plan_id AND p.tenant_id=a.tenant_id AND p.revision=a.revision AND p.status='approved' "
                                                "JOIN plan_steps s ON s.plan_id=a.plan_id AND s.tenant_id=a.tenant_id AND s.step_key=a.step_key AND s.status IN ('pending','queued') "
                                                "WHERE a.tenant_id=? AND a.agent_id=? AND a.status='assigned'", (tenant_id, a["agent_id"])).fetchone()[0]
        assigned, unassigned = [], []
        for s in steps:
            if s["status"] not in _ASSIGNABLE_STEP:
                continue
            if _assignments(conn, tenant_id, plan_id, revision, s["step_key"]) is not None:
                continue
            if _live_job(conn, tenant_id, s["job_id"]):
                unassigned.append({"step": s["step_key"], "capability": s["capability"], "reason": "active job lease"})
                continue
            cands = [a for a in agents if s["capability"] in a["capabilities"]]
            if not cands:
                unassigned.append({"step": s["step_key"], "capability": s["capability"], "reason": "no capable active agent"})
                continue
            best = min(cands, key=lambda a: (load[a["agent_id"]], a["agent_id"]))
            _assign_locked(conn, tenant_id, plan_id, revision, best["agent_id"], s["step_key"], s["capability"])
            load[best["agent_id"]] += 1
            assigned.append({"step": s["step_key"], "agent_id": best["agent_id"]})
        return {"plan_id": plan_id, "revision": revision, "assigned": assigned, "unassigned": unassigned}


def agent_for_step(conn, tenant_id: str, plan_id: str, revision: int, step_key: str) -> str | None:
    """Compatibility lookup only; use authorize_step for an execution grant."""
    try:
        _approved_plan(conn, tenant_id, plan_id, revision)
        step = _step(conn, tenant_id, plan_id, step_key)
        a = _assignments(conn, tenant_id, plan_id, revision, step_key)
        if a is None or a["capability"] != step["capability"] or step["status"] not in _ASSIGNABLE_STEP:
            return None
        _active_agent(conn, tenant_id, a["agent_id"], a["capability"])
        return a["agent_id"]
    except AgentError:
        return None


def authorize_step(conn, tenant_id: str, plan_id: str, revision: int, step_key: str,
                   capability: str, job_id: str, *, worker_id: str, fence: int,
                   expected_payload: dict | None = None) -> dict:
    """Resolve a narrow grant from stored authority for this exact live lease.

    This is a point-in-time check; callers must continue cooperative
    cancellation/lease checks and fence result writes after tool execution.
    """
    if type(revision) is not int:
        raise AgentError("plan revision required")
    if not isinstance(worker_id, str) or not worker_id or type(fence) is not int or fence < 1:
        raise AgentError("worker identity and lease fence required")
    with _write(conn):
        _approved_plan(conn, tenant_id, plan_id, revision)
        step = _step(conn, tenant_id, plan_id, step_key)
        if step["status"] != "queued" or step["job_id"] != job_id or step["capability"] != capability:
            raise AgentError("job does not belong to the current queued plan step")
        try:
            deps = json.loads(step["depends_on"])
        except (TypeError, ValueError) as exc:
            raise AgentError("invalid stored dependencies") from exc
        if not isinstance(deps, list) or any(not isinstance(dep, str) for dep in deps):
            raise AgentError("invalid stored dependencies")
        for dep in deps:
            if _step(conn, tenant_id, plan_id, dep)["status"] != "done":
                raise AgentError("plan dependencies are not completed")
        job = conn.execute("SELECT kind, payload FROM jobs WHERE id=? AND tenant_id=? AND kind='plan.step' AND status='running' "
                           "AND worker_id=? AND fence=? AND lease_expires > ?", (job_id, tenant_id, worker_id, fence, _now())).fetchone()
        if job is None:
            raise AgentError("running job lease is missing, expired or stale")
        # Use the same canonical binding as job creation/recovery. Verify the
        # complete stored payload, not only its identity fields, BEFORE a tool
        # may see its arguments. Legacy jobs with incomplete binding fail closed.
        from . import planner
        try:
            plan = planner.get_plan(conn, tenant_id, plan_id)
            current_step = next(st for st in plan["steps"] if st["key"] == step_key)
            payload = planner._require_job_binding(job, plan, current_step)
        except (planner.PlannerError, StopIteration) as exc:
            raise AgentError("stored job payload does not match the approved plan step") from exc
        if type(payload.get("revision")) is not int or payload["revision"] != revision:
            raise AgentError("stored job payload has no exact revision binding")
        if expected_payload is not None and (not isinstance(expected_payload, dict) or payload != expected_payload):
            raise AgentError("job payload changed since lease acquisition")
        a = _assignments(conn, tenant_id, plan_id, revision, step_key)
        if a is None or a["capability"] != capability or a["job_id"] not in (None, job_id):
            raise AgentError("plan step has no matching active assignment")
        _active_agent(conn, tenant_id, a["agent_id"], capability)
        if a["job_id"] is None:
            # Bind only the exact authoritative live job (for pre-existing
            # preassignments created before job linkage was implemented).
            conn.execute("UPDATE agent_assignments SET job_id=?,updated_at=? WHERE id=? AND tenant_id=? AND job_id IS NULL AND status='assigned'",
                         (job_id, _now(), a["id"], tenant_id))
        return {"agent_id": a["agent_id"], "granted": {capability}, "assignment_id": a["id"]}


def history(conn, tenant_id: str, plan_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, revision, step_key, capability, agent_id, status, job_id, created_at, updated_at FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? ORDER BY id", (tenant_id, plan_id)).fetchall()
    return [dict(r) for r in rows]
