"""Approval centre (WP-078a/078b): risk-classified single-use approvals bound to
the exact action + payload digest, with delegation, expiry, revocation, tenant
and requester binding, durable execution intents, reconciliation, events,
notifications and escalation.

Consequential actions (payments, external messages, deletions, role changes)
must be approved before execution and re-checked at execution time; approval
of one payload digest never authorises a different payload, another action or
another tenant. Consumption is atomic and single-use: concurrent callers race
in one SQLite writer transaction and exactly one can win.
"""
from __future__ import annotations

import hashlib
import json
import math
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

HIGH_RISK = ("payment", "transfer", "purchase", "publish", "delete", "role", "credential", "deploy", "finance.journal", "invoice")
DEFAULT_TTL_SECONDS = 3600
DEFAULT_ESCALATION_SECONDS = 900
_RISK_ORDER = {"low": 0, "high": 1}


class ApprovalError(ValueError):
    pass


class ApprovalExecutionError(ApprovalError):
    """An external execution failed after the approval was durably consumed."""

    def __init__(self, message: str, execution_id: str = "", uncertain: bool = True):
        super().__init__(message)
        self.execution_id = execution_id
        self.uncertain = uncertain


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _ts_now() -> str:
    return _ts(_now())


def classify(action: str) -> str:
    a = (action or "").lower()
    if any(k in a for k in HIGH_RISK):
        return "high"
    return "low"


def _validate_json(value, depth=0):
    # Reject coerced dictionary keys, tuple/list aliases, nonfinite numbers,
    # arbitrary object subclasses and pathological nesting before hashing.
    if depth > 64:
        raise ApprovalError("payload nesting exceeds 64 levels")
    kind = type(value)
    if kind is dict:
        if any(type(k) is not str for k in value):
            raise ApprovalError("payload keys must be strings")
        for child in value.values():
            _validate_json(child, depth + 1)
    elif kind is list:
        for child in value:
            _validate_json(child, depth + 1)
    elif kind is float:
        if not math.isfinite(value):
            raise ApprovalError("payload numbers must be finite")
    elif kind not in (str, int, bool, type(None)):
        raise ApprovalError("payload must contain only JSON values")


def _canonical(payload) -> str:
    try:
        _validate_json(payload)
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except ApprovalError:
        raise
    except (TypeError, ValueError, RecursionError) as exc:
        raise ApprovalError("payload must be JSON-serialisable") from exc


def _digest_canonical(canonical: str) -> str:
    return "sha256:" + hashlib.sha256(canonical.encode("utf8")).hexdigest()


def payload_digest(payload) -> str:
    return _digest_canonical(_canonical(payload))


def _unique_json_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ApprovalError("stored payload contains duplicate JSON keys")
        result[key] = value
    return result


def _stored_binding(row):
    """Verify persisted payload evidence, including legacy placeholders."""
    raw = row["payload_json"]
    if not isinstance(raw, str) or not raw or len(raw) > 100_000:
        raise ApprovalError("approval payload evidence is missing or invalid; request a new approval")
    try:
        stored = json.loads(raw, object_pairs_hook=_unique_json_pairs)
        canonical = _canonical(stored)
    except (TypeError, ValueError, RecursionError) as exc:
        raise ApprovalError("approval payload evidence is missing or invalid; request a new approval") from exc
    if _digest_canonical(canonical) != row["payload_digest"]:
        raise ApprovalError("approval payload evidence does not match its digest; request a new approval")
    return stored


def _unexpired(expires_at, now):
    if not isinstance(expires_at, str):
        return False
    # Current rows use microseconds; old second-precision UTC rows remain
    # readable. Malformed/ambiguous timestamps fail closed.
    for fmt in ("%Y-%m-%dT%H:%M:%S.%fZ", "%Y-%m-%dT%H:%M:%SZ"):
        try:
            return datetime.strptime(expires_at, fmt).replace(tzinfo=timezone.utc) > now
        except ValueError:
            continue
    return False


@contextmanager
def _write(conn):
    owns = not conn.in_transaction
    if owns:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield owns
        if owns:
            conn.commit()
    except BaseException:
        if owns:
            conn.rollback()
        raise


def _audit(conn, tenant_id: str, approval_id: str, event: str, actor: str | None = None, detail=None):
    conn.execute("INSERT INTO approval_events (tenant_id, approval_id, at, event, actor, detail) VALUES (?, ?, ?, ?, ?, ?)",
                 (tenant_id, approval_id, _ts_now(), event, actor,
                  json.dumps(detail, sort_keys=True) if detail is not None else None))


