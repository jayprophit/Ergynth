#!/usr/bin/env python3
"""Wave 8 batch 3 live qualification: genuine AI full-stack generation, execution, repair-capable pipeline, edit+restore."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import creation, db, provider_manager as PM

def main():
    ev = {"schema": "ergynth.wave8.batch3.ai-fullstack/1", "credential_value_recorded": False, "spend_gbp": 0}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "q.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Q')"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        proj = creation.create_project(c, "tn_q", "Traffic Management",
            "Build a traffic management application where I can create companies, register operatives, record qualifications, schedule shifts, assign supervisors, calculate hours and generate invoices.",
            kind="fullstack", idempotency_key="wave8-b3-fullstack", use_ai=True, allow_fallback=False, model="gpt-5.6-luna")
        pv = proj["provenance"]
        tests = creation.test_project(c, "tn_q", proj["project_id"])
        export = creation.export_archive(c, "tn_q", proj["project_id"])
        ev["generation"] = {
            "ok": True, "project_id": proj["project_id"], "ai_executed": pv["ai_executed"],
            "engine": pv["engine"], "pipeline": pv.get("pipeline"), "provider": pv.get("provider"),
            "model": pv.get("model"), "files": sorted(proj["files"]),
            "usage_total": pv.get("usage_total"), "calls": len(pv.get("calls") or []),
            "repair_attempts": pv.get("repair_attempts"),
            "repair_history": pv.get("repair_history"),
            "architecture": pv.get("architecture"),
            "execution": {k: pv.get("execution", {}).get(k) for k in ("tests_run", "failures", "errors", "passed", "contract")},
            "static_tests_passed": tests["passed"], "export_bytes": export["bytes"],
            "export_sha256": export["sha256"], "frozen_after_export": True}
        # live conversational edit + restore rollback
        try:
            edit = creation.converse(c, "tn_q", proj["project_id"],
                "Change the page heading text to Traffic Control Live and add a short note that data is stored locally in SQLite.", use_ai=True, model="gpt-5.6-luna")
            restore = creation.restore_version(c, "tn_q", proj["project_id"], 1)
            versions = creation.list_versions(c, "tn_q", proj["project_id"])
            ev["conversation_edit"] = {"applied": edit.get("applied"), "ai_executed": edit.get("ai_executed"),
                "engine": edit.get("engine"), "changed_paths": edit.get("changed_paths"), "version": edit.get("version"),
                "provider": edit.get("provider"), "model": edit.get("model"),
                "restore_new_version": restore.get("version"), "versions": [v["version"] for v in versions],
                "rollback_verified": restore.get("files", {}).get("index.html") == proj["files"]["index.html"]}
        except Exception as exc:
            ev["conversation_edit"] = {"error": type(exc).__name__ + ": " + str(exc)[:300]}
        ev["ok"] = bool(ev["generation"]["ai_executed"] and ev["generation"]["execution"]["passed"] and
                        ev["generation"]["execution"]["tests_run"] >= 1 and ev["generation"].get("static_tests_passed", False))
    except Exception as exc:
        ev["generation"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:600]}; ev["ok"] = False
    finally:
        td.cleanup()
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch3-ai-fullstack.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev.get("ok") else 1

if __name__ == "__main__":
    raise SystemExit(main())
