"""Genuine provider-backed intelligence for Ergynth's independent Hive Mind.

Built on top of ``server.providers`` and the existing ``server.hive`` runtime:
controlled agent reasoning, structured JSON responses with error correction,
dynamic provider/model selection, bounded fallback chains with circuit breakers,
memory-grounded context, tool selection/execution inside ``ergynth.tool/2``,
multi-agent debate, independent verification with an explicit shared-dependency
report, reflection/learning, budget-aware inference and cancellation.

Honesty rules
-------------
* A provider response is ``genuine_inference=True`` only when its provenance
  reports ``simulated=False``. MockProvider and any provider marked
  ``_fixture``/``simulated`` are reported as simulated.
* Repeated calls to the same provider+model are never described as fully
  independent verification: the result carries a ``shared_dependency`` flag.
* Credentials are referenced by environment variable name only; values are
  never returned, stored or logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
from datetime import datetime, timezone

from . import approvals, hive, providers, tools
from .integration import CircuitBreaker

RECORD_SCHEMA = "ergynth.hive.inference/1"
MAX_TEXT = 80_000
_JSON_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)

CREDENTIAL_ENV = {
    "openrouter": "OPENROUTER_API_KEY",
    "opencode_go": "OPENCODE_GO_API_KEY",
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "mistral": "MISTRAL_API_KEY",
    "huggingface": "HF_TOKEN",
    "deepseek": "DEEPSEEK_API_KEY",
    "xai": "XAI_API_KEY",
}
DEFAULT_FREE_MODELS = {
    "openrouter": "prime-intellect/intellect-4:free",
    "opencode_go": "iceman-contributor-free",
    "gemini": "gemini-2.0-flash",
    "groq": "llama-3.1-8b-instant",
}


class IntelligenceError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _digest(obj) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


def _check_cancel(signal):
    if signal is None:
        return
    check = signal if callable(signal) else getattr(signal, "is_set", None)
    if callable(check) and check():
        raise IntelligenceError("operation cancelled")


def credential_status() -> dict:
    """Report configured credential references without revealing any value."""
    out = {}
    for kind, env in sorted(CREDENTIAL_ENV.items()):
        v = os.environ.get(env, "")
        out[kind] = {"ref": "env:" + env, "configured": bool(v),
                     "fingerprint": ("sha256:" + hashlib.sha256(v.encode()).hexdigest()[:12]) if v else None}
    return out


def resolve_provider_specs() -> list[dict]:
    """Build the ordered, authorised Hive provider chain from environment."""
    raw = os.environ.get("ERG_HIVE_PROVIDERS", "").strip()
    specs: list[dict] = []
    if raw:
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise IntelligenceError("ERG_HIVE_PROVIDERS is not valid JSON") from exc
        if not isinstance(parsed, list):
            raise IntelligenceError("ERG_HIVE_PROVIDERS must be a JSON list")
        for item in parsed:
            if not isinstance(item, dict) or not isinstance(item.get("kind"), str):
                raise IntelligenceError("invalid provider spec")
            if "key" in item or "api_key" in item:
                raise IntelligenceError("provider specs must use key_env credential references, never raw keys")
            specs.append(dict(item))
    # Environment-compatible single-provider configuration (POLSIA_PROVIDER).
    kind = os.environ.get("POLSIA_PROVIDER", "").strip().lower()
    if kind and kind != "mock":
        specs.append({"kind": kind, "model": os.environ.get("POLSIA_PROVIDER_MODEL", "") or DEFAULT_FREE_MODELS.get(kind, "default"),
                      "url": os.environ.get("POLSIA_PROVIDER_URL", ""),
                      "key_env": "POLSIA_PROVIDER_KEY"})
    # Discover standard authorised credential references (no values exposed).
    if not specs:
        for kind, env in CREDENTIAL_ENV.items():
            if os.environ.get(env):
                specs.append({"kind": kind, "model": DEFAULT_FREE_MODELS.get(kind, "default"),
                              "key_env": env})
        ollama_url = os.environ.get("ERG_HIVE_OLLAMA_URL", "").strip()
        if ollama_url:
            specs.append({"kind": "ollama", "model": os.environ.get("ERG_HIVE_OLLAMA_MODEL", "llama3.2"),
                          "url": ollama_url})
    if os.environ.get("ERG_HIVE_ALLOW_MOCK") == "1":
        specs.append({"kind": "mock", "model": "mock"})
    ordered = []
    for priority, spec in enumerate(specs):
        spec = dict(spec)
        spec.setdefault("priority", priority)
        kind_l = spec["kind"].lower()
        spec["local"] = bool(spec.get("local") or kind_l in ("ollama", "llamacpp", "bitnet"))
        catalog_free = bool((providers.CATALOG.get(kind_l) or {}).get("free"))
        spec["free"] = bool(spec.get("free") or catalog_free or kind_l in ("mock", "ollama", "llamacpp", "bitnet"))
        ordered.append(spec)
    prefer = os.environ.get("ERG_HIVE_PROVIDER_PREFER", "").strip().lower()
    ordered.sort(key=lambda s: (
        0 if (prefer == "local" and s["local"]) else 1,
        0 if (prefer == "free" and s["free"]) else 1,
        0 if s["free"] else 1,
        int(s.get("priority", 0)),
    ))
    return ordered


def build_provider(spec: dict):
    """Instantiate one provider from a spec using credential env references."""
    if not isinstance(spec, dict) or not isinstance(spec.get("kind"), str):
        raise IntelligenceError("invalid provider spec")
    kind = spec["kind"].strip().lower()
    if kind == "mock":
        return providers.MockProvider()
    model = str(spec.get("model") or DEFAULT_FREE_MODELS.get(kind, "default"))[:200]
    key_env = spec.get("key_env") or CREDENTIAL_ENV.get(kind, "")
    key = os.environ.get(key_env, "") if key_env else ""
    local = bool(spec.get("local") or kind in ("ollama", "llamacpp", "bitnet"))
    if not local and kind not in ("mock",) and not key:
        raise IntelligenceError("credential reference not configured: env:" + (key_env or kind.upper() + "_API_KEY"))
    url = str(spec.get("url") or "")
    if kind == "ollama" and not url:
        raise IntelligenceError("local ollama provider needs an explicit url")
    provider = providers.build_provider(kind, model, key, url=url, local=local)
    if spec.get("fixture") or spec.get("simulated"):
        provider._fixture = True
    return provider


class ProviderChain:
    """Ordered provider fallback chain with per-provider circuit breakers."""

    def __init__(self, items, *, breaker_threshold: int = 2, breaker_recovery: float = 30.0):
        self.items = list(items)
        self.breaker_threshold = breaker_threshold
        self.breaker_recovery = breaker_recovery
        self._breakers: dict[str, CircuitBreaker] = {}

    @classmethod
    def from_specs(cls, specs=None):
        specs = resolve_provider_specs() if specs is None else specs
        items = []
        for spec in specs:
            try:
                items.append((spec, build_provider(spec)))
            except IntelligenceError:
                continue
        return cls(items)

    def _breaker(self, key: str) -> CircuitBreaker:
        b = self._breakers.get(key)
        if b is None:
            b = CircuitBreaker(self.breaker_threshold, self.breaker_recovery)
            self._breakers[key] = b
        return b

    def labels(self) -> list[dict]:
        out = []
        for spec, provider in self.items:
            prov = providers.provenance(provider)
            spec_d = spec or {}
            out.append({"kind": spec_d.get("kind", ""), "model": getattr(provider, "model", ""),
                        "simulated": bool(prov.get("simulated")),
                        "local": bool(spec_d.get("local")), "free": bool(spec_d.get("free")),
                        "priority": spec_d.get("priority", 0)})
        return out

    def infer(self, conn, tenant_id: str, messages: list[dict], *, max_tokens: int = 384,
              signal=None, timeout: float = 60.0, agent_id: str | None = None,
              task_id: str | None = None):
        _check_cancel(signal)
        if not self.items:
            raise IntelligenceError("no authorised AI provider configured (set ERG_HIVE_PROVIDERS or provider credentials)")
        attempts = []
        last_error = None
        for spec, provider in self.items:
            _check_cancel(signal)
            prov = providers.provenance(provider)
            spec_d = spec or {}
            key = "%s:%s" % (prov.get("provider", spec_d.get("kind", "")), getattr(provider, "model", spec_d.get("model", "")))
            breaker = self._breaker(key)
            if not breaker.allow():
                attempts.append({"provider": key, "error": "circuit_open", "simulated": bool(prov.get("simulated"))})
                continue
            try:
                out = providers.infer(provider, messages, max_tokens=max_tokens, tenant_id=tenant_id,
                                      conn=conn, timeout=timeout, signal=signal)
                breaker.record_success()
                return out, attempts
            except Exception as exc:  # noqa: BLE001 - fallback only when the provider fails
                breaker.record_failure()
                safe = provider.redact(str(exc))[:200] if hasattr(provider, "redact") else str(exc)[:120]
                attempts.append({"provider": key, "error": type(exc).__name__, "message": safe,
                                 "simulated": bool(prov.get("simulated"))})
                last_error = exc
                continue
        raise IntelligenceError("all authorised providers failed: " +
                                ", ".join(a["provider"] + ":" + a["error"] for a in attempts)) from last_error


def parse_json_object(text, required: set[str] | None = None) -> dict:
    if not isinstance(text, str):
        raise IntelligenceError("model response must be text")
    if len(text) > MAX_TEXT:
        raise IntelligenceError("model response exceeds size limit")
    cleaned = _JSON_FENCE.sub("", text.strip())
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end < start:
        raise IntelligenceError("model response is not a JSON object")
    try:
        obj = json.loads(cleaned[start:end + 1])
    except ValueError as exc:
        raise IntelligenceError("model response is not valid JSON") from exc
    if not isinstance(obj, dict):
        raise IntelligenceError("model response must be a JSON object")
    for key in (required or set()):
        if key not in obj:
            raise IntelligenceError("model response missing required key: " + key)
    return obj


def _record_inference(conn, hive_id, tenant_id, agent_id, task_id, info: dict, attempt: int,
                      request_digest: str, status: str, error: str = "", usage=None):
    rid = "hi_" + secrets.token_hex(8)
    prov = info.get("provenance") or {}
    simulated = bool(prov.get("simulated", True))
    genuine = bool(not simulated and prov.get("kind") not in ("mock", "fixture"))
    row = (rid, hive_id, tenant_id, agent_id, task_id, str(prov.get("provider", "")),
           str(prov.get("model") or info.get("model") or ""), int(simulated), int(genuine), attempt,
           request_digest, info.get("response_digest"), json.dumps(usage or {}, sort_keys=True),
           status, str(error)[:300], info.get("started_at") or _now(), _now())
    owns = not conn.in_transaction
    conn.execute(
        "INSERT INTO hive_inferences (id, hive_id, tenant_id, agent_id, task_id, provider, model, simulated, "
        "genuine_inference, attempt, request_digest, response_digest, usage_json, status, error, started_at, completed_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", row)
    if owns:
        conn.commit()


def infer_json(conn, hive_id: str, tenant_id: str, chain: ProviderChain, messages: list[dict], *,
               required: set[str], agent_id: str | None = None, task_id: str | None = None,
               max_tokens: int = 384, signal=None, timeout: float = 60.0,
               validate=None, max_attempts: int = 2):
    """Call the provider chain and enforce a bounded structured JSON response."""
    if not isinstance(chain, ProviderChain):
        raise IntelligenceError("infer_json requires a ProviderChain")
    request_digest = _digest(messages)
    current = list(messages)
    started = _now()
    last_exc = None
    for attempt in range(1, max(1, min(int(max_attempts), 3)) + 1):
        _check_cancel(signal)
        try:
            out, fallback_attempts = chain.infer(conn, tenant_id, current, max_tokens=max_tokens,
                                                 signal=signal, timeout=timeout, agent_id=agent_id,
                                                 task_id=task_id)
        except IntelligenceError as exc:
            last_exc = exc
            break
        prov = out.get("provenance") or {}
        text = out.get("text", "")
        info = {"provenance": prov, "model": prov.get("model", ""), "started_at": started}
        try:
            data = parse_json_object(text, required)
            if validate is not None:
                validate(data)
        except IntelligenceError as exc:
            _record_inference(conn, hive_id, tenant_id, agent_id, task_id, info, attempt,
                              request_digest, "invalid_json", str(exc), out.get("usage"))
            last_exc = exc
            if attempt < max_attempts:
                current = list(messages) + [
                    {"role": "assistant", "content": str(text)[:4000]},
                    {"role": "user", "content": "Your previous response was not valid structured JSON (%s). "
                                                "Return ONLY one JSON object with keys: %s" % (exc, ", ".join(sorted(required)))},
                ]
                continue
            break
        simulated = bool(prov.get("simulated", True))
        info["response_digest"] = _digest(data)
        _record_inference(conn, hive_id, tenant_id, agent_id, task_id, info, attempt,
                          request_digest, "ok", "", out.get("usage"))
        return {"schema": RECORD_SCHEMA, "data": data, "provenance": prov,
                "provider": prov.get("provider", ""), "model": prov.get("model", ""),
                "simulated": simulated, "genuine_inference": bool(not simulated and prov.get("kind") not in ("mock", "fixture")),
                "request_digest": request_digest, "response_digest": info.get("response_digest"),
                "attempts": attempt, "fallback_attempts": fallback_attempts, "usage": out.get("usage") or {}}
    raise IntelligenceError("structured inference failed: " + str(last_exc or "no provider configured"))


def _agent(conn, hive_id: str, agent_id: str):
    row = conn.execute("SELECT a.agent_id, a.specialist, a.capabilities, a.status, a.reputation, a.model, "
                       "h.tenant_id FROM hive_agents a JOIN hive_identities h ON h.hive_id = a.hive_id "
                       "WHERE a.hive_id = ? AND a.agent_id = ?", (hive_id, agent_id)).fetchone()
    if row is None:
        raise hive.HiveError("agent not found in hive")
    if row["status"] != "active":
        raise hive.HiveError("agent is not active")
    return {"agent_id": row["agent_id"], "specialist": row["specialist"],
            "capabilities": json.loads(row["capabilities"]), "reputation": row["reputation"],
            "model": row["model"], "tenant_id": row["tenant_id"]}


def build_context(conn, hive_id: str, agent: dict, prompt: str, *, max_memories: int = 6,
                  max_memory_chars: int = 4000) -> list[dict]:
    """Assemble a bounded system + memory context from persistent Hive state."""
    memories = []
    seen = set()
    terms = sorted(set(re.findall(r"[A-Za-z0-9]{4,}", str(prompt))), key=len, reverse=True)[:3]
    candidates = []
    for term in terms:
        candidates.extend(hive.recall(conn, hive_id, query=term[:80], limit=max_memories))
    candidates.extend(hive.recall(conn, hive_id, kind="lesson", limit=max_memories))
    candidates.extend(hive.recall(conn, hive_id, kind="decision", limit=max_memories))
    for row in candidates:
        if row["id"] not in seen:
            seen.add(row["id"]); memories.append(row)
        if len(memories) >= max_memories:
            break
    lines, used = [], 0
    for m in memories[:max_memories]:
        content = str(m["content"])[:600]
        snippet = "- [%s:%s] %s" % (m["kind"], m["key"], content)
        if used + len(snippet) > max_memory_chars:
            break
        lines.append(snippet); used += len(snippet)
    system = (
        "You are %s, a specialist %s agent in Ergynth's independent Hive Mind. "
        "Capabilities: %s. Reputation: %.2f. Work only within your capabilities. "
        "Respond with one JSON object containing: answer (string), confidence (0..1), rationale (string); "
        "optional tool_calls (list of {tool,args}), memory_notes (list of {key,content}). "
        "Consequential tools require an approved approval bound to the exact payload. "
        "Never claim an action happened unless a tool result confirms it."
        % (agent["agent_id"], agent["specialist"], ", ".join(agent["capabilities"]), float(agent["reputation"]))
    )
    if lines:
        system += "\nRelevant persistent memory:\n" + "\n".join(lines)
    return [{"role": "system", "content": system[:12_000]},
            {"role": "user", "content": str(prompt)[:8000]}]


def _validate_agent_data(data: dict):
    conf = data.get("confidence")
    if isinstance(conf, bool) or not isinstance(conf, (int, float)) or not (0 <= float(conf) <= 1):
        raise IntelligenceError("confidence must be between 0 and 1")
    if not isinstance(data.get("answer"), str) or not data["answer"].strip():
        raise IntelligenceError("answer must be a non-empty string")
    if not isinstance(data.get("rationale", ""), str):
        raise IntelligenceError("rationale must be a string")
    tc = data.get("tool_calls", [])
    if not isinstance(tc, list) or len(tc) > 5:
        raise IntelligenceError("tool_calls must be a list of at most 5 entries")
    for call in tc:
        if not isinstance(call, dict) or not isinstance(call.get("tool"), str) or not isinstance(call.get("args", {}), dict):
            raise IntelligenceError("invalid tool call")
    notes = data.get("memory_notes", [])
    if not isinstance(notes, list) or len(notes) > 5:
        raise IntelligenceError("memory_notes must be a list of at most 5 entries")
    for n in notes:
        if not isinstance(n, dict) or not isinstance(n.get("key"), str) or not n["key"] or len(n["key"]) > 120:
            raise IntelligenceError("invalid memory note")


def run_agent(conn, hive_id: str, agent_id: str, prompt: str, *, provider=None, chain: ProviderChain | None = None,
              providers_list=None, max_tokens: int = 384, allow_tools: bool = True, approval: dict | None = None,
              signal=None, task_id: str | None = None, registry=None, timeout: float = 60.0) -> dict:
    """Run one Hive specialist agent through the provider chain.

    Tool execution is capability-gated by the existing ``ergynth.tool/2``
    registry. Consequential tools require a pre-approved approval bound to the
    exact tool/args/grant/context payload (executed single-use via
    ``invoke_approved``).
    """
    agent = _agent(conn, hive_id, agent_id)
    tenant_id = agent["tenant_id"]
    if chain is None:
        if providers_list is not None:
            chain = ProviderChain([(None, p) for p in providers_list])
        elif provider is not None:
            chain = ProviderChain([(None, provider)])
        else:
            chain = ProviderChain.from_specs()
    messages = build_context(conn, hive_id, agent, prompt)
    reg = registry or tools.default_registry()
    available = [n for n in reg.names() if reg.describe(n)["capability"] in agent["capabilities"]]
    if allow_tools and available:
        messages[0]["content"] += "\nAvailable tools: " + ", ".join(
            "%s(%s)" % (n, reg.describe(n)["capability"]) for n in available[:20])
    out = infer_json(conn, hive_id, tenant_id, chain, messages, required={"answer", "confidence", "rationale"},
                     agent_id=agent_id, task_id=task_id, max_tokens=max_tokens, signal=signal,
                     timeout=timeout, validate=_validate_agent_data)
    data = out["data"]
    context = {"hive_id": hive_id, "agent_id": agent_id, "task_id": task_id or ""}
    tool_results = []
    if allow_tools:
        for call in data.get("tool_calls", [])[:5]:
            _check_cancel(signal)
            name = call["tool"]
            args = call.get("args", {})
            try:
                desc = reg.describe(name)
                cap = desc["capability"]
                if cap not in agent["capabilities"]:
                    raise tools.ToolError("agent capability does not cover this tool")
                if tools.consequential(name, cap):
                    if not approval or not all(k in approval for k in ("approval_id", "requester", "idempotency_key")):
                        raise tools.ToolError("consequential tool requires an approval")
                    payload = {"tool": name, "args": args, "granted": [cap], "context": context}
                    res = reg.invoke_approved(name, args, granted={cap}, tenant_id=tenant_id, conn=conn,
                                              approval_id=approval["approval_id"], requester=approval["requester"],
                                              executor="hive:" + agent_id, idempotency_key=approval["idempotency_key"],
                                              signal=signal, context=context)
                    tool_results.append({"tool": name, "capability": cap, "ok": True,
                                         "result": res.get("result"), "duplicate": res.get("duplicate")})
                else:
                    res = reg.invoke(name, args, granted={cap}, tenant_id=tenant_id, signal=signal, context=context)
                    tool_results.append({"tool": name, "capability": cap, "ok": True,
                                         "output": res["output"], "evidence_digest": res["evidence_digest"]})
            except Exception as exc:  # noqa: BLE001 - record sanitised tool failure for reflection
                tool_results.append({"tool": name, "ok": False, "error": type(exc).__name__ + ": " + str(exc)[:200]})
    memory_writes = []
    for note in data.get("memory_notes", [])[:5]:
        try:
            r = hive.remember(conn, hive_id, "agent_note", "%s:%s" % (agent_id, note["key"]),
                              note.get("content"), confidence=float(data["confidence"]), source_agent=agent_id)
            memory_writes.append({"key": note["key"], "duplicate": r["duplicate"], "digest": r["digest"]})
        except Exception as exc:  # noqa: BLE001
            memory_writes.append({"key": note.get("key", ""), "error": type(exc).__name__})
    owns = not conn.in_transaction
    conn.execute("INSERT INTO hive_contributions (hive_id, tenant_id, topic, agent_id, provider, simulated, "
                 "answer, confidence, evidence_digest, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (hive_id, tenant_id, str(prompt)[:200], agent_id, out["provider"],
                  int(out["simulated"]), data["answer"][:4000], float(data["confidence"]),
                  out["response_digest"], _now()))
    if owns:
        conn.commit()
    return {"agent_id": agent_id, "answer": data["answer"], "confidence": float(data["confidence"]),
            "rationale": data.get("rationale", ""), "tool_results": tool_results,
            "memory_writes": memory_writes, "provider": out["provider"], "model": out["model"],
            "provenance": out["provenance"], "simulated": out["simulated"],
            "genuine_inference": out["genuine_inference"], "request_digest": out["request_digest"],
            "response_digest": out["response_digest"], "usage": out["usage"],
            "fallback_attempts": out["fallback_attempts"]}


def _independence_report(records: list[dict], producer: dict | None = None) -> dict:
    models = sorted({"%s:%s" % (r.get("provider", ""), r.get("model", "")) for r in records})
    simulated = any(r.get("simulated", True) for r in records)
    shared = len(models) < len(records)
    if producer:
        pm = "%s:%s" % (producer.get("provider", ""), producer.get("model", ""))
        if pm in models:
            shared = True
    return {"distinct_provider_models": models, "count": len(records),
            "simulated": simulated, "genuine_inference": (not simulated and bool(records)),
            "shared_dependency": shared,
            "limitation": ("same provider/model used by multiple agents; not independent"
                           if shared else "distinct provider/model identities; shared upstream infrastructure still possible")}


def debate(conn, hive_id: str, topic: str, prompt: str, *, agent_ids=None, rounds: int = 2,
           provider=None, chain=None, provider_factory=None, max_tokens: int = 256,
           signal=None) -> dict:
    """Structured multi-agent debate followed by consensus or explicit disagreement."""
    agents = hive.discover_agents(conn, hive_id)
    if agent_ids is not None:
        wanted = list(agent_ids)
        agents = [a for a in agents if a["agent_id"] in wanted]
        if len(agents) != len(set(wanted)):
            raise hive.HiveError("one or more debate agents are not active in this hive")
    if len(agents) < 2:
        raise hive.HiveError("debate requires at least two active agents")
    rounds = max(1, min(int(rounds), 3))
    transcripts = []
    proposals = []
    for round_no in range(1, rounds + 1):
        round_entries = []
        for ag in agents:
            _check_cancel(signal)
            if provider_factory is not None:
                ag_chain = ProviderChain([(None, provider_factory(ag))])
            else:
                ag_chain = chain
            if round_no == 1:
                ask = ("Topic: %s\n%s\nGive your independent proposal." % (topic, prompt))
            else:
                peers = "\n".join("Agent %s proposed: %s (confidence %.2f)" % (
                    p["agent_id"], p["answer"][:600], p["confidence"]) for p in proposals[-len(agents):])
                ask = ("Topic: %s\nOriginal task: %s\nPeer proposals:\n%s\n"
                       "Critique the proposals, correct errors and give your revised answer in JSON." % (topic, prompt, peers))
            result = run_agent(conn, hive_id, ag["agent_id"], ask, provider=provider, chain=ag_chain,
                               max_tokens=max_tokens, allow_tools=(round_no == 1), signal=signal)
            entry = {k: result[k] for k in ("agent_id", "answer", "confidence", "rationale", "provider",
                                            "model", "simulated", "genuine_inference", "response_digest")}
            entry["round"] = round_no
            round_entries.append(entry)
        transcripts.extend(round_entries)
        proposals = round_entries
        if len({p["answer"].strip().lower() for p in proposals}) == 1 and round_no < rounds:
            break
    decision = hive.decide_consensus(conn, hive_id, topic,
                                     [{"agent_id": p["agent_id"], "answer": p["answer"],
                                       "confidence": p["confidence"], "provider": p["provider"],
                                       "simulated": p["simulated"], "evidence_digest": p["response_digest"]}
                                      for p in proposals])
    report = _independence_report(proposals)
    return {"topic": topic, "rounds": rounds, "decision": decision, "transcript": transcripts,
            "independence": report}


def verify_with_agent(conn, hive_id: str, task_id: str, verifier_agent_id: str, *,
                      provider=None, chain=None, producer_provenance: dict | None = None,
                      recompute=None, signal=None, max_tokens: int = 256) -> dict:
    """Independent AI verification by a different active Hive agent."""
    task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
    if task is None:
        raise hive.HiveError("task not found")
    if task["status"] != "completed":
        raise hive.HiveError("only completed tasks can be verified")
    if task["owner_agent_id"] == verifier_agent_id:
        raise hive.HiveError("producer cannot independently verify its own task")
    prompt = (
        "Verify the following completed Hive task result independently.\n"
        "Task: %s\nCapability: %s\nStored evidence digest: %s\nResult: %s\n"
        "Return JSON with answer ('verified' or 'rejected'), confidence (0..1), rationale (string). "
        "If you reject, explain concretely." % (
            task_id, task["capability"], task["evidence_digest"], str(task["result"])[:6000])
    )
    out = run_agent(conn, hive_id, verifier_agent_id, prompt, provider=provider, chain=chain,
                    max_tokens=max_tokens, allow_tools=False, signal=signal, task_id=task_id)
    verdict = str(out["answer"]).strip().lower()
    accepted = ("verified" in verdict or "approve" in verdict or "accept" in verdict) and "reject" not in verdict
    if not accepted:
        hive.remember(conn, hive_id, "verification", "task:%s:rejected" % task_id,
                      {"verifier": verifier_agent_id, "reason": out["rationale"][:1000],
                       "provider": out["provider"], "model": out["model"], "simulated": out["simulated"]},
                      confidence=out["confidence"], source_agent=verifier_agent_id)
        return {"task_id": task_id, "verified": False, "verdict": "rejected",
                "verifier": verifier_agent_id, "reason": out["rationale"], "simulated": out["simulated"],
                "genuine_inference": out["genuine_inference"], "provenance": out["provenance"]}
    verified = hive.verify_task(conn, hive_id, task_id, verifier_agent_id,
                                expected_evidence_digest=task["evidence_digest"], recompute=recompute)
    report = _independence_report([out], producer=producer_provenance)
    hive.remember(conn, hive_id, "verification", "task:%s:verified" % task_id,
                  {"verifier": verifier_agent_id, "producer": task["owner_agent_id"],
                   "independence": report, "provider": out["provider"], "model": out["model"]},
                  confidence=out["confidence"], source_agent=verifier_agent_id)
    return {**verified, "verdict": "verified", "verifier": verifier_agent_id, "reason": out["rationale"],
            "provider": out["provider"], "model": out["model"], "simulated": out["simulated"],
            "genuine_inference": out["genuine_inference"], "independence": report,
            "provenance": out["provenance"]}


def reflect(conn, hive_id: str, agent_id: str, outcome: str, details, *, provider=None, chain=None,
            signal=None, max_tokens: int = 256) -> dict:
    """Reflection / error correction: turn a success or failure into a durable lesson."""
    prompt = ("Reflect on this %s outcome and extract one concrete, reusable lesson and correction.\n"
              "Details: %s\nReturn JSON with lesson (string), next_action (string), confidence (0..1)."
              % (outcome, str(details)[:6000]))
    out = run_agent(conn, hive_id, agent_id, prompt, provider=provider, chain=chain,
                    max_tokens=max_tokens, allow_tools=False, signal=signal)
    key = "reflect:%s:%s" % (outcome, _now())
    rec = hive.remember(conn, hive_id, "lesson", key,
                        {"outcome": outcome, "lesson": out["answer"][:2000],
                         "rationale": out["rationale"][:1000], "provider": out["provider"],
                         "model": out["model"], "simulated": out["simulated"],
                         "genuine_inference": out["genuine_inference"]},
                        confidence=out["confidence"], source_agent=agent_id)
    return {"lesson_id": rec["id"], "duplicate": rec["duplicate"], "lesson": out["answer"],
            "provider": out["provider"], "model": out["model"], "simulated": out["simulated"],
            "genuine_inference": out["genuine_inference"]}


def learn_from_task(conn, hive_id: str, task_id: str, *, provider=None, chain=None, signal=None) -> dict:
    task = conn.execute("SELECT * FROM hive_tasks WHERE id = ? AND hive_id = ?", (task_id, hive_id)).fetchone()
    if task is None:
        raise hive.HiveError("task not found")
    agent_id = task["owner_agent_id"]
    if not agent_id:
        agents = hive.discover_agents(conn, hive_id)
        if not agents:
            raise hive.HiveError("no active agent available to reflect")
        agent_id = agents[0]["agent_id"]
    details = {"task_id": task_id, "status": task["status"], "capability": task["capability"],
               "evidence_digest": task["evidence_digest"], "result": str(task["result"])[:4000]}
    return reflect(conn, hive_id, agent_id, task["status"], details, provider=provider, chain=chain, signal=signal)


def qualification_status() -> dict:
    specs = resolve_provider_specs()
    safe_specs = [{"kind": s.get("kind"), "model": s.get("model", DEFAULT_FREE_MODELS.get(s.get("kind", ""), "default")),
                   "key_ref": ("env:" + (s.get("key_env") or CREDENTIAL_ENV.get(s.get("kind", ""), ""))) if not s.get("local") and s.get("kind") != "mock" else None,
                   "local": bool(s.get("local")), "free": bool(s.get("free")),
                   "fixture": bool(s.get("fixture") or s.get("simulated"))} for s in specs]
    configured = False
    for s in specs:
        if s.get("kind") == "mock":
            continue
        if s.get("fixture") or s.get("simulated"):
            continue
        if s.get("local"):
            configured = configured or bool(s.get("url"))
        else:
            env = s.get("key_env") or CREDENTIAL_ENV.get(s.get("kind", ""), "")
            configured = configured or bool(env and os.environ.get(env))
    return {"providers": safe_specs, "genuine_live_provider_configured": configured,
            "credential_refs": credential_status(),
            "note": ("Live provider chain configured" if configured else
                     "No authorised live provider credential/local model configured; "
                     "deterministic providers are labelled simulated.")}



def provider_readiness() -> dict:
    """Operator-facing provider diagnostics; never returns credential values."""
    status = qualification_status()
    rows = []
    for spec in status["providers"]:
        kind = spec.get("kind", "")
        if kind == "mock" or spec.get("fixture"):
            state = "simulated_fixture"
        elif spec.get("local"):
            state = "local_endpoint_configured_unverified" if spec.get("key_ref") is None else "local"
        else:
            ref = spec.get("key_ref") or ""
            env_name = ref.split("env:", 1)[-1] if ref.startswith("env:") else ""
            state = "credential_reference_present_unverified" if env_name and os.environ.get(env_name) else "credential_missing"
        rows.append({**spec, "status": state})
    blockers = []
    if not any(r["status"] in ("credential_reference_present_unverified", "local_endpoint_configured_unverified", "local")
               for r in rows):
        blockers.append("no authorised live provider credential reference or configured local endpoint")
    return {"schema": "ergynth.provider.readiness/1", "providers": rows,
            "credential_refs": status["credential_refs"],
            "genuine_live_provider_configured": status["genuine_live_provider_configured"],
            "status": "ready_for_live_probe" if status["genuine_live_provider_configured"] else "blocked_no_live_provider",
            "blockers": blockers,
            "note": "Presence of a credential reference does not prove authentication or availability; a live probe is required."}