def _notify(conn, tenant_id: str, subject_type: str, subject_id: str, kind: str, recipient: str, message: str):
    conn.execute("INSERT INTO notifications (id, tenant_id, subject_type, subject_id, kind, recipient, message, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 ("nt_" + secrets.token_hex(8), tenant_id, subject_type, subject_id, kind, recipient, str(message)[:500], _ts_now()))


# ---------------------------------------------------------------------------
# delegation authority
# ---------------------------------------------------------------------------
def delegate_authority(conn, tenant_id: str, delegator: str, delegate: str, *,
                       action_prefix: str = "", max_risk: str = "low",
                       ttl_seconds: int = DEFAULT_TTL_SECONDS) -> dict:
    if not delegator or not isinstance(delegator, str) or not isinstance(delegate, str) or not delegate:
        raise ApprovalError("delegator and delegate are required")
    if delegator == delegate:
        raise ApprovalError("a principal cannot delegate authority to itself")
    if max_risk not in _RISK_ORDER:
        raise ApprovalError("max_risk must be low or high")
    if not isinstance(action_prefix, str) or len(action_prefix) > 120:
        raise ApprovalError("invalid action_prefix")
    if type(ttl_seconds) is not int or not (60 <= ttl_seconds <= 30 * 86400):
        raise ApprovalError("ttl_seconds must be between 60 and 2592000")
    did = "dl_" + secrets.token_hex(8)
    now = _now()
    with _write(conn):
        if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
            raise ApprovalError("unknown tenant")
        conn.execute("INSERT INTO approval_delegations (id, tenant_id, delegator, delegate, action_prefix, max_risk, expires_at, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (did, tenant_id, delegator, delegate, action_prefix, max_risk,
                      _ts(now + timedelta(seconds=ttl_seconds)), _ts(now)))
        _audit(conn, tenant_id, did, "delegation.created", delegator,
               {"delegate": delegate, "action_prefix": action_prefix, "max_risk": max_risk})
    return {"id": did, "tenant_id": tenant_id, "delegator": delegator, "delegate": delegate,
            "action_prefix": action_prefix, "max_risk": max_risk,
            "expires_at": _ts(now + timedelta(seconds=ttl_seconds)), "status": "active"}


def revoke_delegation(conn, tenant_id: str, delegation_id: str, actor: str, reason: str = "") -> dict:
    with _write(conn):
        cur = conn.execute("UPDATE approval_delegations SET revoked_at = ? WHERE id = ? AND tenant_id = ? AND revoked_at IS NULL",
                           (_ts_now(), delegation_id, tenant_id))
        if cur.rowcount != 1:
            raise ApprovalError("delegation not found or already revoked")
        _audit(conn, tenant_id, delegation_id, "delegation.revoked", actor, {"reason": reason})
    return {"id": delegation_id, "status": "revoked"}


def _validate_delegation(conn, tenant_id: str, approver: str, action: str, risk: str, delegation: str) -> str:
    if not delegation:
        return ""
    if not isinstance(delegation, str) or len(delegation) > 120:
        raise ApprovalError("invalid delegation reference")
    row = conn.execute("SELECT * FROM approval_delegations WHERE id = ? AND tenant_id = ?",
                       (delegation, tenant_id)).fetchone()
    if row is None:
        # Low-risk free-form delegation labels remain supported for compatibility;
        # high-risk delegation must reference a registered, active grant.
        if risk == "high" or delegation.startswith("dl_"):
            raise ApprovalError("this delegation requires a registered delegation grant")
        return delegation
    if row["revoked_at"]:
        raise ApprovalError("delegation has been revoked")
    if not _unexpired(row["expires_at"], _now()):
        raise ApprovalError("delegation has expired")
    if row["delegate"] != approver:
        raise ApprovalError("approver is not the registered delegate")
    if row["action_prefix"] and not (action or "").startswith(row["action_prefix"]):
        raise ApprovalError("delegation does not cover this action")
    if _RISK_ORDER.get(risk, 1) > _RISK_ORDER.get(row["max_risk"], 0):
        raise ApprovalError("delegation does not cover this risk level")
    return delegation


def _assert_request_authority(row):
    action, requester, risk = row["action"], row["requester"], row["risk"]
    if (not isinstance(action, str) or not action.strip()
            or not isinstance(requester, str) or not requester.strip()
            or risk != classify(action)):
        raise ApprovalError("approval action, requester or risk binding is invalid")


def _assert_decision_authority(conn, tenant_id, row):
    _assert_request_authority(row)
    approver = row["approver"]
    if (not isinstance(approver, str) or not approver.strip()
            or (row["risk"] == "high" and approver == row["requester"])):
        raise ApprovalError("approval decision authority is invalid")
    _validate_delegation(conn, tenant_id, approver, row["action"], row["risk"], row["delegation"] or "")


