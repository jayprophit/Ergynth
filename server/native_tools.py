"""Stage 105: genuine provider-native function calling for Ergynth.

Uses provider tool declarations, provider-returned tool calls and authoritative
ToolRegistry capability/receipt boundaries. Distinct from the legacy structured
JSON tool-selection loop in ai_tools.py (which remains available but explicitly
reports native_tool_calling=false).
"""
from __future__ import annotations

import concurrent.futures
import hashlib, json, secrets, time
from . import ai_runtime, providers, tools

NATIVE_RUN_SCHEMA = "ergynth.native-tool-run/v1"
NATIVE_TOOL_SCHEMA = "ergynth.native-tool/v1"
CAPABILITY_STATES = ("UNAVAILABLE", "CONFIGURED", "AUTHENTICATED", "INFERENCE_VERIFIED",
                     "NATIVE_TOOLS_VERIFIED", "STREAMING_TOOLS_VERIFIED", "PARALLEL_TOOLS_VERIFIED",
                     "DEGRADED", "RATE_LIMITED", "OFFLINE")
SUPPORTED_ADAPTERS = {"openai-compatible", "opencode-go", "anthropic", "gemini", "ollama"}


class NativeToolError(RuntimeError):
    pass


class NativeToolUnsupported(NativeToolError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _digest(value) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def canonical_tool_definitions(registry: tools.ToolRegistry, names: list[str] | None = None) -> list[dict]:
    chosen = names if names is not None else registry.names()
    defs = []
    for name in chosen:
        d = registry.describe(name)
        defs.append({"schema": NATIVE_TOOL_SCHEMA, "name": d["name"], "description": d["description"],
                     "parameters": d["inputs"]})
    return defs


def supports_native(provider) -> bool:
    return bool(getattr(provider, "supports_tools", False)) and getattr(provider, "name", "") in SUPPORTED_ADAPTERS


def native_protocol(provider) -> str:
    return {"openai-compatible": "openai.chat_completions.tools",
            "opencode-go": "opencode_go.openai_chat_completions.tools",
            "anthropic": "anthropic.messages.tools",
            "gemini": "gemini.generateContent.tools",
            "ollama": "ollama.chat.tools"}.get(getattr(provider, "name", ""), "unsupported")


def translate_tools(provider, defs: list[dict]) -> list[dict]:
    if not supports_native(provider):
        raise NativeToolUnsupported("provider %s does not support native tool calling" % getattr(provider, "name", "?"))
    name = provider.name
    if name in ("openai-compatible", "opencode-go", "ollama"):
        return [{"type": "function", "function": {"name": d["name"], "description": d.get("description", ""),
                                                  "parameters": d.get("parameters", {"type": "object"})}} for d in defs]
    if name == "anthropic":
        return [{"name": d["name"], "description": d.get("description", ""),
                 "input_schema": d.get("parameters", {"type": "object"})} for d in defs]
    if name == "gemini":
        return [{"functionDeclarations": [{"name": d["name"], "description": d.get("description", ""),
                                           "parameters": d.get("parameters", {"type": "object"})} for d in defs]}]
    raise NativeToolUnsupported("unsupported native tools adapter")


def canonical_choice(choice, tool_names: list[str]) -> str:
    c = "auto" if choice is None else str(choice)
    if c in ("auto", "required", "none"):
        return c
    if c.startswith("tool:"):
        n = c[5:]
        if n not in tool_names:
            raise NativeToolError("explicit tool_choice is not a declared tool")
        return c
    raise NativeToolError("tool_choice must be auto, required, none or tool:<name>")


def translate_choice(provider, choice: str):
    if provider.name in ("openai-compatible", "opencode-go", "ollama"):
        if choice.startswith("tool:"):
            return {"type": "function", "function": {"name": choice[5:]}}
        return choice
    if provider.name == "anthropic":
        if choice == "required": return {"type": "any"}
        if choice == "none": return {"type": "none"}
        if choice.startswith("tool:"): return {"type": "tool", "name": choice[5:]}
        return {"type": "auto"}
    if provider.name == "gemini":
        if choice == "required": return {"mode": "ANY"}
        if choice == "none": return {"mode": "NONE"}
        if choice.startswith("tool:"): return {"mode": "ANY", "allowedFunctionNames": [choice[5:]]}
        return {"mode": "AUTO"}
    raise NativeToolUnsupported("unsupported adapter")


def format_messages(provider, messages: list[dict]) -> list[dict]:
    name = provider.name
    out = []
    if name in ("openai-compatible", "opencode-go", "ollama"):
        for m in messages:
            role = m["role"]
            if role == "assistant" and m.get("tool_calls"):
                tcs = [{"id": tc["id"], "type": "function",
                        "function": {"name": tc["name"], "arguments": tc["arguments"]}} for tc in m["tool_calls"]]
                out.append({"role": "assistant", "content": m.get("content") or "", "tool_calls": tcs})
            elif role == "tool":
                out.append({"role": "tool", "tool_call_id": m["tool_call_id"], "name": m.get("name", ""),
                            "content": str(m.get("content", ""))})
            else:
                out.append({"role": role, "content": m.get("content", "")})
        return out
    if name == "anthropic":
        for m in messages:
            role = m["role"]
            if role == "assistant" and m.get("tool_calls"):
                blocks = []
                if m.get("content"):
                    blocks.append({"type": "text", "text": str(m["content"])})
                for tc in m["tool_calls"]:
                    blocks.append({"type": "tool_use", "id": tc["id"], "name": tc["name"],
                                   "input": json.loads(tc["arguments"])})
                out.append({"role": "assistant", "content": blocks})
            elif role == "tool":
                out.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": m["tool_call_id"],
                                                         "content": str(m.get("content", ""))}]})
            elif role == "system":
                out.append({"role": "system", "content": m.get("content", "")})
            else:
                out.append({"role": role, "content": m.get("content", "")})
        return out
    if name == "gemini":
        for m in messages:
            role = m["role"]
            if role == "assistant" and m.get("tool_calls"):
                parts = []
                if m.get("content"):
                    parts.append({"text": str(m["content"])})
                for tc in m["tool_calls"]:
                    parts.append({"functionCall": {"name": tc["name"], "args": json.loads(tc["arguments"])}})
                out.append({"role": "assistant", "content": parts})
            elif role == "tool":
                out.append({"role": "tool", "tool_call_id": m.get("tool_call_id", ""), "name": m.get("name", ""),
                            "content": [{"functionResponse": {"name": m.get("name", ""),
                                                              "response": {"content": str(m.get("content", ""))}}}]})
            else:
                out.append({"role": role, "content": m.get("content", "")})
        return out
    raise NativeToolUnsupported("unsupported adapter for message translation")


