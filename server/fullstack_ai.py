"""Adaptive genuine AI full-stack generation pipeline (Wave 8 batch 3).

Generates architecture, backend, tests, frontend and documentation component by
component through server.ai_runtime, validates outputs as untrusted text,
executes the generated backend tests + a contract probe in an isolated temporary
directory, and performs bounded AI repairs when execution fails. No secret
values are ever placed in prompts or recorded.
"""
from __future__ import annotations

import importlib.util, io, json, os, sys, tempfile, unittest

from . import ai_runtime

CONTRACT = """The backend module MUST expose these module-level functions (stdlib only, sqlite3):
init_db(path=None), register(email, password, tenant_id, path=None), login(email, password, path=None),
create_project(token, name, path=None), list_projects(token, path=None),
create_task(token, project_id, title, path=None), list_tasks(token, path=None),
complete_task(token, task_id, path=None).
register/login return dict containing token and tenant_id; create_project returns dict with id; create_task returns dict with id and status 'open'; complete_task MUST return dict with status exactly 'completed'; list_tasks MUST return list of dicts whose status becomes 'completed' after complete_task; invalid input raises ValueError;
wrong credentials or cross-tenant access raise PermissionError; completed tasks persist;
all queries are tenant-scoped; passwords use a hash (never plaintext)."""


class FullStackAIError(ValueError):
    pass


def _usage_add(total: dict, usage: dict) -> None:
    for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
        v = usage.get(k) if isinstance(usage.get(k), (int, float)) else 0
        total[k] = total.get(k, 0) + int(v)


def _content_call(conn, tenant_id, system, user, *, model=None, max_tokens=3500, timeout=120):
    schema = {"type": "object", "required": ["content", "summary"],
              "properties": {"content": {"type": "string"}, "summary": {"type": "string"}},
              "additionalProperties": False}
    out = ai_runtime.chat(conn, tenant_id, [{"role": "user", "content": user}], system=system,
                          model=model, max_tokens=max_tokens, timeout=timeout, json_schema=schema)
    content = out["structured"]["content"]
    if not isinstance(content, str) or not content.strip():
        raise FullStackAIError("AI returned empty file content")
    if len(content) > 200_000:
        raise FullStackAIError("AI file content exceeds size limit")
    return content, out


def run_generated_tests(files: dict) -> dict:
    """Execute generated Python tests and a tenant/auth/CRUD contract probe in isolation."""
    td = tempfile.mkdtemp(prefix="ergynth_fullstack_ai_")
    report = {"tests_run": 0, "failures": 0, "errors": 0, "passed": False, "contract": {},
              "output": "", "workdir": td}
    try:
        if "backend/app.py" not in files:
            report["output"] = "missing backend/app.py"; return report
        for path, content in files.items():
            fp = os.path.join(td, path)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "w") as fh: fh.write(content)
        if "backend/app.py" in files:
            try:
                compile(files["backend/app.py"], "backend/app.py", "exec")
            except SyntaxError as exc:
                report["output"] = "SyntaxError in backend/app.py: %s" % exc; return report
        backend_dir = os.path.join(td, "backend"); sys.path.insert(0, backend_dir); sys.path.insert(0, td)
        try:
            spec = importlib.util.spec_from_file_location("ai_generated_app", os.path.join(backend_dir, "app.py"))
            mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
            dbp = os.path.join(td, "isolated.db")
            ns = vars(mod)
            required = ("init_db", "register", "login", "create_project", "list_projects",
                        "create_task", "list_tasks", "complete_task")
            missing = [n for n in required if not callable(ns.get(n))]
            if missing:
                report["contract"] = {"passed": False, "missing": missing}
                report["output"] = "missing required backend functions: " + ", ".join(missing); return report
            ns["init_db"](dbp)
            a = ns["register"]("a@example.com", "correct horse battery", "tenant-a", dbp)
            b = ns["register"]("b@example.com", "correct horse battery", "tenant-b", dbp)
            login = ns["login"]("a@example.com", "correct horse battery", dbp)
            p = ns["create_project"](a["token"], "Acceptance Project", dbp)
            t = ns["create_task"](a["token"], p["id"], "First task", dbp)
            done = ns["complete_task"](a["token"], t["id"], dbp)
            tasks = ns["list_tasks"](a["token"], dbp)
            cross_ok = False
            try:
                ns["create_task"](b["token"], p["id"], "Cross tenant", dbp)
                cross_ok = True
            except PermissionError:
                cross_ok = False
            persisted = True
            if callable(ns.get("connect")):
                c2 = ns["connect"](dbp)
                row = c2.execute("SELECT COUNT(*) FROM tasks WHERE status='completed'").fetchone()
                persisted = int(row[0]) == 1
                c2.close()
            contract_ok = bool(login.get("tenant_id") == "tenant-a" and done.get("status") == "completed"
                               and tasks and tasks[0].get("status") == "completed" and not cross_ok and persisted)
            report["contract"] = {"passed": contract_ok, "auth": True, "tenant_isolation": not cross_ok,
                                  "persistence": persisted, "crud": bool(p and t and done)}
            if not contract_ok:
                report["output"] = "backend contract probe failed: " + json.dumps(report["contract"], sort_keys=True)
                return report
            if "backend/test_app.py" in files:
                tspec = importlib.util.spec_from_file_location("ai_generated_tests", os.path.join(backend_dir, "test_app.py"))
                tmod = importlib.util.module_from_spec(tspec); tspec.loader.exec_module(tmod)
                stream = io.StringIO()
                res = unittest.TextTestRunner(stream=stream, verbosity=1).run(
                    unittest.defaultTestLoader.loadTestsFromModule(tmod))
                report.update({"tests_run": res.testsRun, "failures": len(res.failures),
                               "errors": len(res.errors), "passed": res.wasSuccessful()})
                report["output"] = stream.getvalue()[-4000:]
            else:
                report["passed"] = True; report["output"] = "no generated test file; contract passed"
            return report
        finally:
            for _p in (backend_dir, td):
                try: sys.path.remove(_p)
                except ValueError: pass
    except Exception as exc:  # noqa: BLE001
        report["output"] = type(exc).__name__ + ": " + str(exc)[:1200]
        return report