# ---------------------------------------------------------------------------
# request / decide / revoke / read
# ---------------------------------------------------------------------------
def request(conn, tenant_id: str, action: str, payload, requester: str, ttl_seconds: int = DEFAULT_TTL_SECONDS,
            reason: str = "") -> dict:
    if not isinstance(action, str) or not action.strip() or len(action) > 120:
        raise ApprovalError("action required (max 120 chars)")
    if not isinstance(requester, str) or not requester.strip():
        raise ApprovalError("requester required")
    if type(ttl_seconds) is not int or not (60 <= ttl_seconds <= 7 * 86400):
        raise ApprovalError("ttl_seconds must be between 60 and 604800")
    canonical = _canonical(payload)
    if len(canonical) > 100_000:
        raise ApprovalError("payload exceeds 100000 bytes")
    digest = _digest_canonical(canonical)
    now = _now()
    aid = "ap_" + secrets.token_hex(8)
    risk = classify(action)
    expires_at = _ts(now + timedelta(seconds=ttl_seconds))
    with _write(conn):
        conn.execute("INSERT INTO approvals (id, tenant_id, action, payload_digest, payload_json, risk, requester, status, expires_at, reason, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
                     (aid, tenant_id, action.strip(), digest, canonical, risk, requester,
                      expires_at, str(reason)[:500], _ts(now), _ts(now)))
        _audit(conn, tenant_id, aid, "requested", requester, {"action": action.strip(), "risk": risk})
        _notify(conn, tenant_id, "approval", aid, "approval.requested", "approver-queue",
                "%s approval requested for %s" % (risk, action.strip()))
    return {"id": aid, "risk": risk, "status": "pending", "payload_digest": digest,
            "expires_at": expires_at, "requester": requester, "action": action.strip()}


def _expire(conn, row, now: datetime):
    # The caller's transaction owns commit/rollback. In particular, a read
    # that notices expiry must never commit unrelated caller writes.
    if row["status"] in ("pending", "approved") and not _unexpired(row["expires_at"], now):
        cur = conn.execute("UPDATE approvals SET status = 'expired', updated_at = ? WHERE id = ? AND tenant_id = ? AND status = ?",
                           (_ts(now), row["id"], row["tenant_id"], row["status"]))
        if cur.rowcount == 1:
            _audit(conn, row["tenant_id"], row["id"], "expired", None, None)
            _notify(conn, row["tenant_id"], "approval", row["id"], "approval.expired", row["requester"],
                    "Approval %s expired" % row["id"])
            return "expired"
        fresh = conn.execute("SELECT status FROM approvals WHERE id=? AND tenant_id=?",
                             (row["id"], row["tenant_id"])).fetchone()
        return fresh["status"] if fresh else "missing"
    return row["status"]


def decide(conn, tenant_id: str, approval_id: str, approver: str, approve: bool, reason: str = "",
           delegation: str = "") -> dict:
    if type(approve) is not bool:
        raise ApprovalError("approve must be true or false")
    outcome = None
    pending_error = None
    with _write(conn):
        now = _now()
        row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?", (approval_id, tenant_id)).fetchone()
        if row is None:
            raise ApprovalError("approval not found")
        if row["status"] in ("pending", "approved") and not _unexpired(row["expires_at"], now):
            # Persist the expiry transition even though the decision fails.
            _expire(conn, row, now)
            pending_error = "approval is not pending (status=expired)"
        else:
            status = row["status"]
            if status != "pending":
                pending_error = "approval is not pending (status=%s)" % status
            else:
                if not isinstance(approver, str) or not approver.strip():
                    raise ApprovalError("approver required")
                if approver == row["requester"] and row["risk"] == "high":
                    raise ApprovalError("requester cannot self-approve a high-risk action")   # separation of duties
                delegation_label = _validate_delegation(conn, tenant_id, approver, row["action"], row["risk"], delegation or "")
                if approve:
                    _assert_request_authority(row)
                    _stored_binding(row)
                status = "approved" if approve else "rejected"
                cur = conn.execute("UPDATE approvals SET status = ?, approver = ?, decided_at = ?, delegation = ?, reason = ?, updated_at = ? "
                                   "WHERE id = ? AND tenant_id = ? AND status = 'pending'",
                                   (status, approver, _ts(now), delegation_label[:120], str(reason)[:500], _ts(now), approval_id, tenant_id))
                if cur.rowcount != 1:
                    raise ApprovalError("approval is no longer pending")
                _audit(conn, tenant_id, approval_id, status, approver,
                       {"delegation": delegation_label, "reason": str(reason)[:500]})
                _notify(conn, tenant_id, "approval", approval_id, "approval.%s" % status, row["requester"],
                        "Approval %s for %s was %s" % (approval_id, row["action"], status))
                outcome = {"id": approval_id, "status": status, "approver": approver}
    if pending_error is not None:
        raise ApprovalError(pending_error)
    return outcome