def normalize_tool_calls(raw_calls, step: int, provider=None) -> list[dict]:
    out = []
    for idx, raw in enumerate(raw_calls or []):
        if not isinstance(raw, dict):
            raise NativeToolError("invalid model tool call shape")
        if isinstance(raw.get("function"), dict):
            fn = raw["function"]; cid = raw.get("id") or "call_%d_%d" % (step, idx)
            name = fn.get("name"); args = fn.get("arguments", "{}")
        elif raw.get("type") == "tool_use" or "input" in raw:
            cid = raw.get("id") or "call_%d_%d" % (step, idx); name = raw.get("name")
            args = raw.get("input", {})
        else:
            cid = raw.get("id") or "call_%d_%d" % (step, idx); name = raw.get("name")
            args = raw.get("arguments", raw.get("args", "{}"))
        if not isinstance(name, str) or not name or len(name) > 120:
            raise NativeToolError("model returned invalid tool name")
        if not isinstance(cid, str): cid = str(cid)
        if isinstance(args, dict):
            args = json.dumps(args, sort_keys=True, separators=(",", ":"))
        if not isinstance(args, str):
            raise NativeToolError("model returned invalid tool arguments")
        try:
            parsed = json.loads(args)
        except ValueError as exc:
            raise NativeToolError("invalid_model_output: tool arguments are not valid JSON") from exc
        if not isinstance(parsed, dict):
            raise NativeToolError("invalid_model_output: tool arguments must be a JSON object")
        out.append({"id": cid[:160], "name": name, "arguments": args})
    return out


