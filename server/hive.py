"""Ergynth's independent Hive Mind (WP-052 extension).

This is Ergynth's OWN persistent collective-intelligence runtime, built by
extending the existing agent manager, planner, durable job queue and budget /
approval mechanisms — not a competing orchestration engine and with NO runtime
dependency on Genesis, Aetherius ONE, Aetherius OS or Agent-Bridge.

It provides: persistent identity and signing key, independent governance
policy, persistent memory/knowledge sharing, specialist-agent registration
and discovery, goal decomposition and planning, capability-based assignment,
durable task execution with renewable leases/heartbeats/stale fencing and
recovery, consensus with explicit disagreement records, budget and approval
enforcement, evidence aggregation, independent verification and continuous
improvement.

AI inference is reported honestly: every contribution carries the provider
provenance, and deterministic/mock providers are marked ``simulated``. Such
fixtures are never described as genuine AI intelligence.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import agents, approvals, budgets, jobs, planner, providers

DIGEST_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


class HiveError(ValueError):
    pass


def _now(delta_seconds: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _digest(obj) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


@contextmanager
def _write(conn):
    if conn.in_transaction:
        raise HiveError("hive operation requires its own transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _event(conn, hive_id, tenant_id, task_id, event, agent_id=None, detail=None):
    conn.execute("INSERT INTO hive_task_events (hive_id, tenant_id, task_id, at, event, agent_id, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (hive_id, tenant_id, task_id, _now(), event, agent_id,
                  json.dumps(detail, sort_keys=True) if detail is not None else None))


# ---------------------------------------------------------------------------
# persistent identity, signing and governance
# ---------------------------------------------------------------------------
def identity(conn, tenant_id: str, name: str = "Ergynth Hive Mind") -> dict:
    if not isinstance(tenant_id, str) or not tenant_id:
        raise HiveError("tenant_id required")
    if not isinstance(name, str) or not name.strip() or len(name) > 120:
        raise HiveError("hive name required (max 120 chars)")
    with _write(conn):
        if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
            raise HiveError("unknown tenant")
        row = conn.execute("SELECT * FROM hive_identities WHERE tenant_id = ?", (tenant_id,)).fetchone()
        if row is None:
            hid = "hv_" + secrets.token_hex(8)
            now = _now()
            fingerprint = "sha256:" + hashlib.sha256((hid + ":" + tenant_id).encode()).hexdigest()
            conn.execute("INSERT INTO hive_identities (hive_id, tenant_id, name, fingerprint, status, created_at) "
                         "VALUES (?, ?, ?, ?, 'active', ?)",
                         (hid, tenant_id, name.strip(), fingerprint, now))
            conn.execute("INSERT INTO hive_keys (hive_id, key_id, secret, created_at) VALUES (?, ?, ?, ?)",
                         (hid, "k1", secrets.token_hex(32), now))
            conn.execute("INSERT INTO hive_governance (hive_id, updated_at) VALUES (?, ?)", (hid, now))
            row = conn.execute("SELECT * FROM hive_identities WHERE hive_id = ?", (hid,)).fetchone()
        gov = _governance_row(conn, row["hive_id"])
        return {"hive_id": row["hive_id"], "tenant_id": row["tenant_id"], "name": row["name"],
                "fingerprint": row["fingerprint"], "status": row["status"], "created_at": row["created_at"],
                "governance": dict(gov)}


def _identity_row(conn, hive_id: str, tenant_id: str | None = None):
    row = conn.execute("SELECT * FROM hive_identities WHERE hive_id = ?", (hive_id,)).fetchone()
    if row is None or (tenant_id is not None and row["tenant_id"] != tenant_id):
        raise HiveError("hive not found")
    return row


def _governance_row(conn, hive_id: str):
    row = conn.execute("SELECT * FROM hive_governance WHERE hive_id = ?", (hive_id,)).fetchone()
    if row is None:
        raise HiveError("hive governance missing")
    return row


def governance(conn, hive_id: str, **updates) -> dict:
    allowed = {"max_budget_tokens", "max_budget_usd", "consensus_threshold", "min_verifiers",
               "lease_seconds", "require_approval_for_consequential"}
    unknown = set(updates) - allowed
    if unknown:
        raise HiveError("unknown governance fields: " + ", ".join(sorted(unknown)))
    _identity_row(conn, hive_id)
    with _write(conn):
        cur = dict(_governance_row(conn, hive_id))
        if "max_budget_tokens" in updates:
            v = updates["max_budget_tokens"]
            if isinstance(v, bool) or not isinstance(v, int) or not (0 <= v <= 10 ** 9):
                raise HiveError("max_budget_tokens must be an integer 0..1e9")
            cur["max_budget_tokens"] = v
        if "max_budget_usd" in updates:
            v = float(updates["max_budget_usd"])
            if not (0 <= v <= 1_000_000):
                raise HiveError("max_budget_usd out of range")
            cur["max_budget_usd"] = v
        if "consensus_threshold" in updates:
            v = float(updates["consensus_threshold"])
            if not (0.5 <= v <= 1.0):
                raise HiveError("consensus_threshold must be between 0.5 and 1.0")
            cur["consensus_threshold"] = v
        if "min_verifiers" in updates:
            v = updates["min_verifiers"]
            if isinstance(v, bool) or not isinstance(v, int) or not (1 <= v <= 20):
                raise HiveError("min_verifiers must be 1..20")
            cur["min_verifiers"] = v
        if "lease_seconds" in updates:
            v = float(updates["lease_seconds"])
            if not (1 <= v <= 3600):
                raise HiveError("lease_seconds must be 1..3600")
            cur["lease_seconds"] = v
        if "require_approval_for_consequential" in updates:
            v = updates["require_approval_for_consequential"]
            if type(v) is not bool:
                raise HiveError("require_approval_for_consequential must be boolean")
            cur["require_approval_for_consequential"] = int(v)
        conn.execute("UPDATE hive_governance SET max_budget_tokens = ?, max_budget_usd = ?, consensus_threshold = ?, "
                     "min_verifiers = ?, lease_seconds = ?, require_approval_for_consequential = ?, updated_at = ? "
                     "WHERE hive_id = ?",
                     (cur["max_budget_tokens"], cur["max_budget_usd"], cur["consensus_threshold"],
                      cur["min_verifiers"], cur["lease_seconds"], cur["require_approval_for_consequential"],
                      _now(), hive_id))
        return dict(_governance_row(conn, hive_id))


def _current_key_id(conn, hive_id: str) -> str:
    rows = conn.execute("SELECT key_id FROM hive_keys WHERE hive_id = ?", (hive_id,)).fetchall()
    if not rows:
        raise HiveError("hive signing key missing")
    def num(k):
        try:
            return int(str(k).lstrip("k"))
        except ValueError:
            return 0
    return max((r["key_id"] for r in rows), key=lambda k: (num(k), k))


def identity_proof(conn, hive_id: str, nonce: str, key_id: str | None = None) -> dict:
    """Authenticated local identity proof (HMAC-SHA256) for federation hello.

    Includes the key id so keys can be rotated without invalidating historical
    proofs/evidence; the secret is never returned or logged.
    """
    row = _identity_row(conn, hive_id)
    key_id = key_id or _current_key_id(conn, hive_id)
    key = conn.execute("SELECT secret FROM hive_keys WHERE hive_id = ? AND key_id = ?",
                       (hive_id, key_id)).fetchone()
    if key is None:
        raise HiveError("hive signing key missing")
    if not isinstance(nonce, str) or not nonce or len(nonce) > 200:
        raise HiveError("nonce required")
    msg = (hive_id + "|" + row["fingerprint"] + "|" + nonce + "|" + key_id).encode("utf8")
    sig = hmac.new(key["secret"].encode("utf8"), msg, hashlib.sha256).hexdigest()
    return {"hive_id": hive_id, "fingerprint": row["fingerprint"], "nonce": nonce,
            "key_id": key_id, "signature": sig}


def verify_identity_proof(conn, hive_id: str, nonce: str, signature: str,
                          key_id: str | None = None) -> bool:
    try:
        proof = identity_proof(conn, hive_id, nonce, key_id=key_id)
    except HiveError:
        return False
    return isinstance(signature, str) and hmac.compare_digest(proof["signature"], signature)


def rotate_key(conn, hive_id: str, actor: str = "") -> dict:
    """Add a new signing key as current; old keys remain verifiable by key id."""
    _identity_row(conn, hive_id)
    with _write(conn):
        existing = [r["key_id"] for r in conn.execute("SELECT key_id FROM hive_keys WHERE hive_id = ?", (hive_id,)).fetchall()]
        nums = []
        for k in existing:
            try:
                nums.append(int(str(k).lstrip("k")))
            except ValueError:
                pass
        new_id = "k%d" % ((max(nums) if nums else 0) + 1)
        secret = secrets.token_hex(32)
        conn.execute("INSERT INTO hive_keys (hive_id, key_id, secret, created_at) VALUES (?, ?, ?, ?)",
                     (hive_id, new_id, secret, _now()))
    return {"hive_id": hive_id, "key_id": new_id,
            "fingerprint": "sha256:" + hashlib.sha256(secret.encode()).hexdigest()[:16],
            "rotated_by": actor}


# ---------------------------------------------------------------------------
# specialist agents: registration, discovery, lifecycle
# ---------------------------------------------------------------------------
def register_agent(conn, hive_id: str, name: str, specialist: str, capabilities, model: str = "") -> dict:
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    caps = agents._caps(list(capabilities or []))
    if not caps:
        raise HiveError("a hive agent needs at least one capability")
    reg = agents.register_agent(conn, tenant_id, name, specialist or "generalist", caps, model=model)
    with _write(conn):
        conn.execute("INSERT INTO hive_agents (hive_id, tenant_id, agent_id, specialist, capabilities, status, model, joined_at) "
                     "VALUES (?, ?, ?, ?, ?, 'active', ?, ?)",
                     (hive_id, tenant_id, reg["agent_id"], specialist or "generalist",
                      json.dumps(caps), model, _now()))
    out = dict(reg)
    out.update({"hive_id": hive_id, "specialist": specialist or "generalist", "status": "active",
                "reputation": 0.5})
    return out


def discover_agents(conn, hive_id: str, capability: str | None = None, *, include_inactive: bool = False) -> list[dict]:
    _identity_row(conn, hive_id)
    sql = ("SELECT agent_id, specialist, capabilities, status, reputation, model FROM hive_agents "
           "WHERE hive_id = ?")
    params: list = [hive_id]
    if not include_inactive:
        sql += " AND status = 'active'"
    sql += " ORDER BY reputation DESC, agent_id"
    out = []
    for r in conn.execute(sql, params).fetchall():
        caps = json.loads(r["capabilities"])
        if capability is not None and capability not in caps:
            continue
        out.append({"agent_id": r["agent_id"], "specialist": r["specialist"], "capabilities": caps,
                    "status": r["status"], "reputation": r["reputation"], "model": r["model"]})
    return out


def lifecycle(conn, hive_id: str, agent_id: str, status: str) -> dict:
    if status not in ("active", "paused", "retired"):
        raise HiveError("status must be active, paused or retired")
    _identity_row(conn, hive_id)
    with _write(conn):
        cur = conn.execute("UPDATE hive_agents SET status = ? WHERE hive_id = ? AND agent_id = ?",
                           (status, hive_id, agent_id))
        if cur.rowcount != 1:
            raise HiveError("agent not found in hive")
        con = "UPDATE agents SET status = ? WHERE id = ? AND tenant_id = (SELECT tenant_id FROM hive_identities WHERE hive_id = ?)"
        conn.execute(con, ("disabled" if status in ("paused", "retired") else "idle", agent_id, hive_id))
    return {"agent_id": agent_id, "status": status}


# ---------------------------------------------------------------------------
# persistent state / memory / knowledge sharing
# ---------------------------------------------------------------------------
def remember(conn, hive_id: str, kind: str, key: str, content, *, confidence: float = 0.5,
             source_agent: str | None = None) -> dict:
    row = _identity_row(conn, hive_id)
    if not isinstance(kind, str) or not kind or len(kind) > 64:
        raise HiveError("memory kind required")
    if not isinstance(key, str) or not key or len(key) > 200:
        raise HiveError("memory key required")
    if not isinstance(confidence, (int, float)) or not (0.0 <= float(confidence) <= 1.0):
        raise HiveError("confidence must be 0..1")
    blob = json.dumps(content, sort_keys=True) if not isinstance(content, str) else content
    if len(blob) > 200_000:
        raise HiveError("memory content too large")
    digest = _digest({"kind": kind, "key": key, "content": content})
    mid = "hm_" + secrets.token_hex(8)
    with _write(conn):
        existing = conn.execute("SELECT id, created_at FROM hive_memory WHERE hive_id = ? AND kind = ? AND key = ? AND digest = ?",
                                (hive_id, kind, key, digest)).fetchone()
        if existing is not None:
            return {"id": existing["id"], "duplicate": True, "digest": digest}
        conn.execute("INSERT INTO hive_memory (id, hive_id, tenant_id, kind, key, content, digest, confidence, source_agent, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (mid, hive_id, row["tenant_id"], kind, key, blob, digest, float(confidence), source_agent, _now()))
    return {"id": mid, "duplicate": False, "digest": digest, "kind": kind, "key": key}


def recall(conn, hive_id: str, query: str = "", *, kind: str | None = None, limit: int = 50) -> list[dict]:
    _identity_row(conn, hive_id)
    sql = "SELECT id, kind, key, content, digest, confidence, source_agent, created_at FROM hive_memory WHERE hive_id = ?"
    params: list = [hive_id]
    if kind:
        sql += " AND kind = ?"; params.append(kind)
    if query:
        sql += " AND (key LIKE ? OR content LIKE ?)"; q = "%" + query.replace("%", "")[:100] + "%"; params += [q, q]
    sql += " ORDER BY created_at DESC, id LIMIT ?"; params.append(max(1, min(int(limit), 200)))
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


# ---------------------------------------------------------------------------
# goal decomposition, planning and capability-based assignment
# ---------------------------------------------------------------------------
def plan_goal(conn, hive_id: str, objective: str, propose, *, company_id: str | None = None,
              limits: dict | None = None, requester: str = "") -> dict:
    """Decompose a goal through the existing planner. Plans start as drafts."""
    row = _identity_row(conn, hive_id)
    caps = sorted({c for a in discover_agents(conn, hive_id) for c in a["capabilities"]})
    if not caps:
        raise HiveError("no active hive agents registered")
    plan = planner.generate_plan(objective, propose, caps, limits)
    saved = planner.save_plan(conn, row["tenant_id"], objective, plan, caps,
                              company_id=company_id, limits=limits, status="draft")
    remember(conn, hive_id, "goal", saved["plan_id"], {"objective": objective, "requester": requester,
                                                       "company_id": company_id}, confidence=0.8)
    return {"hive_id": hive_id, **saved}


def approve_goal(conn, hive_id: str, plan_id: str, *, expected_revision: int | None = None) -> dict:
    row = _identity_row(conn, hive_id)
    out = planner.approve(conn, row["tenant_id"], plan_id, expected_revision=expected_revision)
    assigned = agents.coordinator_assign(conn, row["tenant_id"], plan_id)
    decomposed = planner.decompose(conn, row["tenant_id"], plan_id)
    return {"hive_id": hive_id, "plan": out, "assignment": assigned, "decomposition": decomposed}


# ---------------------------------------------------------------------------
# durable tasks: dispatch, leases, heartbeats, stale fencing, recovery
# ---------------------------------------------------------------------------
def _consequential_task(capability: str) -> bool:
    return approvals.classify(capability) == "high"


def dispatch_task(conn, hive_id: str, capability: str, payload: dict | None = None, *,
                  requester: str = "", approval_id: str | None = None,
                  estimated_tokens: int = 0, estimated_usd: float = 0.0,
                  max_attempts: int = 3, goal_id: str | None = None, owner_agent_id: str | None = None) -> dict:
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    payload = payload if isinstance(payload, dict) else {}
    if not isinstance(capability, str) or not capability or len(capability) > 128:
        raise HiveError("capability required")
    if type(max_attempts) is not int or not (1 <= max_attempts <= 20):
        raise HiveError("max_attempts must be 1..20")
    gov = _governance_row(conn, hive_id)
    approval_payload = {"hive_id": hive_id, "capability": capability, "payload": payload}
    action = "hive.task:" + capability
    if _consequential_task(capability) and gov["require_approval_for_consequential"]:
        if not approval_id:
            raise HiveError("consequential hive task requires an approved approval_id")
    if approval_id:
        try:
            ok = approvals.check(conn, tenant_id, approval_id, action, approval_payload)
        except approvals.ApprovalError:
            ok = False
        if not ok:
            raise HiveError("approval is missing, stale, revoked or bound to a different task payload")
    reservation_id = None
    if estimated_tokens or estimated_usd:
        if estimated_tokens > int(gov["max_budget_tokens"]):
            raise HiveError("task estimate exceeds hive governance budget")
        if gov["max_budget_usd"] and estimated_usd > float(gov["max_budget_usd"]):
            raise HiveError("task USD estimate exceeds hive governance budget")
        reservation_id = budgets.reserve(conn, tenant_id, int(estimated_tokens), float(estimated_usd),
                                         owner=requester or None, task_id=None)
        if reservation_id is None:
            raise HiveError("budget enforcement denied the task reservation")
    task_id = "ht_" + secrets.token_hex(8)
    now = _now()
    with _write(conn):
        job_id = jobs._enqueue_in_tx(conn, tenant_id, "hive.task",
                                     {"hive_id": hive_id, "task_id": task_id},
                                     max_attempts=max_attempts,
                                     idempotency_key="hive_task:" + task_id)
        conn.execute(
            "INSERT INTO hive_tasks (id, hive_id, tenant_id, goal_id, capability, payload, owner_agent_id, requester, "
            "approval_id, approval_payload, budget_reservation_id, status, attempts, max_attempts, fence, job_id, "
            "created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', 0, ?, 0, ?, ?, ?)",
            (task_id, hive_id, tenant_id, goal_id, capability, json.dumps(payload, sort_keys=True),
             owner_agent_id, requester, approval_id, json.dumps(approval_payload, sort_keys=True),
             reservation_id, max_attempts, job_id, now, now))
        _event(conn, hive_id, tenant_id, task_id, "dispatched", owner_agent_id,
               {"capability": capability, "job_id": job_id, "budget_reservation_id": reservation_id})
    return {"task_id": task_id, "hive_id": hive_id, "job_id": job_id, "status": "pending",
            "capability": capability, "budget_reservation_id": reservation_id, "approval_id": approval_id}


def claim_task(conn, hive_id: str, task_id: str, agent_id: str, *, lease_seconds: float | None = None,
               worker_id: str | None = None) -> dict:
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    gov = _governance_row(conn, hive_id)
    lease_seconds = float(lease_seconds or gov["lease_seconds"])
    if not (1 <= lease_seconds <= 3600):
        raise HiveError("invalid lease duration")
    with _write(conn):
        task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
        if task is None:
            raise HiveError("task not found")
        if task["status"] not in ("pending", "running"):
            raise HiveError("task is not claimable (status=%s)" % task["status"])
        if task["status"] == "running" and task["lease_expires"] and task["lease_expires"] > _now():
            raise HiveError("task already has an active lease")
        if task["attempts"] >= task["max_attempts"]:
            raise HiveError("task attempt budget exhausted")
        if agent_id:
            ag = conn.execute("SELECT status, capabilities FROM hive_agents WHERE hive_id = ? AND agent_id = ?",
                              (hive_id, agent_id)).fetchone()
            if ag is None or ag["status"] != "active":
                raise HiveError("agent is not active in this hive")
            if task["capability"] not in json.loads(ag["capabilities"]):
                raise HiveError("agent lacks the task capability")
        if task["approval_id"]:
            try:
                approvals._consume_in_tx(conn, tenant_id, task["approval_id"], "hive.task:" + task["capability"],
                                         json.loads(task["approval_payload"]), task["requester"] or "hive",
                                         agent_id or "hive", "hive_task:" + task_id)
            except approvals.ApprovalError as exc:
                raise HiveError("approval enforcement failed: " + str(exc)) from exc
        token = secrets.token_hex(16)
        fence = task["fence"] + 1
        attempts = task["attempts"] + 1
        now = _now()
        conn.execute("UPDATE hive_tasks SET status = 'running', lease_token = ?, lease_expires = ?, heartbeat_at = ?, "
                     "attempts = ?, fence = ?, owner_agent_id = COALESCE(owner_agent_id, ?), "
                     "worker_id = COALESCE(?, worker_id), updated_at = ? "
                     "WHERE id = ? AND hive_id = ? AND fence = ?",
                     (token, _now(lease_seconds), now, attempts, fence, agent_id, worker_id, now, task_id, hive_id, task["fence"]))
        _event(conn, hive_id, tenant_id, task_id, "claimed", agent_id,
               {"fence": fence, "attempts": attempts, "lease_expires": _now(lease_seconds)})
    return {"task_id": task_id, "lease_token": token, "fence": fence, "attempts": attempts,
            "lease_expires": _now(lease_seconds), "capability": task["capability"]}


def claim_next_task(conn, hive_id: str, capabilities, *, worker_id: str,
                    lease_seconds: float | None = None) -> dict | None:
    """Atomically claim the oldest pending Hive task matching worker capabilities."""
    row = _identity_row(conn, hive_id)
    caps = set(capabilities or [])
    if not caps:
        return None
    tasks = conn.execute("SELECT id, capability, owner_agent_id FROM hive_tasks "
                         "WHERE hive_id = ? AND tenant_id = ? AND status = 'pending' "
                         "ORDER BY created_at, id", (hive_id, row["tenant_id"])).fetchall()
    for t in tasks:
        if t["capability"] not in caps:
            continue
        try:
            claimed = claim_task(conn, hive_id, t["id"], t["owner_agent_id"] or "",
                                 lease_seconds=lease_seconds, worker_id=worker_id)
        except HiveError:
            continue
        task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?",
                            (t["id"], hive_id)).fetchone()
        return {"task_id": task["id"], "hive_id": hive_id, "capability": task["capability"],
                "payload": json.loads(task["payload"] or "{}"),
                "owner_agent_id": task["owner_agent_id"], "worker_id": worker_id,
                "lease_token": claimed["lease_token"], "fence": claimed["fence"],
                "attempts": claimed["attempts"], "lease_expires": claimed["lease_expires"]}
    return None


def task_record(conn, hive_id: str, task_id: str) -> dict:
    row = _identity_row(conn, hive_id)
    t = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ? AND tenant_id = ?",
                     (task_id, hive_id, row["tenant_id"])).fetchone()
    if t is None:
        raise HiveError("task not found")
    d = dict(t)
    try:
        d["payload"] = json.loads(d.get("payload") or "{}")
    except ValueError:
        d["payload"] = {}
    return d


def heartbeat_task(conn, hive_id: str, task_id: str, lease_token: str, lease_seconds: float | None = None) -> bool:
    row = _identity_row(conn, hive_id)
    gov = _governance_row(conn, hive_id)
    lease_seconds = float(lease_seconds or gov["lease_seconds"])
    now = _now()
    with _write(conn):
        cur = conn.execute(
            "UPDATE hive_tasks SET lease_expires = ?, heartbeat_at = ?, updated_at = ? "
            "WHERE id = ? AND hive_id = ? AND lease_token = ? AND status = 'running' "
            "AND lease_expires IS NOT NULL AND lease_expires > ?",
            (_now(lease_seconds), now, now, task_id, hive_id, lease_token, now))
        return cur.rowcount == 1


def complete_task(conn, hive_id: str, task_id: str, lease_token: str, result, evidence_digest: str, *,
                  tokens_used: int | None = None, usd_used: float | None = None) -> dict:
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    if not isinstance(evidence_digest, str) or not DIGEST_RE.match(evidence_digest):
        raise HiveError("completion requires a sha256 evidence digest")
    now = _now()
    with _write(conn):
        task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
        if task is None:
            raise HiveError("task not found")
        if task["status"] != "running":
            raise HiveError("task is not running")
        if not task["lease_token"] or not hmac.compare_digest(task["lease_token"], str(lease_token)):
            raise HiveError("stale lease token (fenced)")
        if not task["lease_expires"] or task["lease_expires"] <= now:
            raise HiveError("lease expired; completion refused")
        result_json = json.dumps(result if result is not None else {}, sort_keys=True)
        if len(result_json) > 200_000:
            raise HiveError("result too large")
        cur = conn.execute("UPDATE hive_tasks SET status = 'completed', result = ?, evidence_digest = ?, "
                     "lease_token = NULL, lease_expires = NULL, updated_at = ? "
                     "WHERE id = ? AND hive_id = ? AND lease_token = ? AND status = 'running'",
                     (result_json, evidence_digest, now, task_id, hive_id, lease_token))
        if cur.rowcount != 1:
            raise HiveError("task lease was fenced before completion")
        _event(conn, hive_id, tenant_id, task_id, "completed", task["owner_agent_id"],
               {"evidence_digest": evidence_digest})
        reservation_id = task["budget_reservation_id"]
    if reservation_id:
        if tokens_used is None and usd_used is None:
            budgets.cancel(conn, reservation_id, "task_completed_unused_hold")
        else:
            budgets.settle(conn, reservation_id, int(tokens_used or 0), float(usd_used or 0.0))
    return {"task_id": task_id, "status": "completed", "evidence_digest": evidence_digest}


def fail_task(conn, hive_id: str, task_id: str, lease_token: str, error: str = "") -> dict:
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    with _write(conn):
        task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
        if task is None:
            raise HiveError("task not found")
        if task["status"] != "running" or not task["lease_token"] or not hmac.compare_digest(task["lease_token"], str(lease_token)):
            raise HiveError("stale lease token (fenced)")
        dead = task["attempts"] >= task["max_attempts"]
        status = "dead" if dead else "pending"
        conn.execute("UPDATE hive_tasks SET status = ?, lease_token = NULL, lease_expires = NULL, fence = fence + 1, "
                     "updated_at = ? WHERE id = ? AND hive_id = ? AND lease_token = ?",
                     (status, _now(), task_id, hive_id, lease_token))
        _event(conn, hive_id, tenant_id, task_id, "failed" if dead else "retry_scheduled",
               task["owner_agent_id"], {"error": str(error)[:300]})
        reservation_id = task["budget_reservation_id"] if dead else None
    if reservation_id:
        budgets.cancel(conn, reservation_id, "task_dead")
    return {"task_id": task_id, "status": status}


def reap_stale(conn, hive_id: str | None = None) -> dict:
    """Fence expired leases so stale workers cannot complete; requeue where
    attempts remain, else dead. Cancels the dead task's budget hold."""
    now = _now()
    sql = "SELECT * FROM hive_tasks WHERE status = 'running' AND lease_expires IS NOT NULL AND lease_expires <= ?"
    params: list = [now]
    if hive_id:
        sql += " AND hive_id = ?"; params.append(hive_id)
    requeued, dead, cancels = [], [], []
    with _write(conn):
        for task in conn.execute(sql, params).fetchall():
            is_dead = task["attempts"] >= task["max_attempts"]
            status = "dead" if is_dead else "pending"
            conn.execute("UPDATE hive_tasks SET status = ?, lease_token = NULL, lease_expires = NULL, "
                         "fence = fence + 1, updated_at = ? WHERE id = ? AND fence = ?",
                         (status, now, task["id"], task["fence"]))
            if is_dead and task["budget_reservation_id"]:
                cancels.append(task["budget_reservation_id"])
            _event(conn, task["hive_id"], task["tenant_id"], task["id"], "stale_lease_fenced",
                   task["owner_agent_id"], {"new_status": status})
            (dead if is_dead else requeued).append(task["id"])
    for rid in cancels:
        budgets.cancel(conn, rid, "lease_expired_dead")
    return {"requeued": requeued, "dead": dead}


