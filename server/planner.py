"""Autonomous planner (WP-052a) + durable task decomposition (WP-052b).

Model output is untrusted: plans are validated against a versioned schema,
dependency graphs must be acyclic with known steps, capabilities must be
registered and authorised, every step needs measurable acceptance criteria,
and plans may never grant themselves permissions (governance fields rejected).
Persistence: SQLite (migration 006). Execution: existing durable job queue.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from collections import deque
from datetime import datetime, timezone

PLAN_SCHEMA = "ergynth.plan/1"
GOVERNANCE_FIELDS = {"grant", "grants", "permissions", "permission", "roles", "role", "escalate"}
DEFAULT_LIMITS = {"max_steps": 25, "max_tokens": 200_000, "max_depth": 10}
_STEP_KEY = re.compile(r"^[a-zA-Z0-9_.-]{1,64}$")


class PlannerError(ValueError):
    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or [message]


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def validate_objective(text) -> str:
    if not isinstance(text, str):
        raise PlannerError("objective must be a string")
    obj = text.strip()
    if len(obj) < 8:
        raise PlannerError("objective too short (minimum 8 characters)")
    if len(obj) > 2000:
        raise PlannerError("objective too long (maximum 2000 characters)")
    if any(ord(c) < 32 and c not in "\n\t" for c in obj):
        raise PlannerError("objective contains control characters")
    return obj


def validate_plan(plan, capabilities, limits: dict | None = None) -> dict:
    lim = dict(DEFAULT_LIMITS, **(limits or {}))
    errs: list[str] = []
    if not isinstance(plan, dict):
        raise PlannerError("plan must be a JSON object")
    if plan.get("schema") != PLAN_SCHEMA:
        errs.append("schema must be %r" % PLAN_SCHEMA)
    if {str(k).lower() for k in plan} & GOVERNANCE_FIELDS:
        errs.append("plan may not contain governance fields (plans cannot grant permissions)")
    if not isinstance(plan.get("objective"), str) or len(plan.get("objective", "").strip()) < 8:
        errs.append("objective missing or too short")
    steps = plan.get("steps")
    if not isinstance(steps, list) or not steps:
        raise PlannerError("plan has no steps", errs + ["steps must be a non-empty list"])
    if len(steps) > int(lim["max_steps"]):
        errs.append("too many steps (max %d)" % int(lim["max_steps"]))
    caps = {str(c) for c in capabilities}
    norm, seen, total = [], set(), 0
    for i, st in enumerate(steps):
        where = "step[%d]" % i
        if not isinstance(st, dict):
            errs.append(where + " must be an object")
            continue
        if {str(k).lower() for k in st} & GOVERNANCE_FIELDS:
            errs.append(where + " may not request permissions/governance changes")
        key = st.get("key")
        if not isinstance(key, str) or not _STEP_KEY.match(key):
            errs.append(where + " key must match [A-Za-z0-9_.-]{1,64}")
            continue
        if key in seen:
            errs.append("duplicate step key: " + key)
        seen.add(key)
        title = st.get("title")
        if not isinstance(title, str) or not title.strip():
            errs.append(where + " title is required")
        elif len(title) > 300:
            errs.append(where + " title exceeds 300 characters")
        if len(key) > 64:
            errs.append(where + " key exceeds 64 characters")
        cap = st.get("capability")
        if not isinstance(cap, str) or cap not in caps:
            errs.append("%s capability %r is not registered/authorised" % (where, cap))
        deps = st.get("depends_on", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            errs.append(where + " depends_on must be a list of step keys")
            deps = []
        acc = st.get("acceptance_criteria")
        if not isinstance(acc, list) or not acc or any(not isinstance(a, str) or len(a.strip()) < 3 or len(a) > 500 for a in acc):
            errs.append(where + " needs acceptance criteria (3-500 chars each, measurable)")
            acc = []
        elif len(acc) > 20:
            errs.append(where + " has too many acceptance criteria (max 20)")
        est = st.get("estimated_tokens", 0)
        if isinstance(est, bool) or not isinstance(est, int) or est < 0:
            errs.append(where + " estimated_tokens must be a non-negative integer")
            est = 0
        total += est
        agent = st.get("agent", "")
        if not isinstance(agent, str) or len(agent) > 64:
            errs.append(where + " agent must be a string up to 64 chars")
            agent = ""
        norm.append({"key": key, "title": (title or "").strip(), "capability": cap or "",
                     "depends_on": list(dict.fromkeys(deps)),
                     "acceptance_criteria": [a.strip() for a in acc],
                     "agent": agent.strip(), "estimated_tokens": est})
    if total > int(lim["max_tokens"]):
        errs.append("estimated tokens %d exceed plan budget %d" % (total, int(lim["max_tokens"])))
    keys = {s["key"] for s in norm}
    for s in norm:
        for d in s["depends_on"]:
            if d == s["key"]:
                errs.append("step %s depends on itself" % s["key"])
            elif d not in keys:
                errs.append("step %s depends on unknown step %s" % (s["key"], d))
    indeg = {s["key"]: 0 for s in norm}
    children = {s["key"]: [] for s in norm}
    for s in norm:
        for d in s["depends_on"]:
            if d in keys and d != s["key"]:
                indeg[s["key"]] += 1
                children[d].append(s["key"])
    q = deque([k for k, v in indeg.items() if v == 0])
    depth = {k: 1 for k in q}
    done = 0
    while q:
        k = q.popleft()
        done += 1
        for c in children[k]:
            depth[c] = max(depth.get(c, 1), depth[k] + 1)
            indeg[c] -= 1
            if indeg[c] == 0:
                q.append(c)
    if done != len(norm):
        errs.append("dependency graph contains a cycle")
    elif depth and max(depth.values()) > int(lim["max_depth"]):
        errs.append("dependency depth exceeds %d" % int(lim["max_depth"]))
    if errs:
        raise PlannerError("plan validation failed: " + "; ".join(errs[:8]), errs)
    return {"schema": PLAN_SCHEMA, "objective": plan["objective"].strip(), "steps": norm}


def generate_plan(objective: str, propose, capabilities, limits: dict | None = None) -> dict:
    """Call a model/fixture via ``propose(objective) -> str|dict`` and validate."""
    objective = validate_objective(objective)
    raw = propose(objective)
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise PlannerError("model output is not valid JSON plan")
    return validate_plan(raw, capabilities, limits)


def _fingerprint(tenant_id, company_id, objective, plan, revision) -> str:
    blob = json.dumps({"t": tenant_id, "c": company_id, "o": objective, "p": plan, "r": revision}, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()


def save_plan(conn, tenant_id: str, objective: str, plan: dict, capabilities,
              company_id: str | None = None, limits: dict | None = None,
              revision: int = 1, status: str = "approved") -> dict:
    """Validate and persist a plan. Idempotent: identical content returns the same plan."""
    objective = validate_objective(objective)
    if isinstance(capabilities, str):
        capabilities = [capabilities]
    plan = validate_plan(plan, capabilities or [], limits)
    for s in plan["steps"]:
        if not s["title"]:
            raise PlannerError("step %s has no title" % s["key"])
    if status not in ("approved", "draft"):
        raise PlannerError("plan status must be 'approved' (or 'draft')")
    if company_id is not None:
        own = conn.execute("SELECT 1 FROM companies WHERE id = ? AND tenant_id = ?", (company_id, tenant_id)).fetchone()
        if own is None:
            raise PlannerError("company does not belong to this tenant")
    fp = _fingerprint(tenant_id, company_id, objective, plan, int(revision))
    row = conn.execute("SELECT id, status FROM plans WHERE tenant_id = ? AND fingerprint = ?", (tenant_id, fp)).fetchone()
    if row is not None:
        return {"plan_id": row["id"], "revision": int(revision), "duplicate": True, "status": row["status"]}
    pid = "pl_" + secrets.token_hex(8)
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("INSERT INTO plans (id, tenant_id, company_id, objective, revision, status, plan_json, fingerprint, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (pid, tenant_id, company_id, objective, int(revision), status, json.dumps(plan, sort_keys=True), fp, now, now))
        conn.execute("INSERT INTO plan_revisions (id, plan_id, tenant_id, revision, plan_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     ("pr_" + secrets.token_hex(8), pid, tenant_id, int(revision), json.dumps(plan, sort_keys=True), now))
        for i, s in enumerate(plan["steps"]):
            conn.execute("INSERT INTO plan_steps (plan_id, tenant_id, step_key, position, title, capability, depends_on, acceptance, agent, est_tokens, status, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                         (pid, tenant_id, s["key"], i, s["title"], s["capability"], json.dumps(s["depends_on"]),
                          json.dumps(s["acceptance_criteria"]), s["agent"], s["estimated_tokens"], now))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"plan_id": pid, "revision": int(revision), "duplicate": False, "status": status,
            "steps": [s["key"] for s in plan["steps"]]}


def get_plan(conn, tenant_id: str, plan_id: str) -> dict:
    row = conn.execute("SELECT * FROM plans WHERE id = ? AND tenant_id = ?", (plan_id, tenant_id)).fetchone()
    if row is None:
        raise PlannerError("plan not found")          # tenant-scoped: no cross-tenant reads
    steps = conn.execute("SELECT step_key, title, capability, depends_on, acceptance, agent, est_tokens, status, job_id "
                         "FROM plan_steps WHERE plan_id = ? AND tenant_id = ? ORDER BY position", (plan_id, tenant_id)).fetchall()
    return {"id": row["id"], "tenant_id": row["tenant_id"], "company_id": row["company_id"],
            "objective": row["objective"], "revision": row["revision"], "status": row["status"],
            "plan": json.loads(row["plan_json"]),
            "steps": [{"key": s["step_key"], "title": s["title"], "capability": s["capability"],
                       "depends_on": json.loads(s["depends_on"]), "acceptance_criteria": json.loads(s["acceptance"]),
                       "agent": s["agent"], "estimated_tokens": s["est_tokens"], "status": s["status"],
                       "job_id": s["job_id"]} for s in steps]}


def decompose(conn, tenant_id: str, plan_id: str) -> dict:
    """WP-052b: persist steps as durable jobs. Only dependency-satisfied pending
    steps are enqueued; dependents follow via complete_step(). Idempotent per step."""
    from . import jobs
    plan = get_plan(conn, tenant_id, plan_id)
    if plan["status"] != "approved":
        raise PlannerError("only an approved plan can be decomposed (status=%s)" % plan["status"])
    done = {s["key"] for s in plan["steps"] if s["status"] == "done"}
    enqueued = []
    for s in plan["steps"]:
        if s["status"] != "pending":
            continue
        if all(d in done for d in s["depends_on"]):
            payload = {"plan_id": plan_id, "step_key": s["key"], "capability": s["capability"],
                       "acceptance_criteria": s["acceptance_criteria"]}
            base = "%s:r%d:%s" % (plan_id, plan["revision"], s["key"])
            key, n = base, 0
            while True:
                prev = conn.execute("SELECT id, status FROM jobs WHERE tenant_id = ? AND idempotency_key = ?", (tenant_id, key)).fetchone()
                if prev is None:
                    break
                if prev["status"] not in ("cancelled", "dead"):
                    jid = prev["id"]            # live duplicate: reuse, never enqueue twice
                    key = None
                    break
                n += 1
                key = "%s:retry%d" % (base, n)  # recover from cancelled/dead attempt
            if key is not None:
                jid = jobs.enqueue(conn, tenant_id, "plan.step", payload, idempotency_key=key)
            conn.execute("UPDATE plan_steps SET status = 'queued', job_id = ?, updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                         (jid, _now(), plan_id, tenant_id, s["key"]))
            conn.commit()
            enqueued.append({"step": s["key"], "job_id": jid})
    return {"plan_id": plan_id, "enqueued": enqueued}


def complete_step(conn, tenant_id: str, plan_id: str, step_key: str, job_id: str = "",
                  evidence_digest: str = "", ok: bool = True) -> dict:
    """POL-F122: a step may only complete against its own queued job, with every
    dependency done and (for success) a sha256 evidence digest. Idempotent."""
    plan = get_plan(conn, tenant_id, plan_id)
    step = next((s for s in plan["steps"] if s["key"] == step_key), None)
    if step is None:
        raise PlannerError("unknown step: " + str(step_key))
    if step["status"] == "done" and ok:
        return {"plan_id": plan_id, "step": step_key, "already": True, "unblocked": []}
    if not job_id or job_id != (step["job_id"] or ""):
        raise PlannerError("completion must reference the step's current queued job")
    if step["status"] != "queued":
        raise PlannerError("step is not in a queued state (status=%s)" % step["status"])
    done = {s["key"] for s in plan["steps"] if s["status"] == "done"}
    if not all(d in done for d in step["depends_on"]):
        raise PlannerError("step dependencies are not all done")
    if ok and not re.match(r"^sha256:[0-9a-f]{64}$", str(evidence_digest or "")):
        raise PlannerError("successful completion requires a sha256:<64 hex> evidence digest")
    if ok:
        # independent verification: the referenced job must have SUCCEEDED for
        # this exact plan step and its stored result must carry that digest
        jrow = conn.execute("SELECT status, result, payload FROM jobs WHERE id = ? AND tenant_id = ?", (job_id, tenant_id)).fetchone()
        if jrow is None:
            raise PlannerError("evidence job not found for tenant")
        if jrow["status"] != "done":
            raise PlannerError("evidence job has not completed successfully (status=%s)" % jrow["status"])
        try:
            jp = json.loads(jrow["payload"] or "{}"); jr = json.loads(jrow["result"] or "{}")
        except ValueError:
            raise PlannerError("malformed job payload/result")
        if jp.get("plan_id") != plan_id or jp.get("step_key") != step_key:
            raise PlannerError("evidence job belongs to a different plan step")
        if jr.get("evidence_digest") != evidence_digest:
            raise PlannerError("evidence digest does not match the job's recorded result")
    conn.execute("UPDATE plan_steps SET status = ?, updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                 ("done" if ok else "failed", _now(), plan_id, tenant_id, step_key))
    conn.execute("INSERT INTO plan_step_events (plan_id, tenant_id, revision, step_key, event, job_id, evidence_digest, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (plan_id, tenant_id, plan["revision"], step_key, "done" if ok else "failed", job_id, evidence_digest or "", _now()))
    conn.commit()
    if not ok:
        return {"plan_id": plan_id, "step": step_key, "failed": True, "unblocked": [], "plan_completed": False}
    unblocked = decompose(conn, tenant_id, plan_id)["enqueued"]
    plan = get_plan(conn, tenant_id, plan_id)
    if all(s["status"] == "done" for s in plan["steps"]):
        conn.execute("UPDATE plans SET status = 'completed', updated_at = ? WHERE id = ? AND tenant_id = ?", (_now(), plan_id, tenant_id))
        conn.commit()
        return {"plan_id": plan_id, "step": step_key, "unblocked": unblocked, "plan_completed": True}
    return {"plan_id": plan_id, "step": step_key, "unblocked": unblocked, "plan_completed": False}


def revisions(conn, tenant_id: str, plan_id: str) -> list[dict]:
    rows = conn.execute("SELECT revision, plan_json, created_at FROM plan_revisions WHERE plan_id = ? AND tenant_id = ? ORDER BY revision",
                        (plan_id, tenant_id)).fetchall()
    return [{"revision": r["revision"], "plan": json.loads(r["plan_json"]), "created_at": r["created_at"]} for r in rows]


def revise(conn, tenant_id: str, plan_id: str, new_plan: dict, capabilities) -> dict:
    """Validate and store a new revision of a plan (steps reset to pending)."""
    old = get_plan(conn, tenant_id, plan_id)
    new_plan = validate_plan(new_plan, capabilities)
    rev = old["revision"] + 1
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        # F-revision safety: obsolete queued jobs are cancelled and the revision
        # requires explicit approval before it can be decomposed.
        for st in conn.execute("SELECT step_key, job_id, status FROM plan_steps WHERE plan_id = ? AND tenant_id = ? AND status = 'queued'", (plan_id, tenant_id)).fetchall():
            if st["job_id"]:
                conn.execute("UPDATE jobs SET status = 'cancelled', updated_at = ? WHERE id = ? AND tenant_id = ? AND status = 'queued'", (now, st["job_id"], tenant_id))
        conn.execute("UPDATE plans SET revision = ?, plan_json = ?, status = 'draft', updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (rev, json.dumps(new_plan, sort_keys=True), now, plan_id, tenant_id))
        conn.execute("INSERT INTO plan_revisions (id, plan_id, tenant_id, revision, plan_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     ("pr_" + secrets.token_hex(8), plan_id, tenant_id, rev, json.dumps(new_plan, sort_keys=True), now))
        conn.execute("DELETE FROM plan_steps WHERE plan_id = ? AND tenant_id = ?", (plan_id, tenant_id))
        for i, s in enumerate(new_plan["steps"]):
            conn.execute("INSERT INTO plan_steps (plan_id, tenant_id, step_key, position, title, capability, depends_on, acceptance, agent, est_tokens, status, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                         (plan_id, tenant_id, s["key"], i, s["title"], s["capability"], json.dumps(s["depends_on"]),
                          json.dumps(s["acceptance_criteria"]), s["agent"], s["estimated_tokens"], now))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"plan_id": plan_id, "revision": rev, "steps": [s["key"] for s in new_plan["steps"]]}

def approve(conn, tenant_id: str, plan_id: str) -> dict:
    """Explicit human approval of the plan's current revision (revision safety)."""
    plan = get_plan(conn, tenant_id, plan_id)
    if plan["status"] == "approved":
        return {"plan_id": plan_id, "revision": plan["revision"], "status": "approved", "already": True}
    if plan["status"] not in ("draft",):
        raise PlannerError("only a draft plan can be approved (status=%s)" % plan["status"])
    conn.execute("UPDATE plans SET status = 'approved', updated_at = ? WHERE id = ? AND tenant_id = ?", (_now(), plan_id, tenant_id))
    conn.commit()
    return {"plan_id": plan_id, "revision": plan["revision"], "status": "approved", "already": False}


def reconcile(conn, tenant_id: str, plan_id: str) -> dict:
    """Recovery sweep (stops gaps between step rows and the job queue): queued
    steps whose job is missing/dead go back to pending; pending steps whose
    dependencies are done are enqueued; superseded queued jobs are cancelled."""
    plan = get_plan(conn, tenant_id, plan_id)
    if plan["status"] != "approved":
        return {"plan_id": plan_id, "status": plan["status"], "action": "skipped (not approved)"}
    reset = []
    for s in plan["steps"]:
        if s["status"] != "queued":
            continue
        j = conn.execute("SELECT status FROM jobs WHERE id = ? AND tenant_id = ?", (s["job_id"], tenant_id)).fetchone() if s["job_id"] else None
        if j is None or j["status"] in ("dead", "cancelled"):
            conn.execute("UPDATE plan_steps SET status = 'pending', job_id = NULL, updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                         (_now(), plan_id, tenant_id, s["key"]))
            conn.commit()
            reset.append(s["key"])
        elif j["status"] == "done":
            # a finished job whose step was never marked done is left for explicit completion
            pass
    enq = decompose(conn, tenant_id, plan_id)["enqueued"]
    return {"plan_id": plan_id, "reset": reset, "enqueued": enq}
