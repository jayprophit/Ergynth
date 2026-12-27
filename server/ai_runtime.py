"""Genuine provider-backed AI runtime for Ergynth (Wave 8 batch 2).

Reuses the Provider Connection Manager and server.providers transport. All
credential values stay in server environment variables and are never returned,
stored in records, or included in prompts. Live inference is only performed
through providers.infer (live gate, zero-spend policy, durable budget
reservation, pinned TLS transport). Deterministic fallback remains explicit.
"""
from __future__ import annotations

import json
import os
import re
from . import provider_manager as pm, providers

MAX_CONTEXT_MESSAGES = 24
MAX_MESSAGE_CHARS = 12_000
_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


class AIError(RuntimeError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def available_connections(conn, tenant_id: str, model: str | None = None) -> list[dict]:
    out = []
    for c in pm.list_connections(conn, tenant_id):
        if c["revoked_at"] or not c["enabled"] or c["kind"] == "mock":
            continue
        if not c["credential_reference_present"] and not c["local"]:
            continue
        if model and c["model"] != model:
            continue
        try:
            prov = pm._provider_for_row(pm._row(conn, tenant_id, c["id"]))
        except Exception:
            continue
        if providers.requires_payment(prov):
            continue  # zero-additional-expenditure policy: no paid fallback
        c2 = dict(c); c2["_provider"] = prov
        out.append(c2)
    rank = {"INFERENCE_VERIFIED": 0, "AUTHENTICATED": 1, "AVAILABLE": 2, "CONFIGURED": 3}
    out.sort(key=lambda c: (rank.get(c["status"], 9), c["priority"], c["name"]))
    return out


def select_connection(conn, tenant_id: str, model: str | None = None):
    choices = available_connections(conn, tenant_id, model=model)
    if not choices and model:
        # Allow a qualified zero-spend subscription connection to serve another
        # included model without needing a separate connection row. Re-check
        # billing classification for the requested model before accepting.
        for c in available_connections(conn, tenant_id):
            prov = c["_provider"]
            old = getattr(prov, "model", None)
            prov.model = model
            if not providers.requires_payment(prov):
                c2 = dict(c); c2["model"] = model; c2["_provider"] = prov
                return prov, c2
            prov.model = old
    if not choices:
        raise AIError("no zero-spend capable live provider connection is configured; add an OpenCode Go connection (env:OPENCODE_GO_API_KEY)")
    c = choices[0]
    return c["_provider"], c


def _normalise_messages(messages, system: str | None = None) -> list[dict]:
    if not isinstance(messages, list) or not messages:
        raise AIError("messages must be a non-empty list")
    out = []
    if system:
        out.append({"role": "system", "content": str(system)[:MAX_MESSAGE_CHARS]})
    for m in messages[-MAX_CONTEXT_MESSAGES:]:
        if not isinstance(m, dict) or m.get("role") not in ("user", "assistant", "system", "tool"):
            raise AIError("invalid conversation message")
        content = m.get("content")
        if not isinstance(content, str) or not content:
            raise AIError("message content must be a non-empty string")
        item = {"role": m["role"], "content": content[:MAX_MESSAGE_CHARS]}
        if m.get("name"):
            item["name"] = str(m["name"])[:80]
        out.append(item)
    return out


def extract_json(text: str):
    if not isinstance(text, str) or not text.strip():
        raise AIError("empty model response")
    s = _FENCE.sub("", text.strip())
    try:
        return json.loads(s)
    except ValueError:
        pass
    start, end = s.find("{"), s.rfind("}")
    if start >= 0 and end > start:
        try:
            return json.loads(s[start:end + 1])
        except ValueError:
            pass
    raise AIError("model response did not contain valid JSON")


def validate_schema(value, schema: dict, path: str = "$") -> list[str]:
    """Small strict subset of JSON Schema used for generated artefacts."""
    if not isinstance(schema, dict):
        return []
    errs = []
    t = schema.get("type")
    types = {"object": dict, "array": list, "string": str, "integer": int, "number": (int, float),
             "boolean": bool, "null": type(None)}
    if t in types:
        py = types[t]
        if t in ("integer", "number") and isinstance(value, bool):
            return [path + " must be " + t]
        if not isinstance(value, py):
            return [path + " must be " + t]
    if "enum" in schema and value not in schema["enum"]:
        errs.append(path + " is not an allowed value")
    if isinstance(value, str):
        if len(value) > int(schema.get("maxLength", 10_000_000)):
            errs.append(path + " exceeds maxLength")
        if "pattern" in schema and not re.search(schema["pattern"], value):
            errs.append(path + " does not match required pattern")
    if isinstance(value, dict):
        for req in schema.get("required", []):
            if req not in value:
                errs.append(path + " missing required field " + req)
        props = schema.get("properties", {})
        for k, v in value.items():
            if k in props:
                errs.extend(validate_schema(v, props[k], path + "." + k))
            elif schema.get("additionalProperties") is False:
                errs.append(path + " has unexpected field " + k)
    if isinstance(value, list) and isinstance(schema.get("items"), dict):
        if len(value) > int(schema.get("maxItems", 100000)):
            errs.append(path + " exceeds maxItems")
        for i, item in enumerate(value[:200]):
            errs.extend(validate_schema(item, schema["items"], "%s[%d]" % (path, i)))
    return errs


def chat(conn, tenant_id: str, messages, *, system: str | None = None, model: str | None = None,
         max_tokens: int = 512, timeout: float = 60.0, signal=None, json_schema: dict | None = None,
         tools: list | None = None) -> dict:
    """Run one genuine provider-backed chat completion with bounded repair.

    Returns provenance with ``simulated=False`` only when a real provider
    response was parsed. JSON schema validation uses a single bounded repair
    attempt; failures are returned honestly as AIError, never faked.
    """
    provider, conn_row = select_connection(conn, tenant_id, model=model)
    convo = _normalise_messages(messages, system=system)
    attempts = 0
    attempt_errors = []
    while attempts < (2 if json_schema else 1):
        attempts += 1
        try:
            out = providers.infer(provider, convo, max_tokens=int(max_tokens), tenant_id=tenant_id,
                                  conn=conn, timeout=float(timeout), signal=signal)
        except Exception as exc:  # noqa: BLE001
            raise AIError("live provider inference failed: " + provider.redact(str(exc))[:300]) from exc
        prov = out.get("provenance") or providers.provenance(provider)
        text = str(out.get("text") or "")
        usage = out.get("usage") if isinstance(out.get("usage"), dict) else {}
        base = {"provider": conn_row["kind"], "provider_name": prov.get("provider", provider.name),
                "model": prov.get("model", conn_row["model"]),
                "connection_id": conn_row["id"], "simulated": bool(prov.get("simulated")),
                "ai_executed": not bool(prov.get("simulated")),
                "usage": {k: v for k, v in usage.items() if isinstance(v, (int, float, str))},
                "billing_class": providers.billing_class(provider)}
        if json_schema is not None:
            try:
                parsed = extract_json(text)
            except AIError as exc:
                attempt_errors.append(str(exc))
                if attempts < 2:
                    convo = convo + [
                        {"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": "Your previous reply was not valid JSON. Reply ONLY with valid JSON matching the requested schema."}]
                    continue
                raise AIError("structured output failed after bounded repair: " + "; ".join(attempt_errors))
            errs = validate_schema(parsed, json_schema)
            if errs:
                attempt_errors.extend(errs[:5])
                if attempts < 2:
                    convo = convo + [
                        {"role": "assistant", "content": text[:4000]},
                        {"role": "user", "content": "Your previous JSON violated the schema: " + "; ".join(errs[:5]) + ". Reply ONLY with corrected valid JSON."}]
                    continue
                raise AIError("structured output schema validation failed: " + "; ".join(errs[:5]))
            base["structured"] = parsed
            base["text"] = text
            base["attempts"] = attempts
            return base
        base["text"] = text
        base["attempts"] = attempts
        return base
    raise AIError("inference failed")


def probe_models(conn, tenant_id: str, connection_id: str) -> dict:
    """Read-only models listing via provider manager (re-export for callers)."""
    return pm.discover_models(conn, tenant_id, connection_id)