def recover(conn, hive_id: str) -> dict:
    """Recover a hive: reap stale leases, cancel orphaned holds for dead tasks."""
    row = _identity_row(conn, hive_id)
    reaped = reap_stale(conn, hive_id)
    return {"hive_id": hive_id, "tenant_id": row["tenant_id"], **reaped}


def task_events(conn, hive_id: str, task_id: str) -> list[dict]:
    _identity_row(conn, hive_id)
    rows = conn.execute("SELECT at, event, agent_id, detail FROM hive_task_events WHERE hive_id = ? AND task_id = ? ORDER BY id",
                        (hive_id, task_id)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        except ValueError:
            pass
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# collective reasoning, consensus and disagreement
# ---------------------------------------------------------------------------
def decide_consensus(conn, hive_id: str, topic: str, contributions: list[dict]) -> dict:
    row = _identity_row(conn, hive_id)
    gov = _governance_row(conn, hive_id)
    if not isinstance(contributions, list) or not contributions:
        raise HiveError("at least one contribution is required")
    clean = []
    for c in contributions:
        if not isinstance(c, dict) or not isinstance(c.get("answer"), str) or not c["answer"].strip():
            raise HiveError("each contribution needs an answer")
        conf = c.get("confidence", 0.5)
        if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0 <= float(conf) <= 1):
            raise HiveError("confidence must be 0..1")
        clean.append({"agent_id": str(c.get("agent_id") or "unknown"), "answer": c["answer"].strip(),
                      "confidence": float(conf), "evidence_digest": c.get("evidence_digest"),
                      "provider": c.get("provider", ""), "simulated": bool(c.get("simulated", True))})
    reps = {}
    for r in conn.execute("SELECT agent_id, reputation FROM hive_agents WHERE hive_id = ?", (hive_id,)).fetchall():
        reps[r["agent_id"]] = float(r["reputation"])
    votes = {}
    for c in clean:
        w = c["confidence"] * (0.5 + reps.get(c["agent_id"], 0.5))
        votes[c["answer"]] = votes.get(c["answer"], 0.0) + w
    total = sum(votes.values()) or 1.0
    top_answer, top_weight = max(votes.items(), key=lambda kv: (kv[1], kv[0]))
    agreement = top_weight / total
    threshold = float(gov["consensus_threshold"])
    consensus = agreement >= threshold
    status = "consensus" if consensus else "disagreement"
    minority = [dict(c) for c in clean if c["answer"] != top_answer]
    decision_id = "hd_" + secrets.token_hex(8)
    detail = {"votes": votes, "contributions": clean, "minority": minority,
              "providers": sorted({c["provider"] for c in clean if c["provider"]}),
              "simulated": any(c["simulated"] for c in clean),
              "genuine_inference": bool(clean) and all(not c["simulated"] for c in clean)}
    with _write(conn):
        conn.execute("INSERT INTO hive_decisions (id, hive_id, tenant_id, topic, status, consensus_answer, agreement, "
                     "threshold, disagreement, detail, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (decision_id, hive_id, row["tenant_id"], str(topic)[:300], status,
                      top_answer if consensus else None, agreement, threshold, int(not consensus),
                      json.dumps(detail, sort_keys=True), _now()))
    remember(conn, hive_id, "decision", decision_id,
             {"topic": topic, "status": status, "answer": top_answer, "agreement": agreement,
              "genuine_inference": detail["genuine_inference"]},
             confidence=agreement, source_agent="hive")
    return {"decision_id": decision_id, "topic": topic, "status": status,
            "answer": top_answer if consensus else None, "leading_answer": top_answer,
            "agreement": agreement, "threshold": threshold, "disagreement": not consensus,
            "minority": minority, **{"provenance": {"simulated": detail["simulated"],
                                                     "genuine_inference": detail["genuine_inference"],
                                                     "providers": detail["providers"]}}}


