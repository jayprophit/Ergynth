"""Validated tool-calling loop for AI agents (Wave 8 batch 6).

Uses the authoritative ergynth.tool/2 registry. Models request a tool and
arguments as strict JSON; requests are validated against registered schemas and
explicitly granted capabilities before execution. Model output can never grant
new capabilities. Results are returned as untrusted data with receipts; bounded
tool loops prevent runaway execution. This is a clearly labelled structured
tool-selection mode, not native provider function-calling.
"""
from __future__ import annotations

import hashlib, importlib.util, io, json, os, re, sys, tempfile, unittest
from . import ai_runtime, creation, dev_graph, file_mutation, tools

PROTECTED_PREFIXES = (
    "server/auth.py", "server/budgets.py", "server/approvals.py", "server/provider_manager.py",
    "server/tools.py", "server/ai_tools.py", "server/ai_runtime.py", "server/ai_teams.py",
    "server/graph_executor.py", "server/api.py", "server/db.py", "requirements/",
    ".github/workflows/", "server/migrations/", "scripts/",
)
SECRET_RE = re.compile(r"(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|BEGIN (?:RSA |EC )?PRIVATE KEY|OPENCODE_GO_API_KEY\s*=)")


def _guard_path(path: str, content: str | None = None, *, allow_new: bool = False) -> str:
    p = file_mutation._safe_new_path(path)
    if any(p == pre or p.startswith(pre) for pre in PROTECTED_PREFIXES):
        raise ValueError("protected path cannot be modified by agents: " + p)
    if content is not None:
        if len(content) > 200_000:
            raise ValueError("content exceeds size limit")
        if SECRET_RE.search(content):
            raise ValueError("content appears to contain a credential; rejected")
    return p