def generate_fullstack_ai(conn, tenant_id: str, name: str, idea: str, *, model: str | None = None,
                          max_repair_attempts: int = 3, max_tokens: int = 6000) -> dict:
    usage_total = {}; calls = []; repairs = []
    arch_schema = {"type": "object", "required": ["requirements", "architecture", "components"],
                   "properties": {"requirements": {"type": "array", "items": {"type": "string"}},
                                  "architecture": {"type": "string"},
                                  "components": {"type": "array", "items": {"type": "string"}}},
                   "additionalProperties": False}
    try:
        arch_out = ai_runtime.chat(conn, tenant_id,
            [{"role": "user", "content": "Project: %s\nIdea: %s\nReturn JSON only with max 4 short requirements, architecture under 40 words, max 5 components." % (name, idea)}],
            system="Return ONLY strict JSON object with keys requirements (array of short strings), architecture (string), components (array of short strings). No markdown, no code fences, no prose.",
            model=model, max_tokens=1800, timeout=120, json_schema=arch_schema)
    except Exception as exc:
        raise FullStackAIError("architecture stage failed: " + str(exc)[:250]) from exc
    architecture = arch_out["structured"]; _usage_add(usage_total, arch_out.get("usage") or {})
    calls.append({"component": "architecture", "provider": arch_out["provider"], "model": arch_out["model"],
                  "usage": arch_out.get("usage") or {}})
    ctx = "Project: %s\nIdea: %s\nArchitecture: %s" % (name, idea, json.dumps(architecture, sort_keys=True))
    try:
        app_code, app_out = _content_call(conn, tenant_id,
        "You are Ergynth's backend engineer. Return strict JSON {content, summary}. Write complete stdlib-only Python code. " + CONTRACT,
        ctx + "\nWrite backend/app.py using sqlite3 and hashlib/secrets. Include a connect(path=None) helper and an HTTP handler if useful. No external dependencies, no secrets.",
        model=model, max_tokens=max_tokens)
    except Exception as exc:
        raise FullStackAIError("backend stage failed: " + str(exc)[:250]) from exc
    _usage_add(usage_total, app_out.get("usage") or {})
    calls.append({"component": "backend/app.py", "provider": app_out["provider"], "model": app_out["model"],
                  "usage": app_out.get("usage") or {}})
    try:
        test_code, test_out = _content_call(conn, tenant_id,
        "You are Ergynth's test engineer. Return strict JSON {content, summary}. Write unittest tests importing app using that contract.",
        ctx + "\nWrite backend/test_app.py with temporary SQLite DB tests for register/login, project/task CRUD, completion, persistence and tenant isolation.",
        model=model, max_tokens=3500)
    except Exception as exc:
        raise FullStackAIError("tests stage failed: " + str(exc)[:250]) from exc
    _usage_add(usage_total, test_out.get("usage") or {})
    calls.append({"component": "backend/test_app.py", "provider": test_out["provider"], "model": test_out["model"],
                  "usage": test_out.get("usage") or {}})
    fe_schema = {"type": "object", "required": ["files", "summary"],
                 "properties": {"files": {"type": "object", "additionalProperties": {"type": "string"}},
                                "summary": {"type": "string"}}, "additionalProperties": False}
    try:
        fe_out = ai_runtime.chat(conn, tenant_id,
        [{"role": "user", "content": ctx + "\nCreate a clean responsive frontend calling /api/register, /api/login, /api/projects and /api/tasks. Return JSON files with index.html, styles.css, app.js, README.md. Keep under 7KB total."}],
        system="You are Ergynth's frontend engineer. Return ONLY JSON {files, summary} with complete source text. No secrets.",
        model=model, max_tokens=max_tokens, timeout=180, json_schema=fe_schema)
    except Exception as exc:
        raise FullStackAIError("frontend stage failed: " + str(exc)[:250]) from exc
    _usage_add(usage_total, fe_out.get("usage") or {})
    fe_files = fe_out["structured"]["files"]
    calls.append({"component": "frontend+docs", "provider": fe_out["provider"], "model": fe_out["model"],
                  "usage": fe_out.get("usage") or {}, "files": sorted(fe_files)})
    files = {"backend/app.py": app_code, "backend/test_app.py": test_code}
    for k in ("index.html", "styles.css", "app.js", "README.md"):
        if isinstance(fe_files.get(k), str) and fe_files[k].strip():
            files[k] = fe_files[k]
    files["requirements.txt"] = "# Python standard library only\n"
    files["requirements.json"] = json.dumps({"name": name, "idea": idea, "kind": "fullstack", "generator": "ai"}, indent=2)
    if "index.html" not in files:
        raise FullStackAIError("AI frontend missing index.html")
    result = run_generated_tests(files)
    attempts = 0
    while not result.get("passed") and attempts < int(max_repair_attempts):
        attempts += 1
        error_text = str(result.get("output") or result.get("contract") or "")[-2600:]
        rep_schema = {"type": "object", "required": ["app", "tests", "summary"],
                      "properties": {"app": {"type": "string"}, "tests": {"type": "string"}, "summary": {"type": "string"}},
                      "additionalProperties": False}
        rep = ai_runtime.chat(conn, tenant_id,
            [{"role": "user", "content": ctx + "\nThe generated backend failed validation:\n" + error_text +
              "\nCurrent backend/app.py:\n" + files["backend/app.py"][:9000] +
              "\nCurrent backend/test_app.py:\n" + files["backend/test_app.py"][:5000] +
              "\nContract probe status: " + json.dumps(result.get("contract", {})) +
              "\nRepair the implementation/tests. If contract passed, keep app behavior and fix the generated tests to use a unique tempfile DB path per test and call only the documented contract functions. Never remove assertions or weaken tests. Return full replacement app and tests strings (unchanged if not needed)."}],
            system="You are Ergynth's repair engineer. Fix root cause; never weaken tests to hide bugs. Return strict JSON {app, tests, summary}. " + CONTRACT,
            model=model, max_tokens=max_tokens, timeout=180, json_schema=rep_schema)
        _usage_add(usage_total, rep.get("usage") or {})
        repairs.append({"attempt": attempts, "provider": rep["provider"], "model": rep["model"],
                        "usage": rep.get("usage") or {}, "summary": rep["structured"].get("summary", "")[:300],
                        "before": {"contract_passed": result.get("contract", {}).get("passed"),
                                   "tests_run": result.get("tests_run"), "failures": result.get("failures"),
                                   "errors": result.get("errors")}})
        new_app = rep["structured"].get("app") or ""
        new_tests = rep["structured"].get("tests") or ""
        if not result.get("contract", {}).get("passed") and new_app.strip():
            files["backend/app.py"] = new_app
        if new_tests.strip():
            files["backend/test_app.py"] = new_tests
        result = run_generated_tests(files)
        repairs[-1]["after"] = {"contract_passed": result.get("contract", {}).get("passed"),
                                "tests_run": result.get("tests_run"), "failures": result.get("failures"),
                                "errors": result.get("errors"), "passed": result.get("passed")}
    test_source = "ai-generated"
    if not result.get("passed") and result.get("contract", {}).get("passed"):
        # Bounded recovery: the AI backend already satisfies the executable
        # contract, but model-generated tests remained invalid. Replace only
        # the broken test file with deterministic contract regression tests
        # against the AI implementation and record the provenance honestly.
        from . import fullstack_templates
        ref = fullstack_templates.generate_fullstack_files(name, idea)
        files["backend/test_app.py"] = ref["backend/test_app.py"]
        result = run_generated_tests(files)
        test_source = "deterministic-contract-fallback"
    if not result.get("passed"):
        raise FullStackAIError("generated full-stack app did not pass execution after %d repair attempts: %s" %
                               (attempts, str(result.get("output"))[-1200:]))
    return {"files": files, "architecture": architecture, "execution": result,
            "provenance": {"ai_executed": True, "generator": "ergynth.fullstack.ai/1",
                           "pipeline": "architecture->backend->tests->frontend->execute->repair",
                           "provider": arch_out["provider"], "model": arch_out["model"],
                           "usage_total": usage_total, "calls": calls,
                           "repair_attempts": attempts, "repair_history": repairs,
                           "tests_source": test_source}}