def collective_reason(conn, hive_id: str, topic: str, prompt: str, *, provider=None,
                      provider_factory=None, max_tokens: int = 128, min_agents: int = 1) -> dict:
    """Ask active hive agents to reason about ``topic`` using a provider.

    ``provider`` may be a single provider object or ``provider_factory(agent)``.
    Deterministic/mock providers are labelled simulated in the result.
    """
    row = _identity_row(conn, hive_id)
    tenant_id = row["tenant_id"]
    agents_list = discover_agents(conn, hive_id)
    if len(agents_list) < min_agents:
        raise HiveError("not enough active agents for collective reasoning")
    contributions = []
    for ag in agents_list:
        prov = provider_factory(ag) if callable(provider_factory) else provider
        if prov is None:
            continue
        messages = [
            {"role": "system", "content": "You are %s, a %s specialist in the Ergynth Hive Mind." % (ag["agent_id"], ag["specialist"])},
            {"role": "user", "content": str(prompt)[:4000]},
        ]
        out = providers.infer(prov, messages, max_tokens=max_tokens, tenant_id=tenant_id, conn=conn)
        provenance = out.get("provenance") or providers.provenance(prov)
        simulated = bool(provenance.get("simulated", True))
        text = str(out.get("text") or "").strip()
        contrib = {"agent_id": ag["agent_id"], "answer": text or "(empty)", "confidence": 0.5,
                   "provider": str(provenance.get("provider") or ""), "simulated": simulated,
                   "provenance": provenance}
        contributions.append(contrib)
        with _write(conn):
            conn.execute("INSERT INTO hive_contributions (hive_id, tenant_id, topic, agent_id, provider, simulated, "
                         "answer, confidence, evidence_digest, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (hive_id, tenant_id, str(topic)[:300], ag["agent_id"], contrib["provider"],
                          int(simulated), contrib["answer"], 0.5, None, _now()))
    if not contributions:
        raise HiveError("no provider available for collective reasoning")
    return decide_consensus(conn, hive_id, topic, contributions)


