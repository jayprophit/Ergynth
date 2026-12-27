"""Secure Provider Connection Manager (Wave 7).

Stores only credential *references* (environment variable names), never secret
values. Connection states are honest: configuration / credential presence is
not authentication and never implies verified inference.
"""
from __future__ import annotations

import hashlib
import json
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


def _meta(row) -> dict:
    try:
        v = json.loads(row["last_probe_meta"] or "{}")
        return v if isinstance(v, dict) else {}
    except Exception:
        return {}


def _status(conn, row) -> dict:
    cred = bool(row["key_env"] and os.environ.get(row["key_env"]))
    if row["revoked_at"]:
        state = "REVOKED"
    elif not row["enabled"]:
        state = "DISABLED"
    elif row["kind"] == "mock":
        state = "CONFIGURED"
    elif row["local"]:
        state = "CONFIGURED" if row["url"] else "DISCONNECTED"
    elif cred:
        last = row["last_status"] or ""
        if last == "INFERENCE_VERIFIED":
            state = "INFERENCE_VERIFIED"
        elif last == "AUTHENTICATED":
            state = "AUTHENTICATED"
        elif last in ("RATE_LIMITED", "QUOTA_EXHAUSTED", "DEGRADED", "OFFLINE", "AVAILABLE"):
            state = last
        else:
            state = "CONFIGURED"
    else:
        state = "DISCONNECTED"
    meta = _meta(row)
    return {"id": row["id"], "name": row["name"], "kind": row["kind"], "model": row["model"],
            "key_env": row["key_env"], "key_ref": ("env:" + row["key_env"]) if row["key_env"] else "",
            "url": row["url"], "local": bool(row["local"]), "priority": row["priority"],
            "enabled": bool(row["enabled"]), "revoked_at": row["revoked_at"],
            "status": state,
            "authenticated": bool(row["auth_verified"]) and cred,
            "inference_verified": bool(row["inference_verified"]) and cred,
            "credential_reference_present": cred,
            "last_probe_at": row["last_probe_at"], "last_probe": meta,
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


PROBE_PROMPT = "Reply with exactly: ERGYNTH_LIVE_OK"


def _classify_error(message: str) -> str:
    low = (message or "").lower()
    if "429" in low or "rate limit" in low or "too many requests" in low:
        return "RATE_LIMITED"
    if "quota" in low or "insufficient" in low or "billing" in low or "credit" in low:
        return "QUOTA_EXHAUSTED"
    if "401" in low or "403" in low or "unauthor" in low or "invalid api key" in low:
        return "DEGRADED"
    if "resolve" in low or "timeout" in low or "network" in low or "connection" in low or "offline" in low:
        return "OFFLINE"
    return "DEGRADED"


def _record_probe(conn, tenant_id: str, connection_id: str, status: str, meta: dict,
                  *, auth: bool = False, inference: bool = False) -> None:
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute(
            "UPDATE provider_connections SET auth_verified = CASE WHEN ? THEN 1 ELSE auth_verified END, "
            "inference_verified = CASE WHEN ? THEN 1 ELSE inference_verified END, "
            "last_status = ?, last_probe_at = ?, last_probe_meta = ?, updated_at = ? "
            "WHERE id = ? AND tenant_id = ?",
            (1 if auth else 0, 1 if inference else 0, status, now,
             json.dumps(meta, sort_keys=True)[:8000], now, connection_id, tenant_id))
        conn.commit()
    except Exception:
        conn.rollback()
        raise


def _provider_for_row(row, key_env: str = ""):
    key_name = key_env or row["key_env"]
    key = os.environ.get(key_name, "") if key_name else ""
    if not row["local"] and row["kind"] != "mock" and not key:
        raise ProviderManagerError("credential reference not present in environment: " + (key_name or "(none)"))
    try:
        return providers.build_provider(row["kind"], row["model"], key, url=row["url"], local=bool(row["local"]))
    except providers.ProviderError as exc:
        raise ProviderManagerError(str(exc)) from exc


def build_connection_provider(conn, tenant_id: str, connection_id: str, model: str | None = None):
    """Build a provider instance for an enabled connection; raises on bad references."""
    row = _row(conn, tenant_id, connection_id)
    if row["revoked_at"] or not row["enabled"]:
        raise ProviderManagerError("connection is disabled or revoked")
    prov = _provider_for_row(row)
    if model:
        prov.model = str(model)[:200]
    return prov


def probe_connection(conn, tenant_id: str, connection_id: str, *, prompt: str = "",
                     max_tokens: int = 128, timeout: float = 30.0) -> dict:
    """Perform one minimal live inference probe using the connection's reference.

    Enforces the live-inference and zero-spend gates through server.providers.
    Persists only sanitized evidence (no credential, no raw secret). A probe
    failure is recorded honestly and returned, never presented as success.
    """
    row = _row(conn, tenant_id, connection_id)
    if row["revoked_at"] or not row["enabled"]:
        raise ProviderManagerError("connection is disabled or revoked")
    if row["kind"] == "mock":
        raise ProviderManagerError("mock connections cannot qualify live inference")
    provider = _provider_for_row(row)
    if providers.requires_payment(provider):
        raise ProviderManagerError("zero-spend policy blocks this model (no paid fallback); use an included/free model")
    text_prompt = str(prompt or PROBE_PROMPT)[:500]
    messages = [{"role": "user", "content": text_prompt}]
    try:
        out = providers.infer(provider, messages, max_tokens=int(max_tokens), tenant_id=tenant_id,
                              conn=conn, timeout=float(timeout))
    except Exception as exc:  # noqa: BLE001 - recorded as honest failed probe
        safe = provider.redact(str(exc))[:300] if hasattr(provider, "redact") else str(exc)[:200]
        status = _classify_error(safe)
        meta = {"ok": False, "error": safe, "provider": provider.name, "model": row["model"],
                "simulated": False, "prompt_sha256": "sha256:" + hashlib.sha256(text_prompt.encode()).hexdigest()}
        _record_probe(conn, tenant_id, connection_id, status, meta)
        return {"connection_id": connection_id, "ok": False, "status": status,
                "authenticated": False, "inference_verified": False, "genuine_inference": False,
                "provider": provider.name, "model": row["model"], "error": safe,
                "note": "live probe failed; no inference verified"}
    prov = out.get("provenance") or providers.provenance(provider)
    simulated = bool(prov.get("simulated"))
    text = str(out.get("text") or "")
    usage = out.get("usage") if isinstance(out.get("usage"), dict) else {}
    if not simulated and not text.strip():
        # A completion with no visible content (e.g. reasoning-only truncation)
        # does not qualify as verified generation; record honestly.
        status = "DEGRADED"
        meta = {"ok": False, "error": "empty completion content", "provider": prov.get("provider", provider.name),
                "model": prov.get("model", row["model"]), "simulated": False,
                "usage": {k: v for k, v in usage.items() if isinstance(v, (int, float, str))},
                "prompt_sha256": "sha256:" + hashlib.sha256(text_prompt.encode()).hexdigest(),
                "text_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest()}
        _record_probe(conn, tenant_id, connection_id, status, meta)
        return {"connection_id": connection_id, "ok": False, "status": status,
                "authenticated": False, "inference_verified": False, "genuine_inference": False,
                "simulated": False, "provider": prov.get("provider", provider.name),
                "model": prov.get("model", row["model"]), "error": "empty completion content",
                "note": "provider responded but returned no visible content; generation not verified"}
    status = "CONFIGURED" if simulated else "INFERENCE_VERIFIED"
    meta = {"ok": not simulated, "provider": prov.get("provider", provider.name),
            "model": prov.get("model", row["model"]), "simulated": simulated,
            "usage": {k: v for k, v in usage.items() if isinstance(v, (int, float, str))},
            "prompt_sha256": "sha256:" + hashlib.sha256(text_prompt.encode()).hexdigest(),
            "text_sha256": "sha256:" + hashlib.sha256(text.encode()).hexdigest(),
            "text_preview": text[:200]}
    _record_probe(conn, tenant_id, connection_id, status, meta, auth=not simulated, inference=not simulated)
    return {"connection_id": connection_id, "ok": not simulated, "status": status,
            "authenticated": not simulated, "inference_verified": not simulated,
            "genuine_inference": not simulated, "simulated": simulated,
            "provider": prov.get("provider", provider.name), "model": prov.get("model", row["model"]),
            "response_preview": text[:200], "usage": meta["usage"]}


def discover_models(conn, tenant_id: str, connection_id: str, *, timeout: float = 20.0) -> dict:
    """List provider models through the secure read-only transport (no tokens spent)."""
    row = _row(conn, tenant_id, connection_id)
    if row["revoked_at"] or not row["enabled"]:
        raise ProviderManagerError("connection is disabled or revoked")
    if row["kind"] == "mock":
        raise ProviderManagerError("mock connections have no remote model catalogue")
    provider = _provider_for_row(row)
    try:
        listing = providers.list_models(provider, timeout=float(timeout))
    except providers.ProviderError as exc:
        safe = provider.redact(str(exc))[:300]
        status = _classify_error(safe)
        _record_probe(conn, tenant_id, connection_id, status,
                      {"ok": False, "models_error": safe, "provider": provider.name, "model": row["model"]})
        return {"connection_id": connection_id, "ok": False, "status": status,
                "provider": provider.name, "models": [], "count": 0, "error": safe}
    _record_probe(conn, tenant_id, connection_id, "AVAILABLE",
                  {"ok": True, "models_count": listing["count"], "provider": listing["provider"],
                   "model": row["model"]})
    return {"connection_id": connection_id, "ok": True, "status": "AVAILABLE",
            "provider": listing["provider"], "models": listing["models"], "count": listing["count"]}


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