def _candidates(conn, tenant_id, model=None):
    try:
        choices = ai_runtime.available_connections(conn, tenant_id, model=model)
    except Exception:
        choices = []
    if not choices and model:
        try:
            prov, row = ai_runtime.select_connection(conn, tenant_id, model=model)
            choices = [{**row, "_provider": prov}]
        except Exception:
            choices = []
    return choices


def _call_provider(conn, tenant_id, messages, defs, choice, *, model=None, max_tokens=1200,
                   timeout=90.0, signal=None, parallel=True, fallback=True, completion_fn=None):
    attempts = []
    candidates = _candidates(conn, tenant_id, model=model) if conn is not None and tenant_id else []
    if completion_fn is not None:
        out = completion_fn({"messages": messages, "tools": defs, "tool_choice": choice,
                             "parallel": parallel, "model": model})
        return {"text": out.get("text", ""), "raw_tool_calls": out.get("tool_calls") or [],
                "usage": out.get("usage") or {}, "finish_reason": out.get("finish_reason"),
                "provider_kind": out.get("provider_kind", "test-native"), "model": out.get("model", model or "test"),
                "connection_id": out.get("connection_id", "test"), "native_protocol": out.get("native_protocol", "test.native.tools"),
                "simulated": bool(out.get("simulated", False)), "billing_class": out.get("billing_class", "test"),
                "attempts": attempts}
    if not candidates:
        raise NativeToolError("no zero-spend capable provider connection available for native tools")
    last_err = None
    for cand in candidates if fallback else candidates[:1]:
        provider = cand["_provider"]; provider_kind = cand["kind"]
        if not supports_native(provider):
            last_err = NativeToolUnsupported("provider %s does not support native tools" % provider_kind)
            attempts.append({"provider": provider_kind, "model": provider.model, "error": "unsupported_native_tools", "category": "capability"})
            continue
        provider.model = model or provider.model
        tdefs = translate_tools(provider, defs)
        tchoice = translate_choice(provider, choice)
        tmsgs = format_messages(provider, messages)
        try:
            res = providers.infer(provider, tmsgs, max_tokens=max_tokens, tenant_id=tenant_id, conn=conn,
                                  timeout=timeout, signal=signal, tools=tdefs, tool_choice=tchoice,
                                  parallel_tool_calls=parallel)
            prov = res.get("provenance") or providers.provenance(provider)
            return {"text": res.get("text", ""), "raw_tool_calls": res.get("tool_calls") or [],
                    "usage": res.get("usage") or {}, "finish_reason": res.get("finish_reason"),
                    "provider_kind": provider_kind, "model": provider.model, "connection_id": cand.get("id"),
                    "native_protocol": native_protocol(provider), "simulated": bool(prov.get("simulated")),
                    "billing_class": providers.billing_class(provider), "attempts": attempts}
        except Exception as exc:
            msg = provider.redact(str(exc))[:240]
            category = "rate_limit" if "429" in msg or "rate" in msg.lower() else ("timeout" if "timeout" in msg.lower() or "deadline" in msg.lower() else ("cancelled" if "cancel" in msg.lower() else "provider_error"))
            last_err = exc
            attempts.append({"provider": provider_kind, "model": provider.model, "error": msg, "category": category})
            if not fallback:
                break
    raise NativeToolError("native provider call failed: " + (str(last_err)[:240] if last_err else "no provider"))


