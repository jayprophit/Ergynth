"""Wave 8 batch 4: persistent development graph, impact analysis, defects and API tests."""
from __future__ import annotations
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import api as api_mod, creation, db, dev_graph


class TestDevGraph(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "graph.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_create_update_restore_preserve_graph_history_and_impact(self):
        p = creation.create_project(self.c, "t", "Traffic", "Build a traffic management full-stack application",
                                    kind="fullstack", idempotency_key="g-fs")
        g = dev_graph.get_graph(self.c, "t", p["project_id"])
        counts = g["counts"]
        self.assertGreaterEqual(counts.get("file", 0), 8)
        self.assertGreaterEqual(counts.get("requirement", 0), 5)
        self.assertGreaterEqual(counts.get("test", 0), 1)
        self.assertTrue(any(e["relation"] == "tests" and e["src"] == "test:backend/test_app.py" for e in g["edges"]))
        self.assertTrue(any(e["relation"] == "implements" for e in g["edges"]))
        # impact on backend app finds tests + requirements
        imp = dev_graph.impact(self.c, "t", p["project_id"], ["backend/app.py"])
        self.assertEqual(imp["risk"], "high")
        self.assertIn("test:backend/test_app.py", imp["affected_tests"])
        self.assertTrue(imp["affected_requirements"])
        self.assertTrue(any(t["task"] == "run_test" for t in imp["next_tasks"]))
        # update file updates graph with event and invalidates tested
        creation.update_file(self.c, "t", p["project_id"], "app.js", "// changed from graph test")
        g2 = dev_graph.get_graph(self.c, "t", p["project_id"])
        self.assertGreater(len(g2["events"]), len(g["events"]))
        self.assertTrue(any(e["event"] == "sync" and e["detail"].get("reason") == "file_updated" for e in g2["events"]))
        # successful test syncs event, then failed test records defect
        t = creation.test_project(self.c, "t", p["project_id"])
        self.assertTrue(t["passed"])
        creation.update_file(self.c, "t", p["project_id"], "index.html", "<html>broken links</html>")
        bad = creation.test_project(self.c, "t", p["project_id"])
        self.assertFalse(bad["passed"])
        g3 = dev_graph.get_graph(self.c, "t", p["project_id"])
        self.assertGreaterEqual(g3["counts"].get("defect", 0), 1)
        self.assertTrue(any(e["relation"] == "blocks" and e["src"].startswith("defect:") for e in g3["edges"]))
        self.assertTrue(any(e["event"] == "defect_recorded" for e in g3["events"]))
        # restore version 1 brings graph back and preserves history
        r = creation.restore_version(self.c, "t", p["project_id"], 1)
        self.assertFalse(r["duplicate"])
        g4 = dev_graph.get_graph(self.c, "t", p["project_id"])
        self.assertTrue(any(e["event"] == "sync" and e["detail"].get("reason") == "checkpoint_restored" for e in g4["events"]))
        self.assertFalse(any(n["kind"] == "defect" for n in g4["nodes"]))
        # revisions persist in history when include_inactive
        hist = dev_graph.get_graph(self.c, "t", p["project_id"], include_inactive=True)
        self.assertTrue(any(n["kind"] == "defect" and not n["active"] for n in hist["nodes"]))

    def test_api_graph_and_impact_routes(self):
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register",
                             {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        st, p = api.handle("POST", "/api/v1/creation/projects",
                           {"name": "API Graph", "idea": "Build an API graph website application", "kind": "website",
                            "idempotency_key": "api-g"}, tok, "t")
        self.assertEqual(st, 201, p)
        pid = p["data"]["project_id"]
        st, g = api.handle("GET", f"/api/v1/creation/projects/{pid}/graph", token=tok, client="t")
        self.assertEqual(st, 200); self.assertIn("project", g["data"]["counts"])
        st, imp = api.handle("POST", f"/api/v1/creation/projects/{pid}/impact", {"changed_paths": ["index.html"]}, tok, "t")
        self.assertEqual(st, 200); self.assertTrue(imp["data"]["requires_retest"])
        st, bad = api.handle("POST", f"/api/v1/creation/projects/{pid}/impact", {"changed_paths": []}, tok, "t")
        self.assertEqual(st, 422)


if __name__ == "__main__":
    unittest.main()