def revoke(conn, tenant_id: str, approval_id: str, actor: str, reason: str = "") -> dict:
    with _write(conn):
        now = _ts_now()
        row = conn.execute("SELECT requester, action FROM approvals WHERE id = ? AND tenant_id = ?",
                           (approval_id, tenant_id)).fetchone()
        cur = conn.execute("UPDATE approvals SET status = 'revoked', approver = COALESCE(approver, ?), reason = ?, updated_at = ? "
                           "WHERE id = ? AND tenant_id = ? AND status IN ('pending','approved')",
                           (actor, str(reason)[:500], now, approval_id, tenant_id))
        if cur.rowcount != 1:
            raise ApprovalError("approval cannot be revoked (missing or already terminal)")
        _audit(conn, tenant_id, approval_id, "revoked", actor, {"reason": str(reason)[:500]})
        if row is not None:
            _notify(conn, tenant_id, "approval", approval_id, "approval.revoked", row["requester"],
                    "Approval %s for %s was revoked" % (approval_id, row["action"]))
    return {"id": approval_id, "status": "revoked"}


def get(conn, tenant_id: str, approval_id: str) -> dict:
    row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?", (approval_id, tenant_id)).fetchone()
    if row is None:
        raise ApprovalError("approval not found")
    now = _now()
    if row["status"] in ("pending", "approved") and not _unexpired(row["expires_at"], now):
        with _write(conn):
            row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?",
                               (approval_id, tenant_id)).fetchone()
            if row is None:
                raise ApprovalError("approval not found")
            status = _expire(conn, row, _now())
    else:
        status = row["status"]
    out = {k: row[k] for k in ("id", "tenant_id", "action", "payload_digest", "risk", "requester", "approver",
                               "decided_at", "expires_at", "delegation", "reason", "created_at",
                               "consumed_at", "consumed_by", "execution_id", "escalation_level", "escalated_at")}
    out["status"] = status
    try:
        out["payload"] = _stored_binding(row)
        out["payload_binding_valid"] = True
    except ApprovalError:
        out["payload"] = None
        out["payload_binding_valid"] = False
    return out


