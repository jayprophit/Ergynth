"""Wave 8 batch 8 + JEPA extension: predictive engineering, compact world-model prototype, doc-to-graph trace."""
from __future__ import annotations
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import api as api_mod, creation, db, dev_graph, graph_executor as gx, jepa, knowledge as kn, predictive as pr


class TestPredictiveAndJEPA(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "p.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()
        self.p = creation.create_project(self.c, "t", "Pred App", "Build a predictive full-stack application", kind="fullstack", idempotency_key="p1")

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_predictive_engineering_graph_advice_actuals_and_api(self):
        before = creation.get_project(self.c, "t", self.p["project_id"])["files"]
        pred = pr.predict_change(self.c, "t", self.p["project_id"], "source_change", ["backend/app.py"])
        self.assertEqual(pred["status"], "predicted")
        pv = pred["predicted"]
        self.assertFalse(pv["authoritative"]); self.assertFalse(pv["grants_permissions"])
        self.assertGreaterEqual(len(pv["alternatives"]), 3)
        self.assertEqual(pv["recommended_candidate"], "test_first")
        self.assertTrue(any(a["prediction"]["affected_tests"] for a in pv["alternatives"]))
        # protected path -> human review required, no permissions granted
        prot = pr.predict_change(self.c, "t", self.p["project_id"], "source_change", ["server/auth.py"])
        self.assertEqual(prot["predicted"]["recommended_candidate"], "human_review_required")
        self.assertEqual(prot["predicted"]["risk"], 1.0); self.assertIn("server/auth.py", prot["predicted"]["protected_paths"])
        # prediction did not mutate project
        self.assertEqual(creation.get_project(self.c, "t", self.p["project_id"])["files"], before)
        # record actual and evaluate error/calibration
        ev = pr.record_actual(self.c, "t", pred["prediction_id"], {"passed": False, "changed_paths": ["backend/app.py"], "tokens_used": 3500})
        self.assertEqual(ev["status"], "evaluated"); self.assertGreater(ev["error"], 0.0)
        cal = pr.calibration(self.c, "t", self.p["project_id"])
        self.assertEqual(cal["by_action"]["source_change"]["evaluated"], 1)
        self.assertIsNotNone(cal["by_action"]["source_change"]["mean_error"])
        # API route
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        st, cp = api.handle("POST", "/api/v1/creation/projects", {"name": "API Pred", "idea": "Build a predictive application", "kind": "website", "idempotency_key": "ap"}, tok, "t")
        pid = cp["data"]["project_id"]
        st, out = api.handle("POST", f"/api/v1/creation/projects/{pid}/predict", {"action_type": "source_change", "changed_paths": ["index.html"]}, tok, "t")
        self.assertEqual(st, 201, out); self.assertFalse(out["data"]["predicted"]["grants_permissions"])
        st, bad = api.handle("POST", f"/api/v1/creation/projects/{pid}/predict", {"action_type": "unknown", "changed_paths": ["index.html"]}, tok, "t")
        self.assertEqual(st, 422)

    def test_compact_jepa_prototype_metrics_and_reproducibility(self):
        r1 = jepa.run_qualification(); r2 = jepa.run_qualification()
        self.assertEqual(r1, r2)
        self.assertTrue(r1["cpu_pure_python"]); self.assertFalse(r1["external_model_weights"])
        self.assertFalse(r1["collapse_detected"]); self.assertTrue(r1["anti_collapse_monitor"]["passed"])
        self.assertTrue(r1["checkpoint_roundtrip_ok"])
        self.assertLess(r1["latent_prediction_mse"], r1["action_agnostic_baseline_mse"])
        self.assertGreater(r1["improvement_ratio_over_baseline"], 1.5)
        self.assertIn("not full I-JEPA", r1["architecture"]); self.assertIn("Genesis", r1["canonical_home"])
        self.assertTrue(any("does not establish causal" in x for x in r1["limits"]))

    def test_document_to_graph_requirement_trace(self):
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        spec = open(os.path.join(root, "docs", "specs", "summarise-files.md"), "rb").read()
        research = open(os.path.join(root, "docs", "research", "jepa-predictive-intelligence.md"), "rb").read()
        ing = kn.ingest_document(self.c, "t", "summarise-files.md", spec)
        reqs = [b for b in ing["blocks"] if b["entity_type"] == "requirement"]
        self.assertGreaterEqual(len(reqs), 3)
        self.assertTrue(any("summarise_files" in b["description"] for b in reqs))
        self.assertTrue(all(b["provenance"] == "explicit-source" and b["verification_state"] == "unverified" for b in reqs))
        synced = kn.sync_to_graph(self.c, "t", self.p["project_id"], document_id=ing["document"]["id"], create_tasks=True)
        self.assertGreaterEqual(synced["tasks_added"], 1)
        task = gx.lease_task(self.c, "t", self.p["project_id"], "doc-worker", kinds=["implement_requirement"])
        self.assertIsNotNone(task); self.assertIn("block_id", task["payload"])
        self.assertIn("summarise_files", task["payload"]["description"])
        # research document ingestion preserves unverified research distinct from implementation
        r = kn.ingest_document(self.c, "t", "jepa-research.md", research, title="JEPA research")
        self.assertGreaterEqual(r["new_blocks"], 3)
        self.assertIn("unverified", r["document"]["content"].lower())
        self.assertTrue(any(b["entity_type"] in ("research", "goal", "section", "requirement") for b in r["blocks"]))


if __name__ == "__main__":
    unittest.main()