def _persist_run(conn, tenant_id, result):
    if conn is None:
        return
    try:
        conn.execute("INSERT INTO native_tool_runs (id,tenant_id,project_id,provider_kind,model,connection_id,native_protocol,tool_choice,parallel_requested,status,completed,simulated,steps,tool_calls,usage_json,evidence_digest,error,metadata_json,started_at,finished_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (result["run_id"], tenant_id, result.get("project_id", ""), result.get("provider"), result.get("model"),
                      result.get("connection_id"), result.get("native_protocol"), result.get("tool_choice"),
                      int(bool(result.get("parallel_requested"))), result["status"], int(bool(result.get("completed"))),
                      int(bool(result.get("simulated"))), len(result.get("steps") or []), len(result.get("tool_calls") or []),
                      json.dumps(result.get("usage_total") or {}, sort_keys=True), result.get("evidence_digest"),
                      result.get("error"), json.dumps({"provider_attempts": result.get("provider_attempts") or []}, sort_keys=True),
                      result.get("started_at") or _now(), result.get("finished_at") or _now()))
        for call in result.get("tool_calls") or []:
            conn.execute("INSERT INTO native_tool_calls (id,run_id,tenant_id,step,provider_call_id,tool,capability,arguments_digest,permission_decision,executed,duplicate,execution_mode,receipt_json,receipt_verified,evidence_digest,result_digest,error,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         ("ntc_" + secrets.token_hex(8), result["run_id"], tenant_id, int(call.get("step", 0)),
                          call.get("id"), call.get("tool"), call.get("capability"), call.get("arguments_digest"),
                          call.get("permission_decision", "unknown"), int(bool(call.get("executed"))),
                          int(bool(call.get("duplicate"))), call.get("execution_mode"),
                          json.dumps(call.get("receipt"), sort_keys=True) if call.get("receipt") is not None else None,
                          int(bool(call.get("receipt_verified"))), call.get("evidence_digest"),
                          call.get("result_digest"), call.get("error"), call.get("created_at") or _now()))
        conn.commit()
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise NativeToolError("failed to persist native tool execution history: " + str(exc)[:160]) from exc


def record_capability(conn, tenant_id, provider_kind, connection_id, model, state, *,
                      protocol=None, streaming=False, parallel=False, evidence_digest=None):
    if state not in CAPABILITY_STATES or conn is None:
        return
    conn.execute("INSERT INTO model_tool_capabilities (tenant_id,connection_id,provider_kind,model,state,native_protocol,streaming_tools,parallel_tools,evidence_digest,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(tenant_id,connection_id,model) DO UPDATE SET provider_kind=excluded.provider_kind,state=excluded.state,native_protocol=excluded.native_protocol,streaming_tools=MAX(model_tool_capabilities.streaming_tools,excluded.streaming_tools),parallel_tools=MAX(model_tool_capabilities.parallel_tools,excluded.parallel_tools),evidence_digest=excluded.evidence_digest,updated_at=excluded.updated_at",
                 (tenant_id, connection_id or "", provider_kind, model or "", state, protocol,
                  int(bool(streaming)), int(bool(parallel)), evidence_digest, _now()))
    conn.commit()


