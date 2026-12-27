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
MAX_STEP_JOB_GENERATIONS = 3  # each durable job has a bounded attempt budget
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
    fp = _fingerprint(tenant_id, company_id, objective, plan, int(revision))
    pid = "pl_" + secrets.token_hex(8)
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        if company_id is not None:
            own = conn.execute("SELECT 1 FROM companies WHERE id = ? AND tenant_id = ?", (company_id, tenant_id)).fetchone()
            if own is None:
                raise PlannerError("company does not belong to this tenant")
        row = conn.execute("SELECT id, revision, status FROM plans WHERE tenant_id = ? AND fingerprint = ?", (tenant_id, fp)).fetchone()
        if row is not None:
            conn.commit()
            return {"plan_id": row["id"], "revision": row["revision"], "duplicate": True, "status": row["status"]}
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


def _get_plan_snapshot(conn, tenant_id: str, plan_id: str) -> dict:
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



def get_plan(conn, tenant_id: str, plan_id: str) -> dict:
    """Read the revision and its steps in one snapshot (including nested writers)."""
    owns_transaction = not conn.in_transaction
    if owns_transaction:
        conn.execute("BEGIN")
    try:
        snapshot = _get_plan_snapshot(conn, tenant_id, plan_id)
        if owns_transaction:
            conn.commit()
        return snapshot
    except Exception:
        if owns_transaction:
            conn.rollback()
        raise


def _step_job_payload(plan, step):
    return {"plan_id": plan["id"], "revision": plan["revision"], "step_key": step["key"],
            "capability": step["capability"], "acceptance_criteria": step["acceptance_criteria"], "args": {}}


def _require_job_binding(job, plan, step):
    if job is None or job["kind"] != "plan.step":
        raise PlannerError("step's job is missing or of the wrong kind")
    try:
        payload = json.loads(job["payload"])
    except (TypeError, ValueError):
        raise PlannerError("malformed step job payload") from None
    if not isinstance(payload, dict) or type(payload.get("revision")) is not int or payload != _step_job_payload(plan, step):
        raise PlannerError("job payload does not match the approved plan revision and step")
    return payload


def _mark_terminal(conn, plan, step, status, job_id, evidence_digest="", detail=None):
    """Mark the step and corresponding assignment and append evidence atomically."""
    conn.execute("UPDATE plan_steps SET status = ?, job_id = ?, updated_at = ? "
                 "WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                 (status, job_id, _now(), plan["id"], plan["tenant_id"], step["key"]))
    conn.execute("INSERT INTO plan_step_events (plan_id, tenant_id, revision, step_key, event, job_id, evidence_digest, detail, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (plan["id"], plan["tenant_id"], plan["revision"], step["key"], status, job_id,
                  evidence_digest, json.dumps(detail) if detail else None, _now()))
    conn.execute("UPDATE agent_assignments SET status = ?, updated_at = ? "
                 "WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND step_key = ? AND status = 'assigned'",
                 ("completed" if status == "done" else status, _now(), plan["tenant_id"],
                  plan["id"], plan["revision"], step["key"]))


def _decompose_in_tx(conn, tenant_id, plan_id):
    from . import jobs
    plan = get_plan(conn, tenant_id, plan_id)
    if plan["status"] != "approved":
        raise PlannerError("only an approved plan can be decomposed (status=%s)" % plan["status"])
    done = {s["key"] for s in plan["steps"] if s["status"] == "done"}
    enqueued = []
    for step in plan["steps"]:
        if step["status"] != "pending" or not all(d in done for d in step["depends_on"]):
            continue
        payload = _step_job_payload(plan, step)
        base = "%s:r%d:%s" % (plan_id, plan["revision"], step["key"])
        jid = None
        last = None
        for n in range(MAX_STEP_JOB_GENERATIONS):
            key = base if n == 0 else "%s:retry%d" % (base, n)
            prev = conn.execute("SELECT id, kind, status, payload FROM jobs WHERE tenant_id = ? AND idempotency_key = ?",
                                (tenant_id, key)).fetchone()
            if prev is None:
                jid = jobs._enqueue_in_tx(conn, tenant_id, "plan.step", payload, idempotency_key=key)
                break
            _require_job_binding(prev, plan, step)   # fail closed on stale/preseeded keys
            last = prev["id"]
            if prev["status"] == "cancelled":
                _mark_terminal(conn, plan, step, "cancelled", last, detail={"reason": "job_cancelled"})
                break
            if prev["status"] != "dead":
                jid = prev["id"]   # recover a link if a prior implementation left a durable job
                break
        else:
            _mark_terminal(conn, plan, step, "failed", last, detail={"reason": "retry_generation_limit"})
        if jid is None:
            continue
        conn.execute("UPDATE plan_steps SET status = 'queued', job_id = ?, updated_at = ? "
                     "WHERE plan_id = ? AND tenant_id = ? AND step_key = ? AND status = 'pending'",
                     (jid, _now(), plan_id, tenant_id, step["key"]))
        conn.execute("UPDATE agent_assignments SET job_id = ?, updated_at = ? "
                     "WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND step_key = ? AND status = 'assigned'",
                     (jid, _now(), tenant_id, plan_id, plan["revision"], step["key"]))
        enqueued.append({"step": step["key"], "job_id": jid})
    return enqueued