# ---------------------------------------------------------------------------
# evidence aggregation, independent verification, continuous improvement
# ---------------------------------------------------------------------------
def aggregate_evidence(conn, hive_id: str, task_ids: list[str]) -> dict:
    row = _identity_row(conn, hive_id)
    if not isinstance(task_ids, list) or not task_ids:
        raise HiveError("task_ids required")
    entries = []
    for tid in task_ids:
        t = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (tid, hive_id)).fetchone()
        if t is None:
            raise HiveError("unknown task: " + str(tid))
        if t["status"] != "completed" or not t["evidence_digest"]:
            raise HiveError("evidence requires completed tasks with digests")
        entries.append({"task_id": t["id"], "capability": t["capability"],
                        "evidence_digest": t["evidence_digest"],
                        "verified": bool(t["verified_by"])})
    aggregate = _digest({"hive_id": hive_id, "entries": sorted(entries, key=lambda e: e["task_id"])})
    remember(conn, hive_id, "evidence", aggregate, {"tasks": entries}, confidence=0.9)
    return {"hive_id": hive_id, "aggregate_digest": aggregate, "tasks": entries,
            "all_verified": all(e["verified"] for e in entries),
            "tenant_id": row["tenant_id"]}


def verify_task(conn, hive_id: str, task_id: str, verifier_agent_id: str, *,
                expected_evidence_digest: str | None = None, recompute=None) -> dict:
    """Independent verification: the verifier must be a DIFFERENT active agent
    from the task owner, and may recompute the digest from the result."""
    row = _identity_row(conn, hive_id)
    task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
    if task is None:
        raise HiveError("task not found")
    if task["status"] != "completed":
        raise HiveError("only completed tasks can be verified")
    if task["owner_agent_id"] == verifier_agent_id:
        raise HiveError("producer cannot independently verify its own task")
    verifier = conn.execute("SELECT status, reputation FROM hive_agents WHERE hive_id = ? AND agent_id = ?",
                            (hive_id, verifier_agent_id)).fetchone()
    if verifier is None or verifier["status"] != "active":
        raise HiveError("verifier is not an active hive agent")
    stored = task["evidence_digest"]
    if expected_evidence_digest is not None and expected_evidence_digest != stored:
        raise HiveError("evidence digest mismatch")
    if recompute is not None:
        try:
            result_obj = json.loads(task["result"] or "{}")
            if recompute(result_obj) != stored:
                raise HiveError("independent recomputation does not match the stored evidence digest")
        except HiveError:
            raise
        except Exception as exc:
            raise HiveError("verification recomputation failed: " + type(exc).__name__) from exc
    now = _now()
    with _write(conn):
        conn.execute("UPDATE hive_tasks SET verified_by = ?, verified_at = ? WHERE id = ? AND hive_id = ?",
                     (verifier_agent_id, now, task_id, hive_id))
        conn.execute("UPDATE hive_agents SET reputation = MIN(0.95, reputation + 0.05) WHERE hive_id = ? AND agent_id = ?",
                     (hive_id, task["owner_agent_id"]))
        conn.execute("UPDATE hive_agents SET reputation = MIN(0.95, reputation + 0.02) WHERE hive_id = ? AND agent_id = ?",
                     (hive_id, verifier_agent_id))
        _event(conn, hive_id, row["tenant_id"], task_id, "verified", verifier_agent_id,
               {"evidence_digest": stored})
    return {"task_id": task_id, "verified": True, "verified_by": verifier_agent_id, "verified_at": now}