def list_pending(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, action, risk, requester, expires_at, created_at, escalation_level FROM approvals "
                        "WHERE tenant_id = ? AND status = 'pending' ORDER BY created_at", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def list_approvals(conn, tenant_id: str, status: str | None = None, limit: int = 100) -> list[dict]:
    limit = max(1, min(int(limit), 200))
    if status:
        rows = conn.execute("SELECT * FROM approvals WHERE tenant_id = ? AND status = ? ORDER BY created_at DESC, id LIMIT ?",
                            (tenant_id, status, limit)).fetchall()
    else:
        rows = conn.execute("SELECT * FROM approvals WHERE tenant_id = ? ORDER BY created_at DESC, id LIMIT ?",
                            (tenant_id, limit)).fetchall()
    keys = ("id", "tenant_id", "action", "payload_digest", "risk", "requester", "status", "approver",
            "decided_at", "expires_at", "delegation", "reason", "created_at", "consumed_at", "consumed_by",
            "execution_id", "escalation_level", "escalated_at")
    return [{k: r[k] for k in keys} for r in rows]


def events(conn, tenant_id: str, approval_id: str) -> list[dict]:
    rows = conn.execute("SELECT at, event, actor, detail FROM approval_events WHERE tenant_id = ? AND approval_id = ? ORDER BY id",
                        (tenant_id, approval_id)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        except ValueError:
            pass
        out.append(d)
    return out


def notifications(conn, tenant_id: str, recipient: str | None = None, unread_only: bool = False) -> list[dict]:
    sql = "SELECT id, subject_type, subject_id, kind, recipient, message, created_at, read_at FROM notifications WHERE tenant_id = ?"
    params: list = [tenant_id]
    if recipient:
        sql += " AND recipient = ?"
        params.append(recipient)
    if unread_only:
        sql += " AND read_at IS NULL"
    sql += " ORDER BY created_at DESC, id LIMIT 200"
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def mark_notification_read(conn, tenant_id: str, notification_id: str) -> bool:
    with _write(conn):
        cur = conn.execute("UPDATE notifications SET read_at = ? WHERE id = ? AND tenant_id = ? AND read_at IS NULL",
                           (_ts_now(), notification_id, tenant_id))
    return cur.rowcount == 1


def escalate_pending(conn, tenant_id: str | None = None, older_than_seconds: float = DEFAULT_ESCALATION_SECONDS,
                     max_level: int = 3) -> int:
    """Escalate approvals left pending beyond the threshold; notify approvers."""
    cutoff = _ts(_now() - timedelta(seconds=float(older_than_seconds)))
    sql = ("SELECT id, tenant_id, action, escalation_level FROM approvals "
           "WHERE status = 'pending' AND created_at <= ? AND escalation_level < ?")
    params: list = [cutoff, int(max_level)]
    if tenant_id:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    with _write(conn):
        rows = conn.execute(sql, params).fetchall()
        now = _ts_now()
        for r in rows:
            level = int(r["escalation_level"]) + 1
            conn.execute("UPDATE approvals SET escalation_level = ?, escalated_at = ?, updated_at = ? WHERE id = ? AND status = 'pending'",
                         (level, now, now, r["id"]))
            _audit(conn, r["tenant_id"], r["id"], "escalated", None, {"level": level})
            _notify(conn, r["tenant_id"], "approval", r["id"], "approval.escalated", "approver-queue",
                    "Approval %s for %s escalated to level %d" % (r["id"], r["action"], level))
    return len(rows)


# ---------------------------------------------------------------------------
# binding check, atomic single-use consumption and durable execution
# ---------------------------------------------------------------------------
def check(conn, tenant_id: str, approval_id: str, action: str, payload) -> bool:
    """Advisory eligibility; consumption repeats the checks in a write transaction."""
    if not isinstance(action, str) or not action.strip():
        return False
    try:
        digest = payload_digest(payload)
        a = get(conn, tenant_id, approval_id)
        if not (a["status"] == "approved" and a["consumed_at"] is None
                and _unexpired(a["expires_at"], _now()) and a["action"] == action.strip()
                and a["payload_binding_valid"] and a["payload_digest"] == digest):
            return False
        _assert_decision_authority(conn, tenant_id, a)
    except ApprovalError:
        return False
    return True


def _consume_in_tx(conn, tenant_id: str, approval_id: str, action: str, payload, requester: str,
                   executor: str, execution_id: str = "") -> dict:
    """Atomic CAS consumption; caller MUST hold a BEGIN IMMEDIATE transaction."""
    if not conn.in_transaction:
        raise ApprovalError("consumption requires an active write transaction")
    if not isinstance(action, str) or not action.strip():
        raise ApprovalError("action required")
    if not requester or not isinstance(requester, str):
        raise ApprovalError("requester required")
    if not executor or not isinstance(executor, str):
        raise ApprovalError("executor required")
    now = _now()
    row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?",
                       (approval_id, tenant_id)).fetchone()
    if row is None:
        raise ApprovalError("approval not found")
    if row["status"] == "consumed" or row["consumed_at"] is not None:
        raise ApprovalError("approval has already been consumed")
    if not _unexpired(row["expires_at"], now):
        conn.execute("UPDATE approvals SET status = 'expired', updated_at = ? WHERE id = ? AND tenant_id = ? AND status IN ('pending','approved')",
                     (_ts(now), approval_id, tenant_id))
        _audit(conn, tenant_id, approval_id, "expired", requester, {"stage": "consume"})
        raise ApprovalError("approval has expired")
    if row["status"] == "revoked":
        raise ApprovalError("approval has been revoked")
    if row["status"] != "approved":
        raise ApprovalError("approval is not approved (status=%s)" % row["status"])
    if row["action"] != action.strip():
        raise ApprovalError("approval is bound to a different action")
    digest = payload_digest(payload)
    if row["payload_digest"] != digest:
        raise ApprovalError("approval is bound to a different payload")
    _stored_binding(row)
    _assert_decision_authority(conn, tenant_id, row)
    if row["requester"] != requester:
        raise ApprovalError("requester does not match the approval")
    # Single-use compare-and-set: only one concurrent writer can match status='approved'.
    cur = conn.execute(
        "UPDATE approvals SET status = 'consumed', consumed_at = ?, consumed_by = ?, execution_id = ?, updated_at = ? "
        "WHERE id = ? AND tenant_id = ? AND status = 'approved' AND consumed_at IS NULL AND expires_at > ?",
        (_ts(now), executor, execution_id or None, _ts(now), approval_id, tenant_id, _ts(now)))
    if cur.rowcount != 1:
        raise ApprovalError("approval could not be consumed atomically (already used or terminal)")
    _audit(conn, tenant_id, approval_id, "consumed", executor,
           {"requester": requester, "action": action.strip(), "execution_id": execution_id})
    out = {k: row[k] for k in ("id", "tenant_id", "action", "payload_digest", "risk", "requester", "approver")}
    out["consumed_at"] = _ts(now)
    out["consumed_by"] = executor
    return out


def consume(conn, tenant_id: str, approval_id: str, action: str, payload, requester: str,
            executor: str = "system",) -> dict:
    """Consume an approval exactly once (atomic, replay-safe)."""
    with _write(conn):
        return _consume_in_tx(conn, tenant_id, approval_id, action, payload, requester, executor)


def _provider_key(tenant_id: str, idempotency_key: str) -> str:
    return "ergxn_" + hashlib.sha256((tenant_id + "\x00" + idempotency_key).encode()).hexdigest()[:40]


def _execution_dict(row) -> dict:
    d = dict(row)
    try:
        d["result"] = json.loads(d.pop("result_json") or "null")
    except ValueError:
        d["result"] = None
    return d


def _require_external_boundary(conn, execution_id: str = ""):
    """External callbacks must run outside caller-owned SQLite transactions."""
    if conn.in_transaction:
        if execution_id:
            raise ApprovalExecutionError(
                "external callback left an active transaction; durable outcome requires reconciliation",
                execution_id=execution_id)
        raise ApprovalError("external execution requires an idle connection; use execute_in_tx only for local writes")


def _next_attempt(row):
    attempt = row["attempts"]
    if type(attempt) is not int or not 1 <= attempt < 2**63 - 1:
        raise ApprovalError("execution attempt generation is invalid or exhausted")
    return attempt + 1


def _stale_attempt(execution_id):
    return ApprovalExecutionError("execution attempt was fenced; outcome requires reconciliation",
                                  execution_id=execution_id)


def execute_external(conn, tenant_id: str, approval_id: str, action: str, payload, requester: str,
                     executor: str, idempotency_key: str, execute_fn) -> dict:
    """Execute an external/consequential action guarded by a single-use approval.

    External exactly-once execution is NOT claimed: the provider idempotency key
    is presented to the callee and a durable intent records the outcome. If the
    call crashes mid-flight the intent stays ``failed_unknown`` for
    reconciliation and may be retried with the same provider key.
    """
    _require_external_boundary(conn)
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise ApprovalError("idempotency_key required (max 200 chars)")
    if not callable(execute_fn):
        raise ApprovalError("execute_fn must be callable")
    digest = payload_digest(payload)
    provider_key = _provider_key(tenant_id, idempotency_key)
    with _write(conn):
        existing = conn.execute("SELECT * FROM approval_executions WHERE tenant_id = ? AND idempotency_key = ?",
                                (tenant_id, idempotency_key)).fetchone()
        if existing is not None:
            if (existing["approval_id"] != approval_id or existing["action"] != action.strip()
                    or existing["payload_digest"] != digest or existing["requester"] != requester):
                raise ApprovalError("idempotency key is already bound to a different approval execution")
            if existing["status"] == "succeeded":
                out = _execution_dict(existing)
                return {"duplicate": True, "execution": out, "result": out.get("result")}
            if existing["status"] == "running":
                raise ApprovalError("execution already in progress for idempotency key")
            if existing["status"] not in ("failed_unknown", "reconcile_required"):
                raise ApprovalError("execution intent is not retryable")
            attempt = _next_attempt(existing)
            if existing["provider_idempotency_key"] != provider_key:
                raise ApprovalError("stored provider idempotency key is not bound to this intent")
            conn.execute("UPDATE approval_executions SET status = 'running', attempts = ?, error = NULL, updated_at = ? "
                         "WHERE id = ? AND tenant_id = ?",
                         (attempt, _ts_now(), existing["id"], tenant_id))
            execution_id = existing["id"]
            _audit(conn, tenant_id, approval_id, "execution.retry_started", executor,
                   {"execution_id": execution_id, "attempt": attempt})
        else:
            attempt = 1
            execution_id = "ex_" + secrets.token_hex(10)
            consumed = _consume_in_tx(conn, tenant_id, approval_id, action, payload, requester, executor, execution_id)
            conn.execute(
                "INSERT INTO approval_executions (id, tenant_id, approval_id, action, payload_digest, requester, executor, "
                "idempotency_key, provider_idempotency_key, status, attempts, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running', 1, ?, ?)",
                (execution_id, tenant_id, approval_id, action.strip(), digest, requester, executor,
                 idempotency_key, provider_key, _ts_now(), _ts_now()))
            _audit(conn, tenant_id, approval_id, "execution.started", executor,
                   {"execution_id": execution_id, "idempotency_key": idempotency_key, "attempt": attempt})
    _require_external_boundary(conn, execution_id)
    try:
        result = execute_fn(provider_key)
    except Exception as exc:
        _require_external_boundary(conn, execution_id)
        msg = type(exc).__name__
        with _write(conn):
            cur = conn.execute("UPDATE approval_executions SET status = 'failed_unknown', error = ?, updated_at = ? "
                               "WHERE id = ? AND tenant_id = ? AND status = 'running' AND attempts = ?",
                               (msg, _ts_now(), execution_id, tenant_id, attempt))
            if cur.rowcount != 1:
                raise _stale_attempt(execution_id) from exc
            _audit(conn, tenant_id, approval_id, "execution.uncertain", executor,
                   {"execution_id": execution_id, "attempt": attempt, "error": msg})
            _notify(conn, tenant_id, "approval", approval_id, "approval.execution_uncertain", requester,
                    "Execution %s outcome is uncertain and requires reconciliation" % execution_id)
        raise ApprovalExecutionError("external execution outcome uncertain: " + msg, execution_id=execution_id) from exc
    _require_external_boundary(conn, execution_id)
    with _write(conn):
        try:
            result_json = json.dumps(result if result is not None else {}, sort_keys=True)
        except (TypeError, ValueError):
            result_json = json.dumps({"unserialisable": True})
        if len(result_json) > 200_000:
            result_json = json.dumps({"_truncated": True})
        cur = conn.execute("UPDATE approval_executions SET status = 'succeeded', result_json = ?, updated_at = ?, completed_at = ? "
                           "WHERE id = ? AND tenant_id = ? AND status = 'running' AND attempts = ?",
                           (result_json, _ts_now(), _ts_now(), execution_id, tenant_id, attempt))
        if cur.rowcount != 1:
            raise _stale_attempt(execution_id)
        _audit(conn, tenant_id, approval_id, "executed", executor,
               {"execution_id": execution_id, "provider_idempotency_key": provider_key, "attempt": attempt})
        _notify(conn, tenant_id, "approval", approval_id, "approval.executed", requester,
                "Approval %s executed as %s" % (approval_id, execution_id))
    return {"duplicate": False, "execution_id": execution_id, "provider_idempotency_key": provider_key,
            "result": result}


def execute_in_tx(conn, tenant_id: str, approval_id: str, action: str, payload, requester: str,
                  executor: str, idempotency_key: str, execute_fn) -> dict:
    """Transactional guarded execution for internal writes.

    The caller holds the write transaction; approval consumption, the action
    and the execution record commit together or roll back together. ``execute_fn``
    receives (conn, provider_idempotency_key) and MUST NOT commit or roll back.
    """
    if not conn.in_transaction:
        raise ApprovalError("execute_in_tx requires an active write transaction")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise ApprovalError("idempotency_key required")
    digest = payload_digest(payload)
    provider_key = _provider_key(tenant_id, idempotency_key)
    existing = conn.execute("SELECT * FROM approval_executions WHERE tenant_id = ? AND idempotency_key = ?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing is not None:
        if (existing["approval_id"] != approval_id or existing["action"] != action.strip()
                or existing["payload_digest"] != digest or existing["requester"] != requester):
            raise ApprovalError("idempotency key is already bound to a different approval execution")
        if existing["status"] == "succeeded":
            out = _execution_dict(existing)
            return {"duplicate": True, "execution": out, "result": out.get("result")}
        raise ApprovalError("execution intent is not succeeded (status=%s)" % existing["status"])
    execution_id = "ex_" + secrets.token_hex(10)
    _consume_in_tx(conn, tenant_id, approval_id, action, payload, requester, executor, execution_id)
    result = execute_fn(conn, provider_key)
    conn.execute(
        "INSERT INTO approval_executions (id, tenant_id, approval_id, action, payload_digest, requester, executor, "
        "idempotency_key, provider_idempotency_key, status, attempts, result_json, created_at, updated_at, completed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'succeeded', 1, ?, ?, ?, ?)",
        (execution_id, tenant_id, approval_id, action.strip(), digest, requester, executor,
         idempotency_key, provider_key, json.dumps(result if result is not None else {}, sort_keys=True),
         _ts_now(), _ts_now(), _ts_now()))
    _audit(conn, tenant_id, approval_id, "executed", executor,
           {"execution_id": execution_id, "provider_idempotency_key": provider_key})
    _notify(conn, tenant_id, "approval", approval_id, "approval.executed", requester,
            "Approval %s executed as %s" % (approval_id, execution_id))
    return {"duplicate": False, "execution_id": execution_id, "provider_idempotency_key": provider_key,
            "result": result}


def get_execution(conn, tenant_id: str, execution_id: str) -> dict:
    row = conn.execute("SELECT * FROM approval_executions WHERE id = ? AND tenant_id = ?",
                       (execution_id, tenant_id)).fetchone()
    if row is None:
        raise ApprovalError("execution not found")
    return _execution_dict(row)


def reconcile_executions(conn, older_than_seconds: float = 60.0, tenant_id: str | None = None) -> dict:
    """Move abandoned running intents to reconcile_required for explicit
    provider reconciliation; never silently re-executes or marks success."""
    cutoff = _ts(_now() - timedelta(seconds=float(older_than_seconds)))
    sql = "SELECT id, tenant_id, approval_id FROM approval_executions WHERE status = 'running' AND updated_at <= ?"
    params: list = [cutoff]
    if tenant_id:
        sql += " AND tenant_id = ?"
        params.append(tenant_id)
    with _write(conn):
        rows = conn.execute(sql, params).fetchall()
        for r in rows:
            conn.execute("UPDATE approval_executions SET status = 'reconcile_required', updated_at = ? WHERE id = ? AND status = 'running'",
                         (_ts_now(), r["id"]))
            _audit(conn, r["tenant_id"], r["approval_id"], "execution.reconcile_required", None,
                   {"execution_id": r["id"]})
        return {"marked": len(rows), "execution_ids": [r["id"] for r in rows]}


def resume_execution(conn, tenant_id: str, execution_id: str, execute_fn) -> dict:
    """Retry an uncertain/reconcile_required intent with its SAME provider
    idempotency key, then finalise only the newly claimed attempt."""
    _require_external_boundary(conn)
    if not callable(execute_fn):
        raise ApprovalError("execute_fn must be callable")
    with _write(conn):
        row = conn.execute("SELECT * FROM approval_executions WHERE id = ? AND tenant_id = ?",
                           (execution_id, tenant_id)).fetchone()
        if row is None:
            raise ApprovalError("execution not found")
        if row["status"] == "succeeded":
            out = _execution_dict(row)
            return {"duplicate": True, "execution": out, "result": out.get("result")}
        if row["status"] == "running":
            raise ApprovalError("execution is still marked running; reconcile it first")
        if row["status"] not in ("failed_unknown", "reconcile_required"):
            raise ApprovalError("execution intent is not retryable")
        attempt = _next_attempt(row)
        provider_key = _provider_key(tenant_id, row["idempotency_key"])
        if row["provider_idempotency_key"] != provider_key:
            raise ApprovalError("stored provider idempotency key is not bound to this intent")
        conn.execute("UPDATE approval_executions SET status = 'running', attempts = ?, error = NULL, updated_at = ? "
                     "WHERE id = ? AND tenant_id = ?", (attempt, _ts_now(), execution_id, tenant_id))
        approval_id = row["approval_id"]
        _audit(conn, tenant_id, approval_id, "execution.retry_started", None,
               {"execution_id": execution_id, "attempt": attempt})
    _require_external_boundary(conn, execution_id)
    try:
        result = execute_fn(provider_key)
    except Exception as exc:
        _require_external_boundary(conn, execution_id)
        msg = type(exc).__name__
        with _write(conn):
            cur = conn.execute("UPDATE approval_executions SET status = 'failed_unknown', error = ?, updated_at = ? "
                               "WHERE id = ? AND tenant_id = ? AND status = 'running' AND attempts = ?",
                               (msg, _ts_now(), execution_id, tenant_id, attempt))
            if cur.rowcount != 1:
                raise _stale_attempt(execution_id) from exc
            _audit(conn, tenant_id, approval_id, "execution.uncertain", None,
                   {"execution_id": execution_id, "retry": True, "attempt": attempt, "error": msg})
        raise ApprovalExecutionError("resumed execution outcome uncertain: " + msg, execution_id=execution_id) from exc
    _require_external_boundary(conn, execution_id)
    with _write(conn):
        cur = conn.execute("UPDATE approval_executions SET status = 'succeeded', result_json = ?, updated_at = ?, completed_at = ? "
                           "WHERE id = ? AND tenant_id = ? AND status = 'running' AND attempts = ?",
                           (json.dumps(result if result is not None else {}, sort_keys=True), _ts_now(), _ts_now(),
                            execution_id, tenant_id, attempt))
        if cur.rowcount != 1:
            raise _stale_attempt(execution_id)
        _audit(conn, tenant_id, approval_id, "execution.reconciled", None,
               {"execution_id": execution_id, "attempt": attempt})
    return {"duplicate": False, "execution_id": execution_id, "provider_idempotency_key": provider_key, "result": result}