def decompose(conn, tenant_id: str, plan_id: str) -> dict:
    """Enqueue ready steps and link the jobs in a single serialised transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        enqueued = _decompose_in_tx(conn, tenant_id, plan_id)
        conn.commit()
        return {"plan_id": plan_id, "enqueued": enqueued}
    except Exception:
        conn.rollback()
        raise


def _verify_job_receipt(conn, plan, step, job, evidence_digest=None):
    from . import tools
    payload = _require_job_binding(job, plan, step)
    if job["status"] != "done":
        raise PlannerError("evidence job has not completed successfully")
    try:
        result = json.loads(job["result"] or "{}")
    except (TypeError, ValueError):
        raise PlannerError("malformed job result") from None
    if not isinstance(result, dict):
        raise PlannerError("job result must be an object")
    digest = result.get("evidence_digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise PlannerError("successful completion requires a sha256 evidence digest")
    if evidence_digest is not None and digest != evidence_digest:
        raise PlannerError("evidence digest does not match the job's recorded result")
    assignments = conn.execute(
        "SELECT agent_id FROM agent_assignments WHERE tenant_id = ? AND plan_id = ? AND revision = ? "
        "AND step_key = ? AND job_id = ? AND capability = ? AND status IN ('assigned','completed')",
        (plan["tenant_id"], plan["id"], plan["revision"], step["key"], step["job_id"], step["capability"])).fetchall()
    if len(assignments) != 1 or not assignments[0]["agent_id"]:
        raise PlannerError("evidence job does not have an unambiguous agent assignment")
    agent_id = assignments[0]["agent_id"]
    context = {"plan_id": plan["id"], "revision": plan["revision"], "step_key": step["key"],
               "job_id": step["job_id"], "agent_id": agent_id}
    if type(result.get("revision")) is not int or any(result.get(k) != v for k, v in context.items()) or result.get("capability") != step["capability"]:
        raise PlannerError("job result metadata does not match the approved step")
    registry = tools.default_registry()
    matches = [n for n in registry.names() if registry.describe(n)["capability"] == step["capability"]]
    if len(matches) != 1 or not tools.verify_receipt(result, tenant_id=plan["tenant_id"], capability=step["capability"],
                                               tool_name=matches[0], args=payload["args"], context=context):
        raise PlannerError("job evidence receipt failed independent content/context verification")
    return digest


def _mark_plan_completed(conn, tenant_id, plan_id):
    plan = get_plan(conn, tenant_id, plan_id)
    completed = all(s["status"] == "done" for s in plan["steps"])
    if completed:
        conn.execute("UPDATE plans SET status = 'completed', updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (_now(), plan_id, tenant_id))
    return completed


def complete_step(conn, tenant_id: str, plan_id: str, step_key: str, job_id: str = "",
                  evidence_digest: str = "", ok: bool = True) -> dict:
    """Verify the linked result, mark completion and unblock dependents atomically.

    Receipt verification authenticates internal structure/content binding only;
    free-text acceptance criteria still need substantive independent review.
    """
    from . import jobs
    conn.execute("BEGIN IMMEDIATE")
    try:
        plan = get_plan(conn, tenant_id, plan_id)
        step = next((s for s in plan["steps"] if s["key"] == step_key), None)
        if step is None:
            raise PlannerError("unknown step: " + str(step_key))
        if not job_id or job_id != (step["job_id"] or ""):
            raise PlannerError("completion must reference the step's current job")
        job = conn.execute("SELECT kind,status,result,payload FROM jobs WHERE id = ? AND tenant_id = ?",
                           (job_id, tenant_id)).fetchone()
        _require_job_binding(job, plan, step)
        if step["status"] == "done" and ok:
            _verify_job_receipt(conn, plan, step, job, evidence_digest)
            conn.commit()
            return {"plan_id": plan_id, "step": step_key, "already": True, "unblocked": []}
        if plan["status"] != "approved" or step["status"] != "queued":
            raise PlannerError("completion requires an approved plan's queued step")
        done = {s["key"] for s in plan["steps"] if s["status"] == "done"}
        if not all(d in done for d in step["depends_on"]):
            raise PlannerError("step dependencies are not all done")
        if not ok:
            jobs._cancel_in_tx(conn, tenant_id, job_id, "step_failed")
            _mark_terminal(conn, plan, step, "failed", job_id)
            conn.commit()
            return {"plan_id": plan_id, "step": step_key, "failed": True, "unblocked": [], "plan_completed": False}
        digest = _verify_job_receipt(conn, plan, step, job, evidence_digest)
        _mark_terminal(conn, plan, step, "done", job_id, digest)
        unblocked = _decompose_in_tx(conn, tenant_id, plan_id)
        completed = _mark_plan_completed(conn, tenant_id, plan_id)
        conn.commit()
        return {"plan_id": plan_id, "step": step_key, "unblocked": unblocked, "plan_completed": completed}
    except Exception:
        conn.rollback()
        raise


def revisions(conn, tenant_id: str, plan_id: str) -> list[dict]:
    rows = conn.execute("SELECT revision, plan_json, created_at FROM plan_revisions WHERE plan_id = ? AND tenant_id = ? ORDER BY revision",
                        (plan_id, tenant_id)).fetchall()
    return [{"revision": r["revision"], "plan": json.loads(r["plan_json"]), "created_at": r["created_at"]} for r in rows]


def revise(conn, tenant_id: str, plan_id: str, new_plan: dict, capabilities, *,
           expected_revision: int | None = None) -> dict:
    """Create a draft revision and revoke obsolete work inside one write transaction."""
    from . import jobs
    new_plan = validate_plan(new_plan, capabilities)
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        old = get_plan(conn, tenant_id, plan_id)
        if expected_revision is not None and expected_revision != old["revision"]:
            raise PlannerError("plan revision conflict")
        rev = old["revision"] + 1
        # Revoke linked running work as well as queued jobs. The worker polls
        # cancellation and completion/heartbeat require the old fence to remain valid.
        # Include orphan jobs, but scope revocation to the exact old-revision
        # idempotency namespace rather than trusting a potentially stale link.
        prefix = "%s:r%d:" % (plan_id, old["revision"])
        for row in conn.execute("SELECT id FROM jobs WHERE tenant_id = ? AND kind = 'plan.step' "
                                "AND substr(idempotency_key, 1, ?) = ? AND status IN ('queued','running')",
                                (tenant_id, len(prefix), prefix)).fetchall():
            jobs._cancel_in_tx(conn, tenant_id, row["id"], "plan_revised")
        conn.execute("UPDATE agent_assignments SET status = 'cancelled', updated_at = ? "
                     "WHERE tenant_id = ? AND plan_id = ? AND revision = ? AND status = 'assigned'",
                     (now, tenant_id, plan_id, old["revision"]))
        conn.execute("UPDATE plans SET revision = ?, plan_json = ?, status = 'draft', updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (rev, json.dumps(new_plan, sort_keys=True), now, plan_id, tenant_id))
        conn.execute("INSERT INTO plan_revisions (id, plan_id, tenant_id, revision, plan_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     ("pr_" + secrets.token_hex(8), plan_id, tenant_id, rev, json.dumps(new_plan, sort_keys=True), now))
        conn.execute("DELETE FROM plan_steps WHERE plan_id = ? AND tenant_id = ?", (plan_id, tenant_id))
        for i, st in enumerate(new_plan["steps"]):
            conn.execute("INSERT INTO plan_steps (plan_id, tenant_id, step_key, position, title, capability, depends_on, acceptance, agent, est_tokens, status, updated_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)",
                         (plan_id, tenant_id, st["key"], i, st["title"], st["capability"], json.dumps(st["depends_on"]),
                          json.dumps(st["acceptance_criteria"]), st["agent"], st["estimated_tokens"], now))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"plan_id": plan_id, "revision": rev, "steps": [st["key"] for st in new_plan["steps"]]}


def approve(conn, tenant_id: str, plan_id: str, *, expected_revision: int | None = None) -> dict:
    """Trusted internal approval. External callers must provide authorised actor/revision."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        plan = get_plan(conn, tenant_id, plan_id)
        if expected_revision is not None and expected_revision != plan["revision"]:
            raise PlannerError("plan revision conflict")
        if plan["status"] == "approved":
            conn.commit()
            return {"plan_id": plan_id, "revision": plan["revision"], "status": "approved", "already": True}
        if plan["status"] != "draft":
            raise PlannerError("only a draft plan can be approved (status=%s)" % plan["status"])
        conn.execute("UPDATE plans SET status = 'approved', updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (_now(), plan_id, tenant_id))
        conn.commit()
        return {"plan_id": plan_id, "revision": plan["revision"], "status": "approved", "already": False}
    except Exception:
        conn.rollback()
        raise


def reconcile(conn, tenant_id: str, plan_id: str) -> dict:
    """Repair durable dead/finished job gaps atomically without endless retries.

    Cancelled work remains cancelled; missing jobs or malformed/legacy evidence
    fail closed rather than risk repeating work whose side effects are unknown.
    """
    conn.execute("BEGIN IMMEDIATE")
    try:
        plan = get_plan(conn, tenant_id, plan_id)
        if plan["status"] != "approved":
            conn.commit()
            return {"plan_id": plan_id, "status": plan["status"], "action": "skipped (not approved)"}
        reset, completed, failed, cancelled = [], [], [], []
        for step in plan["steps"]:
            if step["status"] != "queued":
                continue
            jid = step["job_id"]
            job = conn.execute("SELECT kind,status,result,payload FROM jobs WHERE id = ? AND tenant_id = ?",
                               (jid, tenant_id)).fetchone() if jid else None
            binding_valid = False
            try:
                _require_job_binding(job, plan, step)
                binding_valid = True
                if job["status"] == "done":
                    done = {st["key"] for st in plan["steps"] if st["status"] == "done"}
                    if not all(d in done for d in step["depends_on"]):
                        raise PlannerError("evidence job's dependencies are not done")
                    digest = _verify_job_receipt(conn, plan, step, job)
                    _mark_terminal(conn, plan, step, "done", jid, digest)
                    step["status"] = "done"
                    completed.append(step["key"])
                elif job["status"] == "dead":
                    conn.execute("UPDATE plan_steps SET status = 'pending', job_id = NULL, updated_at = ? "
                                 "WHERE plan_id = ? AND tenant_id = ? AND step_key = ?",
                                 (_now(), plan_id, tenant_id, step["key"]))
                    reset.append(step["key"])
                elif job["status"] == "cancelled":
                    _mark_terminal(conn, plan, step, "cancelled", jid, detail={"reason": "job_cancelled"})
                    cancelled.append(step["key"])
            except PlannerError as exc:
                from . import jobs
                if jid and binding_valid:
                    jobs._cancel_in_tx(conn, tenant_id, jid, "invalid_plan_evidence")
                _mark_terminal(conn, plan, step, "failed", jid, detail={"reason": str(exc)})
                failed.append(step["key"])
        enqueued = _decompose_in_tx(conn, tenant_id, plan_id)
        final = get_plan(conn, tenant_id, plan_id)
        failed.extend(st["key"] for st in final["steps"] if st["key"] in reset and st["status"] == "failed")
        plan_completed = _mark_plan_completed(conn, tenant_id, plan_id)
        conn.commit()
        return {"plan_id": plan_id, "reset": reset, "enqueued": enqueued, "completed": completed,
                "failed": failed, "cancelled": cancelled, "plan_completed": plan_completed}
    except Exception:
        conn.rollback()
        raise
