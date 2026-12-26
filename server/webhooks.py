"""Inbound webhook verification and durable delivery records (POL-WP-014a).

Hardened per POL-F062…F065:
* the signature format (64 hex chars) is validated **before** any comparison
  so a malformed value can never raise from ``hmac.compare_digest`` (F063);
* a verified delivery is written to ``webhook_deliveries`` in the same
  statement that claims the replay slot, with a stable ``event_id`` and a
  processing ``status`` — downstream processing is tracked durably (F062/F065);
* old delivery rows can be purged (``purge_older_than``) so the replay table
  has a defined retention (F064).

Secrets: HMAC verification needs the **original secret**, so a webhook secret
must be stored encrypted / in a secrets manager (never password-style hashed).
That secret store is not implemented yet (registered as POL-WP-014a3); the
caller passes the secret in here.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import time

TOLERANCE_SECONDS = 300
HEADER_TS = "X-Polsia-Timestamp"
HEADER_SIG = "X-Polsia-Signature"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
RETENTION_DAYS = 30


def sign(secret: str, raw_body: bytes, timestamp) -> str:
    message = (str(timestamp) + ".").encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _header(headers: dict, name: str):
    if not isinstance(headers, dict):
        return None
    return headers.get(name) or headers.get(name.lower())


def verify(conn, tenant_id: str, secret: str, raw_body: bytes, headers: dict, now: float | None = None,
           tolerance: float = TOLERANCE_SECONDS):
    """Return ``(ok, code, message, event_id)``.

    On success the delivery is durably recorded with status ``received`` and a
    stable ``event_id`` (hex of the signature). A second delivery with the same
    signature is refused as ``replay``.
    """
    now = time.time() if now is None else now
    ts = _header(headers, HEADER_TS)
    sig = _header(headers, HEADER_SIG)
    if not ts or not sig:
        return False, "missing_headers", "Timestamp and signature headers are required", None
    try:
        ts_int = int(str(ts).strip())
    except (TypeError, ValueError):
        return False, "invalid_timestamp", "Timestamp must be integer unix seconds", None
    if abs(now - ts_int) > tolerance:
        return False, "stale_timestamp", "Timestamp is outside the allowed window", None
    sig_text = str(sig).strip().lower()
    if not HEX64.match(sig_text):          # F063: never pass junk to compare_digest
        return False, "invalid_signature", "Signature must be 64 hex characters", None
    if not isinstance(raw_body, (bytes, bytearray)):
        return False, "invalid_body", "Raw body bytes are required", None
    expected = sign(secret, bytes(raw_body), ts_int)
    if not hmac.compare_digest(expected, sig_text):
        return False, "invalid_signature", "Signature does not match the payload", None
    event_id = "evt_" + expected[:24]
    try:
        event_type = ""
        try:
            parsed = json.loads(bytes(raw_body).decode("utf-8"))
            if isinstance(parsed, dict):
                event_type = str(parsed.get("event") or parsed.get("type") or "")[:120]
        except Exception:
            pass
        conn.execute(
            "INSERT INTO webhook_deliveries (tenant_id, event_id, signature, event_type, payload, status, received_at) "
            "VALUES (?, ?, ?, ?, ?, 'received', ?)",
            (tenant_id, event_id, expected, event_type, bytes(raw_body).decode("utf-8", "replace")[:20000],
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now))))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if "UNIQUE" in str(exc).upper() or "PRIMARY" in str(exc).upper():
            return False, "replay", "This delivery has already been processed", None
        raise
    return True, "ok", "Signature valid; event accepted", event_id


def pending(conn, tenant_id: str, limit: int = 50):
    """Verified deliveries still awaiting processing (durable processing state, F065)."""
    rows = conn.execute(
        "SELECT event_id, signature, event_type, payload, received_at FROM webhook_deliveries "
        "WHERE tenant_id = ? AND status = 'received' ORDER BY received_at, event_id LIMIT ?",
        (tenant_id, int(limit))).fetchall()
    return [dict(r) for r in rows]


def mark_processed(conn, tenant_id: str, signature: str, status: str = "processed") -> bool:
    if status not in ("processed", "failed"):
        raise ValueError("status must be processed or failed")
    cur = conn.execute(
        "UPDATE webhook_deliveries SET status = ?, processed_at = ? WHERE tenant_id = ? AND signature = ?",
        (status, time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), tenant_id, signature))
    conn.commit()
    return cur.rowcount == 1


def purge_older_than(conn, days: int = RETENTION_DAYS) -> int:
    """Delete delivery records older than ``days`` (replay window retention, F064)."""
    days = max(1, int(days))
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * 86400))
    cur = conn.execute("DELETE FROM webhook_deliveries WHERE received_at < ?", (cutoff,))
    conn.commit()
    return cur.rowcount