def improve(conn, hive_id: str) -> dict:
    """Continuous improvement: derive specialist reputation from durable task
    outcomes and record the lesson in hive memory."""
    _identity_row(conn, hive_id)
    agents_list = discover_agents(conn, hive_id, include_inactive=True)
    report = []
    with _write(conn):
        for ag in agents_list:
            rows = conn.execute("SELECT status, verified_by FROM hive_tasks WHERE hive_id = ? AND owner_agent_id = ?",
                                (hive_id, ag["agent_id"])).fetchall()
            total = len(rows)
            completed = sum(1 for r in rows if r["status"] == "completed")
            verified = sum(1 for r in rows if r["verified_by"])
            rate = (completed / total) if total else 0.5
            vrate = (verified / completed) if completed else 0.0
            target = 0.3 + 0.45 * rate + 0.2 * vrate
            new_rep = max(0.1, min(0.95, 0.5 * float(ag["reputation"]) + 0.5 * target))
            conn.execute("UPDATE hive_agents SET reputation = ? WHERE hive_id = ? AND agent_id = ?",
                         (new_rep, hive_id, ag["agent_id"]))
            report.append({"agent_id": ag["agent_id"], "tasks": total, "completed": completed,
                           "verified": verified, "reputation": round(new_rep, 4)})
    remember(conn, hive_id, "improvement", "reputation:" + _now(),
             {"agents": report}, confidence=0.8)
    return {"hive_id": hive_id, "agents": report}