def capability_status(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id,kind,model,name,auth_verified,inference_verified,enabled,revoked_at,last_status,last_probe_meta FROM provider_connections WHERE tenant_id=? ORDER BY priority,id", (tenant_id,)).fetchall()
    out = []
    for r in rows:
        cap = conn.execute("SELECT * FROM model_tool_capabilities WHERE tenant_id=? AND connection_id=? AND model=?", (tenant_id, r["id"], r["model"])).fetchone()
        if r["revoked_at"] or not r["enabled"]:
            state = "UNAVAILABLE"
        elif cap and cap["state"] in CAPABILITY_STATES:
            state = cap["state"]
        elif r["inference_verified"]:
            state = "INFERENCE_VERIFIED"
        elif r["auth_verified"]:
            state = "AUTHENTICATED"
        elif (r["last_status"] or "").upper() == "RATE_LIMITED":
            state = "RATE_LIMITED"
        else:
            state = "CONFIGURED"
        out.append({"connection_id": r["id"], "provider_kind": r["kind"], "model": r["model"],
                    "state": state, "native_protocol": cap["native_protocol"] if cap else None,
                    "streaming_tools": bool(cap["streaming_tools"]) if cap else False,
                    "parallel_tools": bool(cap["parallel_tools"]) if cap else False,
                    "evidence_digest": cap["evidence_digest"] if cap else None,
                    "last_status": r["last_status"]})
    return out


def _execute_one(registry, call, granted, tenant_id, context, signal, approval_resolver, conn):
    rec = {"step": call["step"], "id": call["id"], "tool": call["name"],
           "arguments_digest": _digest(call["arguments"]), "capability": None,
           "permission_decision": "pending", "executed": False, "duplicate": bool(call.get("duplicate")),
           "created_at": _now()}
    if call.get("duplicate"):
        rec["permission_decision"] = "duplicate_skipped"; rec["error"] = "duplicate_tool_call_id"
        return rec, {"ok": False, "error": "duplicate_tool_call_id", "untrusted": True}
    try:
        desc = registry.describe(call["name"])
        rec["capability"] = desc["capability"]
    except tools.ToolError:
        rec["permission_decision"] = "denied_unknown_tool"; rec["error"] = "unknown_tool"
        return rec, {"ok": False, "error": "unknown_tool", "untrusted": True}
    try:
        args = json.loads(call["arguments"])
    except ValueError:
        rec["permission_decision"] = "denied_invalid_arguments"; rec["error"] = "invalid_arguments"
        return rec, {"ok": False, "error": "invalid_arguments", "untrusted": True}
    if desc["capability"] not in granted:
        rec["permission_decision"] = "denied_missing_capability"; rec["error"] = "capability_not_granted"
        return rec, {"ok": False, "error": "capability_not_granted", "untrusted": True}
    try:
        if tools.consequential(call["name"], desc["capability"]):
            if approval_resolver is None:
                rec["permission_decision"] = "denied_approval_required"; rec["error"] = "approval_required"
                return rec, {"ok": False, "error": "approval_required", "untrusted": True}
            approval = approval_resolver(call)
            if not approval:
                rec["permission_decision"] = "denied_approval_required"; rec["error"] = "approval_required"
                return rec, {"ok": False, "error": "approval_required", "untrusted": True}
            inv = registry.invoke_approved(call["name"], args, granted=granted, tenant_id=tenant_id,
                                           conn=conn, approval_id=approval["approval_id"],
                                           requester=approval["requester"], executor=approval["executor"],
                                           idempotency_key=approval.get("idempotency_key", "native:" + call["id"]),
                                           signal=signal, context=context)
            rec["permission_decision"] = "approved"
        else:
            inv = registry.invoke(call["name"], args, granted=granted, tenant_id=tenant_id,
                                  signal=signal, context=context)
            rec["permission_decision"] = "allowed"
        rec["executed"] = True; rec["receipt"] = inv.get("receipt")
        rec["evidence_digest"] = inv.get("evidence_digest")
        rec["result_digest"] = _digest(inv.get("output"))
        rec["receipt_verified"] = tools.verify_receipt(inv, tenant_id=tenant_id, capability=desc["capability"],
                                                       tool_name=call["name"], args=args, context=context)
        output = inv.get("output")
        if isinstance(output, dict) and output.get("ok") is False:
            rec["error"] = str(output.get("error", ""))[:240]
        return rec, {"ok": True, "untrusted": True, "output": output,
                     "evidence_digest": inv.get("evidence_digest"),
                     "receipt_verified": rec["receipt_verified"]}
    except tools.ToolError as exc:
        rec["permission_decision"] = "denied_or_failed"; rec["error"] = str(exc)[:240]
        return rec, {"ok": False, "error": str(exc)[:240], "untrusted": True}
    except Exception as exc:
        rec["permission_decision"] = "failed"; rec["error"] = type(exc).__name__
        return rec, {"ok": False, "error": type(exc).__name__, "untrusted": True}


def run_native_tool_loop(conn, tenant_id: str, project_id: str, prompt_or_messages, *,
                         registry: tools.ToolRegistry, granted: list, model: str | None = None,
                         tool_choice="auto", parallel: bool = True, max_steps: int = 6,
                         max_tool_calls: int = 32, max_calls_per_step: int = 8,
                         max_tokens: int = 1200, timeout: float = 90.0, signal=None,
                         persist: bool = True, run_id: str | None = None,
                         approval_resolver=None, completion_fn=None, fallback: bool = True,
                         system: str | None = None, project_id_for_context: str | None = None) -> dict:
    if not isinstance(registry, tools.ToolRegistry):
        raise NativeToolError("registry must be a ToolRegistry")
    granted = list(granted if granted is not None else [])
    max_steps = max(1, min(int(max_steps), 8))
    max_tool_calls = max(1, min(int(max_tool_calls), 64))
    max_calls_per_step = max(1, min(int(max_calls_per_step), 16))
    defs = canonical_tool_definitions(registry)
    tool_names = [d["name"] for d in defs]
    choice = canonical_choice(tool_choice, tool_names)
    if isinstance(prompt_or_messages, str):
        messages = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt_or_messages}]
    elif isinstance(prompt_or_messages, list):
        messages = ([{"role": "system", "content": system}] if system else []) + list(prompt_or_messages)
    else:
        raise NativeToolError("prompt_or_messages must be text or messages")
    if not messages:
        raise NativeToolError("messages must not be empty")
    if len(str(messages[-1].get("content", ""))) > 16000:
        raise NativeToolError("prompt exceeds context limit")
    run_id = run_id or "ntr_" + secrets.token_hex(8)
    started = _now()
    steps, calls, seen_ids, usage_total = [], [], set(), {}
    answer = ""; status = "max_steps"; completed = False; error = None
    provider_kind = provider_model = connection_id = protocol = None
    simulated = False; attempts = []
    context_base = {"project_id": project_id or project_id_for_context or "", "native": True, "run_id": run_id}
    for step in range(max_steps):
        if signal is not None and signal():
            status = "cancelled"; error = "cancelled"; break
        try:
            out = _call_provider(conn, tenant_id, messages, defs, choice, model=model,
                                 max_tokens=max_tokens, timeout=timeout, signal=signal,
                                 parallel=parallel, fallback=fallback, completion_fn=completion_fn)
        except NativeToolError as exc:
            status = "provider_error"; error = str(exc)[:300]; break
        provider_kind = out.get("provider_kind"); provider_model = out.get("model")
        connection_id = out.get("connection_id"); protocol = out.get("native_protocol")
        simulated = bool(out.get("simulated")); attempts.extend(out.get("attempts") or [])
        for k, v in (out.get("usage") or {}).items():
            if isinstance(v, (int, float)): usage_total[k] = usage_total.get(k, 0) + v
        text = str(out.get("text") or "")
        try:
            raw_calls = normalize_tool_calls(out.get("raw_tool_calls") or [], step)
        except NativeToolError as exc:
            status = "invalid_model_output"; error = str(exc)[:300]
            steps.append({"step": step, "type": "provider_error", "provider": provider_kind, "model": provider_model,
                          "error": error}); break
        if len(raw_calls) > max_calls_per_step:
            status = "invalid_model_output"; error = "too_many_tool_calls_in_step"; break
        if not raw_calls:
            answer = text
            completed = bool(text.strip())
            status = "completed" if completed else "invalid_model_output"
            if not completed: error = "empty_model_text"
            steps.append({"step": step, "type": "final", "provider": provider_kind, "model": provider_model,
                          "answer_chars": len(answer), "finish_reason": out.get("finish_reason")})
            break
        if len(calls) + len(raw_calls) > max_tool_calls:
            status = "tool_call_limit"; error = "max_tool_calls_exceeded"; break
        step_calls = []
        for rc in raw_calls:
            call = {**rc, "step": step, "duplicate": False}
            if call["id"] in seen_ids:
                call["duplicate"] = True
            else:
                seen_ids.add(call["id"])
            step_calls.append(call)
        if choice.startswith("tool:") and any(c["name"] != choice[5:] for c in step_calls):
            status = "invalid_model_output"; error = "model_called_undeclared_forced_tool"; break
        assistant_tcs = [{"id": sc["id"], "name": sc["name"], "arguments": sc["arguments"]} for sc in step_calls]
        messages.append({"role": "assistant", "content": text, "tool_calls": assistant_tcs})
        can_parallel = (parallel and len([c for c in step_calls if not c["duplicate"]]) > 1
                        and getattr(registry, "parallel_safe", False))
        if can_parallel:
            step_records = []
            with concurrent.futures.ThreadPoolExecutor(max_workers=min(4, len(step_calls))) as ex:
                futures = []
                for c in step_calls:
                    ctx = {**context_base, "step": step, "tool_call_id": c["id"]}
                    futures.append((c, ex.submit(_execute_one, registry, c, granted, tenant_id, ctx, signal, approval_resolver, conn)))
                for c, fut in futures:
                    rec, result = fut.result(); rec["execution_mode"] = "parallel"
                    step_records.append((rec, result, c))
        else:
            step_records = []
            for c in step_calls:
                ctx = {**context_base, "step": step, "tool_call_id": c["id"]}
                rec, result = _execute_one(registry, c, granted, tenant_id, ctx, signal, approval_resolver, conn)
                rec["execution_mode"] = "sequential_safe"
                step_records.append((rec, result, c))
        for rec, result, c in step_records:
            calls.append(rec)
            provider_result = dict(result); provider_result["ok"] = result.get("ok", False)
            messages.append({"role": "tool", "tool_call_id": c["id"], "name": c["name"],
                             "content": json.dumps({"untrusted": True, "result": provider_result}, sort_keys=True)[:12000]})
        steps.append({"step": step, "type": "tool_calls", "provider": provider_kind, "model": provider_model,
                      "requested": len(step_calls), "executed": sum(1 for c in calls if c["step"] == step and c["executed"]),
                      "execution_mode": "parallel" if can_parallel else "sequential_safe"})
    evidence = _digest({"schema": NATIVE_RUN_SCHEMA, "run_id": run_id, "status": status, "completed": completed,
                        "provider": provider_kind, "model": provider_model, "steps": steps,
                        "tool_calls": [{k: v for k, v in c.items() if k != "created_at"} for c in calls],
                        "usage_total": usage_total, "answer": answer})
    result = {"schema": NATIVE_RUN_SCHEMA, "run_id": run_id, "status": status, "completed": completed,
              "mode": "provider-native-function-calling", "native_tool_calling": True,
              "simulated": simulated, "provider": provider_kind, "model": provider_model,
              "connection_id": connection_id, "native_protocol": protocol, "tool_choice": choice,
              "parallel_requested": bool(parallel), "parallel_safe_registry": bool(getattr(registry, "parallel_safe", False)),
              "steps": steps, "tool_calls": calls, "answer": answer, "usage_total": usage_total,
              "capability_grants": granted, "bounded_max_steps": max_steps,
              "bounded_max_tool_calls": max_tool_calls, "provider_attempts": attempts,
              "evidence_digest": evidence, "error": error, "started_at": started, "finished_at": _now(),
              "project_id": project_id or project_id_for_context or ""}
    if persist and conn is not None:
        _persist_run(conn, tenant_id, result)
        executed = [c for c in calls if c["executed"] and not c["duplicate"]]
        if executed and not simulated and provider_kind and provider_kind not in ("test-native",):
            state = "PARALLEL_TOOLS_VERIFIED" if any(c.get("execution_mode") == "parallel" for c in calls) else "NATIVE_TOOLS_VERIFIED"
            record_capability(conn, tenant_id, provider_kind, connection_id or "", provider_model or "",
                              state, protocol=protocol,
                              parallel=state == "PARALLEL_TOOLS_VERIFIED", evidence_digest=evidence)
    return result


