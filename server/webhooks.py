"""Inbound webhook verification (POL-WP-014a). Standard library only.

Signature scheme
----------------
``X-Polsia-Timestamp`` = unix seconds; ``X-Polsia-Signature`` = hex
HMAC-SHA256(secret, "<timestamp>." + raw_body). The signature covers the raw
request bytes exactly as received (never a re-serialised object) and the
timestamp (so a captured body cannot be re-dated).

Checks, in order: headers present → integer timestamp inside ±TOLERANCE →
constant-time HMAC comparison (``hmac.compare_digest``) → replay protection
(``webhook_events`` primary key on (tenant_id, signature)). Only then is the
event recorded — a rejected delivery leaves no row, so a later *valid*
delivery of the same signature is still possible, while a replayed valid one
is refused as ``replay``.
"""
from __future__ import annotations

import hashlib
import hmac
import time

TOLERANCE_SECONDS = 300
HEADER_TS = "X-Polsia-Timestamp"
HEADER_SIG = "X-Polsia-Signature"


def sign(secret: str, raw_body: bytes, timestamp) -> str:
    message = (str(timestamp) + ".").encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify(conn, tenant_id: str, secret: str, raw_body: bytes, headers: dict, now: float | None = None,
           tolerance: float = TOLERANCE_SECONDS) -> tuple[bool, str, str]:
    """Return (ok, code, message). ``headers`` is a case-sensitive dict as sent."""
    now = time.time() if now is None else now
    ts = headers.get(HEADER_TS) or headers.get(HEADER_TS.lower())
    sig = headers.get(HEADER_SIG) or headers.get(HEADER_SIG.lower())
    if not ts or not sig:
        return False, "missing_headers", "Timestamp and signature headers are required"
    try:
        ts_int = int(str(ts).strip())
    except ValueError:
        return False, "invalid_timestamp", "Timestamp must be integer unix seconds"
    if abs(now - ts_int) > tolerance:
        return False, "stale_timestamp", "Timestamp is outside the allowed window"
    if not isinstance(raw_body, (bytes, bytearray)):
        return False, "invalid_body", "Raw body bytes are required"
    expected = sign(secret, bytes(raw_body), ts_int)
    if not hmac.compare_digest(expected, str(sig).strip().lower()):
        return False, "invalid_signature", "Signature does not match the payload"
    try:
        conn.execute("INSERT INTO webhook_events (tenant_id, signature) VALUES (?, ?)", (tenant_id, expected))
        conn.commit()
    except Exception as exc:  # unique violation = replay
        conn.rollback()
        if "UNIQUE" in str(exc).upper() or "PRIMARY" in str(exc).upper():
            return False, "replay", "This delivery has already been processed"
        raise
    return True, "ok", "Signature valid; event accepted"
