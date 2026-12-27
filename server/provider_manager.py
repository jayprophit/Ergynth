"""Secure Provider Connection Manager (Wave 7).

Stores only credential *references* (environment variable names), never secret
values. Connection states are honest: configuration / credential presence is
not authentication and never implies verified inference.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
from datetime import datetime, timezone

from . import providers

KEY_ENV_RE = re.compile(r"^[A-Z][A-Z0-9_]{2,79}$")
STATES = ("DISCONNECTED", "CONFIGURED", "AUTHENTICATED", "AVAILABLE", "INFERENCE_VERIFIED",
          "RATE_LIMITED", "DEGRADED", "BUDGET_BLOCKED", "UNAVAILABLE", "DISABLED", "REVOKED")


class ProviderManagerError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _row(conn, tenant_id, connection_id):
    row = conn.execute("SELECT * FROM provider_connections WHERE id = ? AND tenant_id = ?",
                       (connection_id, tenant_id)).fetchone()
    if row is None:
        raise ProviderManagerError("provider connection not found")
    return row


def _status(conn, row) -> dict:
    if row["revoked_at"]:
        state = "REVOKED"
    elif not row["enabled"]:
        state = "DISABLED"
    elif row["kind"] == "mock":
        state = "CONFIGURED"
    elif row["local"]:
        state = "CONFIGURED" if row["url"] else "DISCONNECTED"
    elif row["key_env"] and os.environ.get(row["key_env"]):
        state = "CONFIGURED"
    else:
        state = "DISCONNECTED"
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "model": row["model"],
            "key_env": row["key_env"], "key_ref": ("env:" + row["key_env"]) if row["key_env"] else "",
            "url": row["url"], "local": bool(row["local"]), "priority": row["priority"],
            "enabled": bool(row["enabled"]), "revoked_at": row["revoked_at"],
            "status": state, "authenticated": False, "inference_verified": False,
            "credential_reference_present": bool(row["key_env"] and os.environ.get(row["key_env"])),
            "created_at": row["created_at"], "updated_at": row["updated_at"]}


def add_connection(conn, tenant_id: str, *, name: str, kind: str, model: str,
                   key_env: str = "", url: str = "", local: bool = False, priority: int = 0) -> dict:
    name = str(name or "").strip()
    if not name or len(name) > 120:
        raise ProviderManagerError("connection name required (max 120 chars)")
    kind = str(kind or "").strip().lower()
    if kind not in providers.CATALOG:
        raise ProviderManagerError("unsupported provider kind")
    model = str(model or "").strip()
    if not model or len(model) > 200:
        raise ProviderManagerError("model required (max 200 chars)")
    key_env = str(key_env or "").strip()
    url = str(url or "").strip()
    if key_env and not KEY_ENV_RE.match(key_env):
        raise ProviderManagerError("key_env must be an environment variable NAME (e.g. OPENROUTER_API_KEY)")
    if not local and kind != "mock" and not key_env:
        raise ProviderManagerError("non-local providers require a credential reference (key_env); raw keys are not accepted")
    if local:
        if not url or not (url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
            raise ProviderManagerError("local providers require a loopback http://127.0.0.1 or http://localhost URL")
    elif url and not url.startswith("https://"):
        raise ProviderManagerError("remote provider URLs must use https")
    if isinstance(priority, bool) or not isinstance(priority, int) or not (-100 <= priority <= 100):
        raise ProviderManagerError("priority must be an integer -100..100")
    if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
        raise ProviderManagerError("unknown tenant")
    cid = "pc_" + secrets.token_hex(8)
    now = _now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO provider_connections (id, tenant_id, name, kind, model, key_env, url, local, priority, "
                     "enabled, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)",
                     (cid, tenant_id, name, kind, model, key_env, url, int(bool(local)), priority, now, now))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if "UNIQUE" in str(exc).upper():
            raise ProviderManagerError("a connection with that name already exists") from exc
        raise
    return _status(conn, _row(conn, tenant_id, cid))


def list_connections(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM provider_connections WHERE tenant_id = ? ORDER BY priority, name",
                        (tenant_id,)).fetchall()
    return [_status(conn, r) for r in rows]


def test_connection(conn, tenant_id: str, connection_id: str) -> dict:
    s = _status(conn, _row(conn, tenant_id, connection_id))
    checks = {"credential_reference_present": s["credential_reference_present"],
              "endpoint_configured": bool(s["url"]) or s["kind"] in providers.CATALOG}
    return {"connection_id": connection_id, "status": s["status"], "checks": checks,
            "authenticated": False, "inference_verified": False,
            "note": "Configuration checked only; no provider authentication or inference probe was performed."}


def rotate_reference(conn, tenant_id: str, connection_id: str, new_key_env: str) -> dict:
    if not KEY_ENV_RE.match(str(new_key_env or "")):
        raise ProviderManagerError("new_key_env must be an environment variable NAME")
    _row(conn, tenant_id, connection_id)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("UPDATE provider_connections SET key_env = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (new_key_env, _now(), connection_id, tenant_id))
        conn.commit()
    except Exception:
        conn.rollback(); raise
    return _status(conn, _row(conn, tenant_id, connection_id))


def set_enabled(conn, tenant_id: str, connection_id: str, enabled: bool) -> dict:
    _row(conn, tenant_id, connection_id)
    conn.execute("UPDATE provider_connections SET enabled = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                 (int(bool(enabled)), _now(), connection_id, tenant_id))
    conn.commit()
    return _status(conn, _row(conn, tenant_id, connection_id))


def revoke(conn, tenant_id: str, connection_id: str) -> dict:
    _row(conn, tenant_id, connection_id)
    conn.execute("UPDATE provider_connections SET enabled = 0, revoked_at = ?, updated_at = ? "
                 "WHERE id = ? AND tenant_id = ?", (_now(), _now(), connection_id, tenant_id))
    conn.commit()
    return _status(conn, _row(conn, tenant_id, connection_id))


def resolve_specs(conn, tenant_id: str) -> list[dict]:
    """Return provider specs for enabled connections whose credential ref exists."""
    specs = []
    for s in list_connections(conn, tenant_id):
        if s["status"] != "CONFIGURED" or s["revoked_at"]:
            continue
        specs.append({"kind": s["kind"], "model": s["model"], "key_env": s["key_env"] or None,
                      "url": s["url"], "local": s["local"], "priority": s["priority"],
                      "connection_id": s["id"], "fixture": False})
    return specs
