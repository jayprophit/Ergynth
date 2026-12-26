"""Passwords, sessions and identity primitives (POL-WP-006, POL-F002/009/015).

- PBKDF2-HMAC-SHA256, 600,000 iterations (OWASP 2023+ guidance), per-user salt;
  the stored string embeds the iteration count so older hashes still verify.
- Session tokens are 256-bit random secrets handed to the client once; the
  database stores only their SHA-256 digest (POL-F002), so a leaked database
  does not yield usable sessions.
- Expiry, revocation, rotation (``rotate_session``) and cleanup are explicit.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

ITERATIONS = 600_000
SESSION_DAYS = 30
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
MIN_PASSWORD = 10
MAX_PASSWORD = 1024


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, ITERATIONS)
    return "pbkdf2_sha256$%d$%s$%s" % (ITERATIONS, salt.hex(), dk.hex())


def verify_password(password: str, stored: str) -> tuple[bool, bool]:
    """Return (ok, needs_rehash) — rehash when the stored work factor is old."""
    try:
        algo, iters, salt_hex, dk_hex = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False, False
        rounds = int(iters)
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), rounds)
        ok = secrets.compare_digest(dk.hex(), dk_hex)
        return ok, ok and rounds < ITERATIONS
    except Exception:
        return False, False


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_id(prefix: str) -> str:
    return prefix + "_" + secrets.token_hex(8)


def new_session(conn: sqlite3.Connection, user_id: str) -> str:
    """Create a session; returns the raw token (only its digest is stored)."""
    token = secrets.token_urlsafe(32)
    expires = (datetime.now(timezone.utc) + timedelta(days=SESSION_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("INSERT INTO sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                 (token_digest(token), user_id, _now(), expires))
    conn.commit()
    return token


def resolve_session(conn: sqlite3.Connection, token: str | None):
    """Return the user row + tenant for a valid token, else None."""
    if not token or len(token) > 200:
        return None
    digest = token_digest(token)
    row = conn.execute(
        "SELECT u.id AS user_id, u.email, u.role, u.tenant_id, s.expires_at "
        "FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token = ?", (digest,)).fetchone()
    if row is None:
        return None
    if row["expires_at"] < _now():
        conn.execute("DELETE FROM sessions WHERE token = ?", (digest,))
        conn.commit()
        return None
    return row


def revoke_session(conn: sqlite3.Connection, token: str) -> None:
    conn.execute("DELETE FROM sessions WHERE token = ?", (token_digest(token),))
    conn.commit()


def rotate_session(conn: sqlite3.Connection, token: str) -> str | None:
    """Issue a new token for a valid session and revoke the old one."""
    row = resolve_session(conn, token)
    if row is None:
        return None
    revoke_session(conn, token)
    return new_session(conn, row["user_id"])


def cleanup_expired_sessions(conn: sqlite3.Connection) -> int:
    cur = conn.execute("DELETE FROM sessions WHERE expires_at < ?", (_now(),))
    conn.commit()
    return cur.rowcount


def valid_email(email) -> bool:
    return isinstance(email, str) and bool(EMAIL_RE.match(email)) and len(email) <= 254