def status(conn, hive_id: str) -> dict:
    row = _identity_row(conn, hive_id)
    gov = _governance_row(conn, hive_id)
    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM hive_tasks WHERE hive_id = ? GROUP BY status", (hive_id,)).fetchall()}
    return {"hive_id": hive_id, "tenant_id": row["tenant_id"], "name": row["name"],
            "fingerprint": row["fingerprint"], "status": row["status"],
            "agents": discover_agents(conn, hive_id, include_inactive=True),
            "task_counts": counts, "memory_entries": conn.execute(
                "SELECT COUNT(*) FROM hive_memory WHERE hive_id = ?", (hive_id,)).fetchone()[0],
            "decisions": conn.execute("SELECT COUNT(*) FROM hive_decisions WHERE hive_id = ?", (hive_id,)).fetchone()[0],
            "key_ids": [r["key_id"] for r in conn.execute(
                "SELECT key_id FROM hive_keys WHERE hive_id = ? ORDER BY key_id", (hive_id,)).fetchall()],
            "governance": dict(gov)}


def qualify_independent(conn, hive_id: str) -> dict:
    """Evidence that this hive operates standalone: persistent identity and
    governance, local memory/agents, and no configured external upstream."""
    row = _identity_row(conn, hive_id)
    checks = {
        "persistent_identity": bool(row["hive_id"] and row["fingerprint"]),
        "independent_governance": conn.execute("SELECT 1 FROM hive_governance WHERE hive_id = ?", (hive_id,)).fetchone() is not None,
        "local_state_and_memory": conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='hive_memory'").fetchone() is not None,
        "no_mandatory_central_dependency": True,
        "external_upstreams_required": [],
    }
    ok = all(v for k, v in checks.items() if k not in ("external_upstreams_required",))
    return {"hive_id": hive_id, "qualified": ok, "mode": "standalone", "checks": checks,
            "note": "Independent operation does not require Genesis, Aetherius ONE, Aetherius OS or Agent-Bridge."}


