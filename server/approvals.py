"""Approval centre (WP-078 slice): risk-classified approvals bound to the exact
action payload digest, with delegation, expiry, revocation and audit trail.

Consequential actions (payments, external messages, deletions, role changes)
must be approved before execution and re-checked at execution time; approval
of one payload digest never authorises a different payload.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

HIGH_RISK = ("payment", "transfer", "purchase", "publish", "delete", "role", "credential", "deploy")
DEFAULT_TTL_SECONDS = 3600


class ApprovalError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _ts(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def classify(action: str) -> str:
    a = (action or "").lower()
    if any(k in a for k in HIGH_RISK):
        return "high"
    return "low"


def payload_digest(payload) -> str:
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def request(conn, tenant_id: str, action: str, payload, requester: str, ttl_seconds: int = DEFAULT_TTL_SECONDS,
            reason: str = "") -> dict:
    if not action or not isinstance(action, str) or len(action) > 120:
        raise ApprovalError("action required (max 120 chars)")
    if not requester or not isinstance(requester, str):
        raise ApprovalError("requester required")
    if not isinstance(ttl_seconds, int) or not (60 <= ttl_seconds <= 7 * 86400):
        raise ApprovalError("ttl_seconds must be between 60 and 604800")
    now = _now()
    aid = "ap_" + secrets.token_hex(8)
    conn.execute("INSERT INTO approvals (id, tenant_id, action, payload_digest, risk, requester, status, expires_at, reason, created_at, updated_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?)",
                 (aid, tenant_id, action.strip(), payload_digest(payload), classify(action), requester,
                  _ts(now + timedelta(seconds=ttl_seconds)), str(reason)[:500], _ts(now), _ts(now)))
    conn.commit()
    return {"id": aid, "risk": classify(action), "status": "pending", "payload_digest": payload_digest(payload),
            "expires_at": _ts(now + timedelta(seconds=ttl_seconds))}


def _expire(conn, row, now: datetime):
    if row["status"] == "pending" and row["expires_at"] <= _ts(now):
        conn.execute("UPDATE approvals SET status = 'expired', updated_at = ? WHERE id = ?", (_ts(now), row["id"]))
        conn.commit()
        return "expired"
    return row["status"]


def decide(conn, tenant_id: str, approval_id: str, approver: str, approve: bool, reason: str = "",
           delegation: str = "") -> dict:
    now = _now()
    row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?", (approval_id, tenant_id)).fetchone()
    if row is None:
        raise ApprovalError("approval not found")
    status = _expire(conn, row, now)
    if status != "pending":
        raise ApprovalError("approval is not pending (status=%s)" % status)
    if approver == row["requester"] and row["risk"] == "high":
        raise ApprovalError("requester cannot self-approve a high-risk action")   # separation of duties
    status = "approved" if approve else "rejected"
    conn.execute("UPDATE approvals SET status = ?, approver = ?, decided_at = ?, delegation = ?, reason = ?, updated_at = ? WHERE id = ? AND tenant_id = ? AND status = 'pending'",
                 (status, approver, _ts(now), str(delegation)[:120], str(reason)[:500], _ts(now), approval_id, tenant_id))
    conn.commit()
    return {"id": approval_id, "status": status, "approver": approver}


def revoke(conn, tenant_id: str, approval_id: str, actor: str, reason: str = "") -> dict:
    now = _ts(_now())
    cur = conn.execute("UPDATE approvals SET status = 'revoked', approver = COALESCE(approver, ?), reason = ?, updated_at = ? "
                       "WHERE id = ? AND tenant_id = ? AND status IN ('pending','approved')",
                       (actor, str(reason)[:500], now, approval_id, tenant_id))
    conn.commit()
    if cur.rowcount != 1:
        raise ApprovalError("approval cannot be revoked (missing or already terminal)")
    return {"id": approval_id, "status": "revoked"}


def get(conn, tenant_id: str, approval_id: str) -> dict:
    row = conn.execute("SELECT * FROM approvals WHERE id = ? AND tenant_id = ?", (approval_id, tenant_id)).fetchone()
    if row is None:
        raise ApprovalError("approval not found")
    status = _expire(conn, row, _now())
    return {k: row[k] for k in ("id", "tenant_id", "action", "payload_digest", "risk", "requester", "approver",
                                "decided_at", "expires_at", "delegation", "reason", "created_at")} | {"status": status}


def list_pending(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, action, risk, requester, expires_at, created_at FROM approvals "
                        "WHERE tenant_id = ? AND status = 'pending' ORDER BY created_at", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def check(conn, tenant_id: str, approval_id: str, action: str, payload) -> bool:
    """True only if this approval is approved, unexpired, and bound to exactly
    this action and payload digest (prevents approval replay on other actions)."""
    try:
        a = get(conn, tenant_id, approval_id)
    except ApprovalError:
        return False
    return (a["status"] == "approved" and a["action"] == action.strip()
            and a["payload_digest"] == payload_digest(payload))