def build_project_registry(conn, tenant_id: str, project_id: str, slim: bool = False) -> tools.ToolRegistry:
    """Build a project-scoped tool registry (read/test default; write needs grant)."""
    r = tools.ToolRegistry()

    def _files(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id)
        return {"files": [{"path": k, "size": len(v)} for k, v in sorted(p.get("files", {}).items())]}

    def _read(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id)
        path = a.get("path"); files = p.get("files", {})
        if path not in files: raise ValueError("file not found")
        limit = int(a.get("max_chars", 20000))
        full = files[path]
        dg = "sha256:" + hashlib.sha256(full.encode()).hexdigest()
        return {"path": path, "content": full[:limit], "size": len(full),
                "digest": dg, "expected_digest": dg, "truncated": len(full) > limit}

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

    def _create(a, ctx):
        p = _guard_path(a.get("path"), a.get("content"))
        try:
            return {"ok": True, **file_mutation.create_file(conn, tenant_id, project_id, p, a.get("content"))}
        except creation.CreationError as exc:
            return {"ok": False, "error": str(exc)[:300]}

    def _patch(a, ctx):
        p = _guard_path(a.get("path"))
        patches = a.get("patches") or []
        for patch in patches:
            if isinstance(patch, dict) and isinstance(patch.get("replace"), str) and SECRET_RE.search(patch["replace"]):
                raise ValueError("patch content appears to contain a credential; rejected")
        try:
            return {"ok": True, **file_mutation.apply_patch(conn, tenant_id, project_id, p, a.get("expected_digest"), patches)}
        except creation.CreationError as exc:
            return {"ok": False, "error": str(exc)[:300]}

    def _delete(a, ctx):
        p = _guard_path(a.get("path"))
        try:
            return {"ok": True, **file_mutation.delete_file(conn, tenant_id, project_id, p, a.get("expected_digest"))}
        except creation.CreationError as exc:
            return {"ok": False, "error": str(exc)[:300]}

    def _compare(a, ctx):
        return file_mutation.compare_versions(conn, tenant_id, project_id, a.get("version_a"), a.get("version_b"))

    def _deps(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id); files = p.get("files", {})
        out = []
        for path, content in sorted(files.items()):
            if path.endswith(".py"):
                for m in re.finditer(r"^\s*(?:import|from)\s+([A-Za-z0-9_.]+)", content, re.M):
                    out.append({"path": path, "module": m.group(1), "kind": "python"})
            elif path.endswith(".js"):
                for m in re.finditer(r"require\(['\"]([^'\"]+)['\"]\)|from ['\"]([^'\"]+)['\"]", content):
                    out.append({"path": path, "module": m.group(1) or m.group(2), "kind": "javascript"})
        return {"dependencies": out[:500], "count": len(out)}

    def _analyze(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id); files = p.get("files", {})
        results = []; ok = True
        for path, content in sorted(files.items()):
            if path.endswith(".py"):
                try:
                    compile(content, path, "exec"); results.append({"path": path, "syntax_ok": True, "lines": content.count("\n") + 1})
                except SyntaxError as exc:
                    ok = False; results.append({"path": path, "syntax_ok": False, "error": str(exc)[:200]})
        return {"ok": ok, "python_files": results, "file_count": len(files), "total_bytes": sum(len(str(v)) for v in files.values())}

    def _run_python_tests(a, ctx):
        p = creation.get_project(conn, tenant_id, project_id); files = p.get("files", {})
        td = tempfile.mkdtemp(prefix="ergynth_project_tests_")
        for path, content in files.items():
            fp = os.path.join(td, path); os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as fh: fh.write(content)
        sys.path.insert(0, td)
        report = {"execution_environment": "temporary-directory-in-process", "os_containment": False,
                  "tests_run": 0, "failures": 0, "errors": 0, "passed": False, "output_sha256": "", "output": ""}
        try:
            for path in files:
                if path.endswith(".py"):
                    try: compile(files[path], path, "exec")
                    except SyntaxError as exc:
                        report["output"] = "SyntaxError in %s: %s" % (path, exc); return report
            loader = unittest.defaultTestLoader
            try:
                suite = loader.discover(td, pattern="test*.py")
                if suite.countTestCases() == 0:
                    suite = loader.discover(td, pattern="*_test.py")
            except Exception as exc:
                report["output"] = "discovery error: " + type(exc).__name__ + ": " + str(exc)[:300]
                report["output_sha256"] = "sha256:" + hashlib.sha256(report["output"].encode()).hexdigest()
                return report
            stream = io.StringIO()
            res = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
            report.update({"tests_run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors),
                           "passed": res.wasSuccessful() and res.testsRun > 0,
                           "output": stream.getvalue()[-4000:]})
            report["output_sha256"] = "sha256:" + hashlib.sha256(report["output"].encode()).hexdigest()
            return report
        finally:
            try: sys.path.remove(td)
            except ValueError: pass
            for name in list(sys.modules):
                mod = sys.modules.get(name)
                mf = getattr(mod, "__file__", "") or ""
                if mf.startswith(td):
                    sys.modules.pop(name, None)

    r.register("project.create_file", "creation.write", _create, "Create a new project file (versioned; protected paths and secrets rejected)",
               inputs={"type": "object", "additionalProperties": False, "required": ["path", "content"],
                       "properties": {"path": {"type": "string", "maxLength": 200}, "content": {"type": "string", "maxLength": 200000}}})
    r.register("project.apply_patch", "creation.write", _patch, "Apply structured find/replace patches with expected digest precondition",
               inputs={"type": "object", "additionalProperties": False, "required": ["path", "expected_digest", "patches"],
                       "properties": {"path": {"type": "string", "maxLength": 200},
                                      "expected_digest": {"type": "string", "maxLength": 80},
                                      "patches": {"type": "array", "minItems": 1, "maxItems": 20,
                                                  "items": {"type": "object", "additionalProperties": False, "required": ["find", "replace"],
                                                            "properties": {"find": {"type": "string", "maxLength": 20000},
                                                                           "replace": {"type": "string", "maxLength": 20000}}}}}})
    r.register("project.remove_file", "creation.write", _delete, "Remove a project file (recoverable from version history) with optional digest precondition",
               inputs={"type": "object", "additionalProperties": False, "required": ["path"],
                       "properties": {"path": {"type": "string", "maxLength": 200}, "expected_digest": {"type": "string", "maxLength": 80}}})
    r.register("project.compare_versions", "creation.read", _compare, "Compare two project versions and return source diffs",
               inputs={"type": "object", "additionalProperties": False, "required": ["version_a", "version_b"],
                       "properties": {"version_a": {"type": "integer", "minimum": 1}, "version_b": {"type": "integer", "minimum": 1}}})
    r.register("project.inspect_dependencies", "creation.read", _deps, "Inspect Python and JavaScript imports in project files",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    r.register("project.analyze_code", "creation.read", _analyze, "Compile/analyse Python files and report syntax status",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    r.register("project.run_python_tests", "creation.test", _run_python_tests, "Execute Python unittest regression tests in an isolated temporary directory (in-process)",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    if slim:
        sr = tools.ToolRegistry()
        for name in ("project.list_files", "project.read_file", "project.apply_patch", "project.create_file", "project.run_python_tests", "project.analyze_code"):
            t = r._tools[name]
            sr.register(name, t["capability"], t["handler"], t["description"], t["inputs"])
        return sr
    return r


def run_tool_loop(conn, tenant_id: str, project_id: str, prompt: str, *, model: str | None = None,
                  granted: list | None = None, registry=None, max_steps: int = 4,
                  max_tokens: int = 1200, timeout: float = 90.0) -> dict:
    prompt = str(prompt or "").strip()
    if len(prompt) < 3 or len(prompt) > 4000:
        raise ValueError("prompt must be 3-4000 characters")
    max_steps = max(1, min(int(max_steps), 10))
    granted = list(granted if granted is not None else ["creation.read", "creation.test"])
    reg = registry or build_project_registry(conn, tenant_id, project_id)
    descs = [reg.describe(n) for n in reg.names()]
    tool_names = [d["name"] for d in descs]
    schema = {"type": "object", "required": ["action"],
              "properties": {"action": {"type": "string"}, "tool": {}, "args": {}, "final_answer": {}},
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
        except Exception as first_exc:
            # Strategy change on repeated structured failure: use a compact
            # tool catalogue and a strict raw-JSON instruction.
            compact = ("Return ONLY a raw JSON object, no prose, with keys action ('tool' or 'final'), "
                       "tool (string), args (object), final_answer (string). Tools: " +
                       "; ".join("%s: %s" % (d["name"], d.get("description", "")[:100]) for d in descs) +
                       ". For project.apply_patch, expected_digest MUST be copied exactly from the latest project.read_file output.expected_digest. "
                       "Call at least one tool before final. Keep JSON compact.")
            try:
                retry_messages = messages + [{"role": "user", "content": "Return ONLY the JSON tool action object now; do not output code or prose."}]
                out = ai_runtime.chat(conn, tenant_id, retry_messages, system=compact, model=model,
                                      max_tokens=min(int(max_tokens), 1200), timeout=timeout, json_schema=schema)
            except Exception as exc:
                steps.append({"step": step, "error": type(exc).__name__ + ": " + str(exc)[:250],
                              "first_error": type(first_exc).__name__})
                return {"completed": False, "answer": "", "steps": steps, "capability_grants": granted,
                        "tool_calls": [s for s in steps if s.get("type") == "tool_call"],
                        "mode": "structured-tool-selection", "native_tool_calling": False}
        for k, v in (out.get("usage") or {}).items():
            if isinstance(v, int): usage_total[k] = usage_total.get(k, 0) + v
        st = out["structured"]
        raw_action = str(st.get("action") or "").strip()
        if raw_action.lower() in ("final", "done", "answer", "complete", "finish"):
            action = "final"
        else:
            action = "tool"
            if raw_action in tool_names and not st.get("tool"):
                st["tool"] = raw_action
            if not isinstance(st.get("args"), dict):
                extra = {k: v for k, v in st.items() if k not in ("action", "tool", "final_answer", "args")}
                st["args"] = extra if extra else {}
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
                step_rec = {"step": step, "type": "tool_call", "tool": name, "executed": True, "args": args,
                            "receipt": inv["receipt"]}
                if isinstance(inv["output"], dict) and inv["output"].get("ok") is False:
                    step_rec["tool_ok"] = False; step_rec["tool_error"] = str(inv["output"].get("error", ""))[:300]
                steps.append(step_rec)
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
