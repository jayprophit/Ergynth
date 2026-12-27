"""Agent manager + coordinator (POL-WP-052c / WP-052d).

Agents are persistent tenant-scoped identities with a role, model label and
capability set. The coordinator assigns dependency-ready plan steps to the
least-loaded capable agent and records assignment history (migration 008).
Assignment never grants capabilities: execution re-checks them in tools.py.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone


class AgentError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def register_agent(conn, tenant_id: str, name: str, role: str, capabilities, model: str = "",
                   agent_id: str | None = None) -> dict:
    name = (name or "").strip(); role = (role or "").strip()
    if not name or len(name) > 64:
        raise AgentError("agent name required (max 64 chars)")
    if not role or len(role) > 64:
        raise AgentError("agent role required (max 64 chars)")
    caps = sorted({str(c) for c in capabilities or []})
    aid = agent_id or "ag_" + secrets.token_hex(8)
    try:
        conn.execute("INSERT INTO agents (id, tenant_id, name, role, model, status, capabilities, created_at) VALUES (?, ?, ?, ?, ?, 'idle', ?, ?)",
                     (aid, tenant_id, name, role, model[:100], json.dumps(caps), _now()))
        conn.commit()
    except Exception as exc:
        raise AgentError("agent name already exists for tenant: %s" % type(exc).__name__)
    return {"agent_id": aid, "name": name, "role": role, "capabilities": caps}


def list_agents(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, name, role, model, status, capabilities FROM agents WHERE tenant_id = ? ORDER BY name", (tenant_id,)).fetchall()
    return [{"agent_id": r["id"], "name": r["name"], "role": r["role"], "model": r["model"],
             "status": r["status"], "capabilities": json.loads(r["capabilities"])} for r in rows]


def assign(conn, tenant_id: str, plan_id: str, revision: int, agent_id: str, step_key: str, capability: str) -> dict:
    agent = conn.execute("SELECT id, capabilities FROM agents WHERE id = ? AND tenant_id = ?", (agent_id, tenant_id)).fetchone()
    if agent is None:
        raise AgentError("unknown agent for tenant")
    if capability not in json.loads(agent["capabilities"]):
        raise AgentError("agent %s lacks capability %s" % (agent_id, capability))
    now = _now()
    cur = conn.execute("INSERT INTO agent_assignments (tenant_id, plan_id, revision, step_key, capability, agent_id, status, created_at, updated_at) "
                       "VALUES (?, ?, ?, ?, ?, ?, 'assigned', ?, ?)",
                       (tenant_id, plan_id, int(revision), step_key, capability, agent_id, now, now))
    conn.commit()
    return {"assignment_id": cur.lastrowid, "agent_id": agent_id, "step_key": step_key, "status": "assigned"}


def coordinator_assign(conn, tenant_id: str, plan_id: str) -> dict:
    """Assign every unassigned queued/pending step in the plan's current revision
    to the least-loaded capable idle/working agent of the tenant."""
    plan = conn.execute("SELECT revision, status FROM plans WHERE id = ? AND tenant_id = ?", (plan_id, tenant_id)).fetchone()
    if plan is None:
        raise AgentError("plan not found")
    steps = conn.execute("SELECT step_key, capability, status FROM plan_steps WHERE plan_id = ? AND tenant_id = ? ORDER BY position",
                         (plan_id, tenant_id)).fetchall()
    agents = list_agents(conn, tenant_id)
    load = {}
    for a in agents:
        load[a["agent_id"]] = conn.execute("SELECT COUNT(*) FROM agent_assignments WHERE tenant_id = ? AND agent_id = ? AND status = 'assigned'",
                                           (tenant_id, a["agent_id"])).fetchone()[0]
    assigned, unassigned = [], []
    for s in steps:
        if s["status"] in ("done", "failed", "cancelled"):
            continue
        exists = conn.execute("SELECT 1 FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND step_key = ? AND status != 'cancelled'",
                              (tenant_id, plan_id, plan["revision"], s["step_key"])).fetchone()
        if exists:
            continue
        cands = [a for a in agents if s["capability"] in a["capabilities"]]
        if not cands:
            unassigned.append({"step": s["step_key"], "capability": s["capability"], "reason": "no capable agent"})
            continue
        best = sorted(cands, key=lambda a: (load[a["agent_id"]], a["agent_id"]))[0]
        assign(conn, tenant_id, plan_id, plan["revision"], best["agent_id"], s["step_key"], s["capability"])
        load[best["agent_id"]] += 1
        assigned.append({"step": s["step_key"], "agent_id": best["agent_id"]})
    return {"plan_id": plan_id, "revision": plan["revision"], "assigned": assigned, "unassigned": unassigned}


def agent_for_step(conn, tenant_id: str, plan_id: str, revision: int, step_key: str) -> str | None:
    row = conn.execute("SELECT agent_id FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND step_key = ? AND status = 'assigned' ORDER BY id DESC LIMIT 1",
                       (tenant_id, plan_id, int(revision), step_key)).fetchone()
    return row["agent_id"] if row else None


def history(conn, tenant_id: str, plan_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, revision, step_key, capability, agent_id, status, job_id, created_at, updated_at FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? ORDER BY id",
                        (tenant_id, plan_id)).fetchall()
    return [dict(r) for r in rows]