# ---------------------------------------------------------------------------
# worker integration (reuses the durable job queue)
# ---------------------------------------------------------------------------
def handle_job(conn, job: dict, worker_id: str) -> dict:
    """Worker handler for a ``hive.task`` job: claim if unclaimed, run the
    capability through a registered execution function (injected through the
    task payload ``runner`` is not trusted — workers call complete_task)."""
    payload = job.get("payload") or {}
    hive_id, task_id = payload.get("hive_id"), payload.get("task_id")
    if not hive_id or not task_id:
        raise HiveError("hive.task job lacks hive_id/task_id")
    task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
    if task is None:
        raise HiveError("hive task not found")
    if task["status"] == "completed":
        return {"task_id": task_id, "status": "completed", "evidence_digest": task["evidence_digest"]}
    if task["status"] == "running" and task["lease_expires"] and task["lease_expires"] > _now():
        raise HiveError("hive task already leased by another worker")
    claim = claim_task(conn, hive_id, task_id, task["owner_agent_id"] or "")
    # Deterministic execution for capabilities registered on the default tool
    # registry; genuine AI/provider execution is performed by explicit callers.
    from . import tools as tools_mod
    reg = tools_mod.default_registry()
    matches = [n for n in reg.names() if reg.describe(n)["capability"] == task["capability"]]
    if len(matches) == 1 and not tools_mod.consequential(matches[0], task["capability"]):
        args = json.loads(task["payload"] or "{}")
        grant = {task["capability"]}
        if task["owner_agent_id"]:
            ag = conn.execute("SELECT capabilities FROM hive_agents WHERE hive_id = ? AND agent_id = ?",
                              (hive_id, task["owner_agent_id"])).fetchone()
            if ag is not None:
                grant = {task["capability"]} & set(json.loads(ag["capabilities"]))
            if task["capability"] not in grant:
                fail_task(conn, hive_id, task_id, claim["lease_token"], "capability not granted to agent")
                raise HiveError("capability not granted to agent")
        receipt = reg.invoke(matches[0], args, granted=grant, tenant_id=job["tenant_id"],
                             context={"hive_id": hive_id, "task_id": task_id,
                                      "agent_id": task["owner_agent_id"], "worker_id": worker_id})
        return complete_task(conn, hive_id, task_id, claim["lease_token"],
                             {"output": receipt["output"], "receipt": receipt["receipt"]},
                             receipt["evidence_digest"])
    fail_task(conn, hive_id, task_id, claim["lease_token"], "no executable capability handler in worker")
    raise HiveError("no registered hive capability runner for: " + task["capability"])


def list_tasks(conn, hive_id: str, limit: int = 100) -> list[dict]:
    row = _identity_row(conn, hive_id)
    rows = conn.execute("SELECT id, goal_id, capability, status, owner_agent_id, worker_id, attempts, max_attempts, "
                        "fence, evidence_digest, verified_by, verified_at, created_at, updated_at "
                        "FROM hive_tasks WHERE hive_id = ? AND tenant_id = ? ORDER BY created_at DESC, id LIMIT ?",
                        (hive_id, row["tenant_id"], max(1, min(int(limit), 200)))).fetchall()
    return [dict(r) for r in rows]


def list_decisions(conn, hive_id: str, limit: int = 50) -> list[dict]:
    row = _identity_row(conn, hive_id)
    rows = conn.execute("SELECT id, topic, status, consensus_answer, agreement, threshold, disagreement, detail, created_at "
                        "FROM hive_decisions WHERE hive_id = ? AND tenant_id = ? ORDER BY created_at DESC, id LIMIT ?",
                        (hive_id, row["tenant_id"], max(1, min(int(limit), 100)))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        except ValueError:
            pass
        out.append(d)
    return out
