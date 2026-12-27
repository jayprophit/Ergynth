#!/usr/bin/env python3
"""Wave 8 batch 2 live qualification: genuine AI creation, AI conversation edit, full-stack execution.

Reads credentials only from environment (never prints or records values).
Writes sanitized evidence to docs/evidence/wave8-batch2-ai-creation.json with --write-evidence.
"""
import importlib.util, io, json, os, sys, tempfile, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import creation, db, provider_manager as PM

def run_generated_tests(files):
    td = tempfile.mkdtemp(prefix="ergynth_fullstack_")
    for path, content in files.items():
        fp = os.path.join(td, path)
        os.makedirs(os.path.dirname(fp), exist_ok=True)
        with open(fp, "w") as fh: fh.write(content)
    backend = os.path.join(td, "backend")
    sys.path.insert(0, backend)
    spec = importlib.util.spec_from_file_location("generated_test_app", os.path.join(backend, "test_app.py"))
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    stream = io.StringIO()
    res = unittest.TextTestRunner(stream=stream, verbosity=0).run(unittest.defaultTestLoader.loadTestsFromModule(mod))
    return {"tests_run": res.testsRun, "failures": len(res.failures), "errors": len(res.errors),
            "passed": res.wasSuccessful(), "workdir": td,
            "backend_files": sorted(k for k in files if k.startswith("backend/"))}

def main():
    ev = {"schema": "ergynth.wave8.batch2.ai-creation/1", "credential_value_recorded": False,
          "spend_gbp": 0, "live_ai": {}, "fullstack_reference": {}}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "qual.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Qualification')"); c.commit()
        conn = PM.add_connection(c, "tn_q", name="Go", kind="opencode_go",
                                 model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        # 1. genuine AI-generated website project
        try:
            proj = creation.create_project(c, "tn_q", "AI Live Site", "Create a clean task manager landing page with a working task list",
                                           kind="website", idempotency_key="live-ai-site", use_ai=True, allow_fallback=False)
            test = creation.test_project(c, "tn_q", proj["project_id"])
            ev["live_ai"]["generation"] = {
                "ok": True, "project_id": proj["project_id"], "ai_executed": proj["provenance"]["ai_executed"],
                "provider": proj["provenance"].get("provider"), "model": proj["provenance"].get("model"),
                "generator": proj["provenance"].get("engine"), "files": sorted(proj["files"]),
                "usage": proj["provenance"].get("usage"), "static_tests_passed": test["passed"],
                "checks": test["checks"]}
            # 2. genuine AI conversational edit
            edit = creation.converse(c, "tn_q", proj["project_id"],
                                     "Change the main heading to Welcome to Ergynth Live and change the accent colour to green.",
                                     use_ai=True)
            ev["live_ai"]["conversation_edit"] = {
                "applied": edit.get("applied"), "ai_executed": edit.get("ai_executed"), "engine": edit.get("engine"),
                "changed_paths": edit.get("changed_paths"), "version": edit.get("version"),
                "provider": edit.get("provider"), "model": edit.get("model"), "summary": edit.get("summary")}
        except Exception as exc:  # honest failure evidence
            ev["live_ai"]["generation"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:400]}
        # 3. full-stack reference application (deterministic offline-capable generator) executed
        try:
            fs = creation.create_project(c, "tn_q", "Traffic Ops Reference",
                                         "Build a traffic management application for companies, operatives and shifts",
                                         kind="fullstack", idempotency_key="live-fullstack-ref")
            run = run_generated_tests(fs["files"])
            ev["fullstack_reference"] = {
                "ok": run["passed"], "generator": fs["provenance"]["engine"],
                "ai_executed": fs["provenance"]["ai_executed"], "files": sorted(fs["files"]),
                "tests": {k: run[k] for k in ("tests_run", "failures", "errors", "passed")},
                "execution_note": "Generated backend loaded and tested in isolated temporary directory with SQLite persistence and tenant isolation checks."}
        except Exception as exc:
            ev["fullstack_reference"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:400]}
    finally:
        td.cleanup()
    ev["overall_ok"] = bool(ev["live_ai"].get("generation", {}).get("ok") and
                            ev["live_ai"].get("conversation_edit", {}).get("ai_executed") and
                            ev["fullstack_reference"].get("ok"))
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch2-ai-creation.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev["overall_ok"] else 1

if __name__ == "__main__":
    raise SystemExit(main())