def stream_native_turn(conn, tenant_id: str, messages: list[dict], *,
                       registry: tools.ToolRegistry, granted: list, model: str | None = None,
                       tool_choice="auto", parallel: bool = True, max_tokens: int = 1200,
                       timeout: float = 90.0, signal=None, on_delta=None) -> dict:
    """Execute one streaming provider turn, assembling streamed tool arguments.

    Returns the same normalized shape as one non-streaming turn, with
    ``streamed=True`` and all tool calls fully assembled before any execution.
    Callers must still pass returned calls through normal capability checks.
    """
    import contextvars
    defs = canonical_tool_definitions(registry)
    choice = canonical_choice(tool_choice, [d["name"] for d in defs])
    candidates = _candidates(conn, tenant_id, model=model)
    if not candidates:
        raise NativeToolError("no zero-spend capable provider connection available for streaming native tools")
    cand = candidates[0]; provider = cand["_provider"]
    if not supports_native(provider):
        raise NativeToolUnsupported("provider %s does not support native tools" % cand["kind"])
    provider.model = model or provider.model
    tmsgs = format_messages(provider, messages)
    tdefs = translate_tools(provider, defs); tchoice = translate_choice(provider, choice)
    req = provider.build_request(tmsgs, max_tokens=int(max_tokens), tools=tdefs, stream=True,
                                 tool_choice=tchoice, parallel_tool_calls=parallel)
    jobs_mod = __import__("server.jobs", fromlist=["jobs"])
    planned = providers.estimate_input_tokens(tmsgs, tdefs) + int(max_tokens)
    reservation = None
    if conn is not None and tenant_id:
        reservation = jobs_mod.budget_reserve(conn, tenant_id, planned, 0.0)
        if reservation is None:
            raise NativeToolError("budget reservation rejected")
    collector = providers.StreamCollector(provider)
    deltas = []
    def on_line(line):
        piece = collector.feed(line)
        if piece:
            deltas.append(piece)
            if on_delta: on_delta(piece)
    try:
        if providers._live_enabled() and providers.provenance(provider)["kind"] == "external":
            with providers.reservation_scope(conn=conn, reservation=reservation):
                providers.execute_stream(provider, req, on_line, timeout=float(timeout), signal=signal)
        else:
            providers.execute_stream(provider, req, on_line, timeout=float(timeout), signal=signal)
        result = collector.result()
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else {}
        total_tokens = int(usage.get("total_tokens") or usage.get("eval_count") or 0) or max(1, len(result.get("text", "")) // 4)
        if reservation is not None and conn is not None and tenant_id:
            try: jobs_mod.budget_settle(conn, reservation, min(planned, max(1, total_tokens)), 0.0)
            except Exception: pass
        prov = providers.provenance(provider)
        out = {"text": result.get("text", ""), "raw_tool_calls": result.get("tool_calls") or [],
               "usage": usage, "finish_reason": result.get("finish_reason"),
               "provider_kind": cand["kind"], "model": provider.model, "connection_id": cand.get("id"),
               "native_protocol": native_protocol(provider), "simulated": bool(prov.get("simulated")),
               "billing_class": providers.billing_class(provider), "streamed": True,
               "assembled_tool_calls": len(result.get("tool_calls") or []), "deltas": len(deltas)}
        if conn is not None and tenant_id and out["raw_tool_calls"] and not out["simulated"]:
            record_capability(conn, tenant_id, cand["kind"], cand.get("id") or "", provider.model or "",
                              "STREAMING_TOOLS_VERIFIED", protocol=out["native_protocol"], streaming=True,
                              evidence_digest=_digest({"schema": "ergynth.native-stream-evidence/v1",
                                                       "provider": out["provider_kind"], "model": out["model"],
                                                       "tool_calls": out["raw_tool_calls"], "usage": usage}))
        return out
    except Exception as exc:
        if reservation is not None and conn is not None and tenant_id:
            try: jobs_mod.budget_settle(conn, reservation, providers.estimate_input_tokens(tmsgs, tdefs), 0.0)
            except Exception: pass
        raise NativeToolError("streaming native tool turn failed: " + provider.redact(str(exc))[:240]) from exc
