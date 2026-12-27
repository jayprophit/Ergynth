#!/usr/bin/env python3
"""Wave 8 batch 7 live qualification: genuine AI-driven self-development task in an isolated workspace."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import auto_dev, db, provider_manager as PM


def main():
    ev = {"schema": "ergynth.wave8.batch7.self-development/1", "credential_value_recorded": False, "spend_gbp": 0}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "q.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Q')"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        target_rel = "server/fullstack_templates.py"
        target_abs = os.path.join(ROOT, target_rel)
        real_source = open(target_abs).read().strip() + "\n"
        baseline_tests = '''import unittest
import fullstack_templates as ft

class BaselineTests(unittest.TestCase):
    def test_generate_existing_behavior(self):
        files = ft.generate_fullstack_files("Demo", "A demo idea")
        for required in ("index.html", "styles.css", "app.js", "backend/app.py", "backend/test_app.py", "README.md"):
            self.assertIn(required, files)
        self.assertIn("Demo", files["README.md"])
'''
        baseline = {"fullstack_templates.py": real_source, "test_baseline.py": baseline_tests}
        goal = ("Add a deterministic helper function `summarise_files(files)` to fullstack_templates.py that takes a dict of "
                "path->text content and returns {'count': int, 'total_bytes': int, 'paths': sorted list of path strings}. "
                "Preserve all existing behaviour. Add a new unittest file test_summarise.py covering empty dict, multiple files, "
                "and sorted path output. Run the full Python test suite and ensure all tests pass.")
        out = auto_dev.run_self_development(c, "tn_q", "Self Dev Summarise Files", goal, baseline,
                                            model="gpt-5.6-luna", verifier_model="glm-5.3-flash",
                                            max_tool_steps=12, max_repairs=1)
        # capture concise evidence (full diffs kept up to bounded size)
        ev["result"] = {
            "ok": out["ok"], "project_id": out["project_id"], "production_repository_modified": out["production_repository_modified"],
            "workspace": out["workspace"], "baseline": out["baseline"], "planning_team": out["planning_team"],
            "implementation": {
                "passed": out["implementation"]["passed"], "changed_paths": out["implementation"]["changed_paths"],
                "tests_after": {k: out["implementation"]["tests_after"].get(k) for k in ("tests_run", "failures", "errors", "passed", "output_sha256", "execution_environment", "output")},
                "repair_loops": out["implementation"]["repair_loops"],
                "tool_loop": out["implementation"]["tool_loop"],
                "usage_total": out["implementation"]["usage_total"],
                "diffs": {p: {"before_sha256": d0.get("before_sha256"), "after_sha256": d0.get("after_sha256"), "diff_preview": d0.get("diff", "")[:2500]}
                          for p, d0 in out["implementation"]["diffs"].items()}},
            "verification": out["verification"], "verification_task": out["verification_task"],
            "rollback": out["rollback"], "graph": out["graph"]}
        ev["ok"] = bool(out["ok"])
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:800]; ev["ok"] = False
    finally:
        td.cleanup()
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch7-self-development.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
