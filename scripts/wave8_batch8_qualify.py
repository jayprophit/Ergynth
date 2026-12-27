#!/usr/bin/env python3
"""Wave 8 batch 8 live qualification: document -> requirement -> graph task -> AI change -> tests -> verification, plus JEPA prototype/predictive engineering."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import auto_dev, creation, db, graph_executor as gx, jepa, knowledge as kn, predictive as pr, provider_manager as PM


def main():
    ev = {"schema": "ergynth.wave8.batch8.knowledge-jepa/1", "credential_value_recorded": False, "spend_gbp": 0}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "q.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Q')"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        # 1. ingest real technical specification and JEPA research note
        spec_raw = open(os.path.join(ROOT, "docs", "specs", "summarise-files.md"), "rb").read()
        spec_ing = kn.ingest_document(c, "tn_q", "summarise-files.md", spec_raw, title="Summarise Files Specification", licence="MIT")
        reqs = [b for b in spec_ing["blocks"] if b["entity_type"] == "requirement"]
        accs = [b for b in spec_ing["blocks"] if b["entity_type"] == "acceptance_criteria"]
        research_raw = open(os.path.join(ROOT, "docs", "research", "jepa-predictive-intelligence.md"), "rb").read()
        research_ing = kn.ingest_document(c, "tn_q", "jepa-predictive-intelligence.md", research_raw,
                                          title="JEPA and Predictive Intelligence Research Note (unverified claims)")
        # 2. graph linkage and requirement work package
        app = creation.create_project(c, "tn_q", "Spec Driven Summariser", "Build a spec-driven file summariser workspace",
                                      kind="website", idempotency_key="b8-spec")
        synced = kn.sync_to_graph(c, "tn_q", app["project_id"], document_id=spec_ing["document"]["id"], create_tasks=True)
        req_blocks = kn.list_blocks(c, "tn_q", entity_type="requirement", document_id=spec_ing["document"]["id"])
        ev["knowledge"] = {
            "spec_document": spec_ing["document"]["id"], "spec_sha256": spec_ing["document"]["sha256"],
            "spec_blocks": spec_ing["new_blocks"], "spec_chunks": spec_ing["new_chunks"],
            "requirements_extracted": [{"id": b["id"], "name": b["name"], "source_location": b["source_location"],
                                         "provenance": b["provenance"], "verification_state": b["verification_state"]} for b in req_blocks],
            "acceptance_criteria": [{"id": b["id"], "description": b["description"], "source_location": b["source_location"]} for b in accs],
            "graph_sync": synced,
            "research_document": research_ing["document"]["id"], "research_blocks": research_ing["new_blocks"],
            "research_limitations": research_ing["document"]["limitations"],
            "research_note": "external research claims remain unverified; preserved as research building blocks, not implementation facts"}
        # 3. document-to-software workflow using extracted requirements
        goal = ("Implement the specification in fullstack_templates.py: " +
                " ".join(b["description"] for b in req_blocks) +
                " Acceptance criteria: " + " ".join(b["description"] for b in accs))
        baseline = {"fullstack_templates.py": open(os.path.join(ROOT, "server", "fullstack_templates.py")).read().strip() + "\n",
                    "test_baseline.py": "import unittest\nimport fullstack_templates as ft\nclass T(unittest.TestCase):\n    def test_base(self):\n        self.assertIn('index.html', ft.generate_fullstack_files('D','i'))\n"}
        out = auto_dev.run_self_development(c, "tn_q", "Batch8 Doc-to-Software", goal, baseline,
                                            model="gpt-5.6-luna", verifier_model="glm-5.3-flash",
                                            max_tool_steps=10, max_repairs=1)
        # prediction before/after trace on isolated workspace project
        pred = pr.predict_change(c, "tn_q", out["project_id"], "source_change", ["fullstack_templates.py", "test_summarise.py"])
        actual = pr.record_actual(c, "tn_q", pred["prediction_id"],
                                  {"passed": bool(out["implementation"]["tests_after"]["passed"]),
                                   "changed_paths": out["implementation"]["changed_paths"],
                                   "tokens_used": (out["implementation"].get("usage_total") or {}).get("total_tokens", 0)})
        ev["document_to_software"] = {
            "ok": out["ok"], "workspace_project": out["project_id"],
            "requirement_ids": [b["id"] for b in req_blocks],
            "changed_paths": out["implementation"]["changed_paths"],
            "tests_after": {k: out["implementation"]["tests_after"].get(k) for k in ("tests_run", "failures", "errors", "passed", "output_sha256", "execution_environment")},
            "verification": {k: out["verification"].get(k) for k in ("verified", "summary", "provider", "model", "independence_level", "shared_provider", "independence_claimed", "artifacts_digest", "review_state")},
            "rollback": out["rollback"], "production_repository_modified": out["production_repository_modified"],
            "diffs": {p: {"before": d0.get("before_sha256"), "after": d0.get("after_sha256"), "diff_preview": d0.get("diff", "")[:1200]}
                      for p, d0 in out["implementation"]["diffs"].items()},
            "planning_team_status": (out.get("planning_team") or {}).get("status"),
            "tool_loop_completed": out["implementation"]["tool_loop"].get("completed"),
            "prediction": {"prediction_id": pred["prediction_id"], "risk": pred["predicted"]["risk"],
                           "recommended": pred["predicted"]["recommended_candidate"], "authoritative": False},
            "prediction_evaluated": {"error": actual["error"], "actual": actual["actual"]},
            "trace": ["source_document:" + spec_ing["document"]["id"], "requirements:" + ",".join(b["id"] for b in req_blocks),
                      "graph_project:" + app["project_id"], "workspace_project:" + out["project_id"],
                      "changed_files:" + ",".join(out["implementation"]["changed_paths"]),
                      "tests_passed:" + str(out["implementation"]["tests_after"]["passed"]),
                      "verification:" + str(out["verification"].get("verified"))]}
        # 4. JEPA-inspired compact world-model prototype (research; not Genesis neural engine)
        ev["jepa_prototype"] = jepa.run_qualification()
        ev["ok"] = bool(out["ok"] and research_ing["new_blocks"] >= 3 and ev["jepa_prototype"]["checkpoint_roundtrip_ok"])
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:800]; ev["ok"] = False
    finally:
        td.cleanup()
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch8-knowledge-jepa.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
