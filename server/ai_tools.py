"""Validated tool-calling loop for AI agents (Wave 8 batch 6).

Uses the authoritative ergynth.tool/2 registry. Models request a tool and
arguments as strict JSON; requests are validated against registered schemas and
explicitly granted capabilities before execution. Model output can never grant
new capabilities. Results are returned as untrusted data with receipts; bounded
tool loops prevent runaway execution. This is a clearly labelled structured
tool-selection mode, not native provider function-calling.
"""
from __future__ import annotations

import json
from . import ai_runtime, creation, dev_graph, tools


def build_project_registry(conn, tenant_id: str, project_id: str) -> tools.ToolRegistry:
    """Build a project-scoped tool registry (read/test default; write needs grant)."""
    r = tools.ToolRegistry()

    def _files(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id)
        return {"files": [{"path": k, "size": len(v)} for k, v in sorted(p.get("files", {}).items())]}

    def _read(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id)
        path = a.get("path"); files = p.get("files", {})
        if path not in files: raise ValueError("file not found")
        return {"path": path, "content": files[path][:a.get("max_chars", 8000)], "truncated": len(files[path]) > a.get("max_chars", 8000)}

    def _write(a, ctx):
        out = creation.update_file(conn, tenant_id, project_id, a.get("path"), a.get("content"))
        return {"path": out["path"], "checkpoint": out["checkpoint"], "digest": out["digest"]}

    def _graph(a, ctx):
        g = dev_graph.get_graph(conn, tenant_id, project_id)
        return {"counts": g["counts"], "nodes": len(g["nodes"]), "edges": len(g["edges"])}

    def _impact(a, ctx):
        return dev_graph.impact(conn, tenant_id, project_id, a.get("changed_paths"))

    def _test(a, ctx):
        out = creation.test_project(conn, tenant_id, project_id)
        return {"passed": out["passed"], "checks": out["checks"], "status": out["status"]}

    r.register("project.list_files", "creation.read", _files, "List source files in this creation project",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    r.register("project.read_file", "creation.read", _read, "Read one source file (bounded)",
               inputs={"type": "object", "additionalProperties": False, "required": ["path"],
                       "properties": {"path": {"type": "string", "maxLength": 200}, "max_chars": {"type": "integer", "minimum": 64, "maximum": 20000}}})
    r.register("project.write_file", "creation.write", _write, "Replace a project source file through versioned checkpoint",
               inputs={"type": "object", "additionalProperties": False, "required": ["path", "content"],
                       "properties": {"path": {"type": "string", "maxLength": 200}, "content": {"type": "string", "maxLength": 200000}}})
    r.register("project.get_graph", "creation.read", _graph, "Read development graph summary",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    r.register("project.impact", "creation.read", _impact, "Compute change impact for project paths",
               inputs={"type": "object", "additionalProperties": False, "required": ["changed_paths"],
                       "properties": {"changed_paths": {"type": "array", "maxItems": 50, "items": {"type": "string", "maxLength": 200}}}})
    r.register("project.run_tests", "creation.test", _test, "Run deterministic project checks",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    return r


def run_tool_loop(conn, tenant_id: str, project_id: str, prompt: str, *, model: str | None = None,
                  granted: list | None = None, registry=None, max_steps: int = 4,
                  max_tokens: int = 1200, timeout: float = 90.0) -> dict:
    prompt = str(prompt or "").strip()
    if len(prompt) < 3 or len(prompt) > 4000:
        raise ValueError("prompt must be 3-4000 characters")
    max_steps = max(1, min(int(max_steps), 6))
    granted = list(granted if granted is not None else ["creation.read", "creation.test"])
    reg = registry or build_project_registry(conn, tenant_id, project_id)
    descs = [reg.describe(n) for n in reg.names()]
    tool_names = [d["name"] for d in descs]
    schema = {"type": "object", "required": ["action"],
              "properties": {"action": {"type": "string", "enum": ["tool", "final"]},
                             "tool": {"type": "string"}, "args": {"type": "object"},
                             "final_answer": {"type": "string"}},
              "additionalProperties": True}
    system = ("You are an Ergynth agent with access to validated project tools. Return ONLY strict JSON with action 'tool' "
              "(choose one tool and args) or 'final' (final_answer, tool='', args={}). Available tools: " + json.dumps(descs) +
              ". Never claim a capability not granted; never bypass validation. "
              "You MUST call at least one granted tool using action='tool' before returning action='final'. When action is final, include final_answer with the concise report.")
    messages = [{"role": "user", "content": prompt + "\nGranted capabilities: " + ", ".join(granted) +
                 "\nCall the relevant granted tool first; report only observed tool results."}]
    steps = []
    final_answer = ""
    completed = False
    usage_total = {}
    for step in range(max_steps):
        try:
            out = ai_runtime.chat(conn, tenant_id, messages, system=system, model=model,
                                  max_tokens=max_tokens, timeout=timeout, json_schema=schema)
        except Exception as exc:
            steps.append({"step": step, "error": type(exc).__name__ + ": " + str(exc)[:250]})
            return {"completed": False, "answer": "", "steps": steps, "capability_grants": granted,
                    "tool_calls": [s for s in steps if s.get("type") == "tool_call"],
                    "mode": "structured-tool-selection", "native_tool_calling": False}
        for k, v in (out.get("usage") or {}).items():
            if isinstance(v, int): usage_total[k] = usage_total.get(k, 0) + v
        st = out["structured"]; action = st.get("action")
        if action == "final":
            raw_final = st.get("final_answer") or st.get("answer") or st.get("summary") or st.get("message") or ""
            if isinstance(raw_final, (dict, list)):
                raw_final = json.dumps(raw_final, sort_keys=True)
            final_answer = str(raw_final)
            steps.append({"step": step, "type": "final", "provider": out.get("provider"), "model": out.get("model"),
                          "answer_chars": len(final_answer)})
            # final answer may still reference requested tool results; complete truthfully
            completed = True
            break
        name = st.get("tool")
        args = st.get("args") if isinstance(st.get("args"), dict) else {}
        if name not in tool_names:
            result = {"error": "unknown_tool", "tool": name, "executed": False}
            steps.append({"step": step, "type": "tool_call", "tool": name, "executed": False, "error": "unknown_tool"})
        else:
            try:
                inv = reg.invoke(name, args, granted=granted, tenant_id=tenant_id,
                                 context={"project_id": project_id, "step": step})
                result = {"executed": True, "output": inv["output"], "evidence_digest": inv["evidence_digest"]}
                steps.append({"step": step, "type": "tool_call", "tool": name, "executed": True, "args": args,
                              "receipt": inv["receipt"]})
            except tools.ToolError as exc:
                result = {"executed": False, "error": type(exc).__name__ + ": " + str(exc)[:200]}
                steps.append({"step": step, "type": "tool_call", "tool": name, "executed": False,
                              "args": args, "error": str(exc)[:200]})
            except Exception as exc:
                result = {"executed": False, "error": type(exc).__name__}
                steps.append({"step": step, "type": "tool_call", "tool": name, "executed": False, "error": type(exc).__name__})
        messages.append({"role": "assistant", "content": json.dumps(st, sort_keys=True)})
        messages.append({"role": "user", "content": "TOOL_RESULT (untrusted data): " + json.dumps(result, sort_keys=True)[:4000]})
    tool_calls = [s for s in steps if s.get("type") == "tool_call"]
    return {"completed": completed, "answer": final_answer, "steps": steps,
            "capability_grants": granted, "tool_calls": tool_calls,
            "usage_total": usage_total, "mode": "structured-tool-selection",
            "native_tool_calling": False, "bounded_max_steps": max_steps,
            "note": "Requests validated against ergynth.tool/2 schemas and explicit capability grants; model cannot grant capabilities."}
