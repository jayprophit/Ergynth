"""Wave 8 batch 5: executable graph tasks (leases/retries/defects) and genuine AI team orchestration (mocked providers)."""
from __future__ import annotations
import json, os, sys, tempfile, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import ai_runtime, ai_teams, api as api_mod, creation, db, graph_executor as GX, provider_manager as PM


class TestGraphExecution(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "b5.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('t','T')"); self.c.commit()
        self.p = creation.create_project(self.c, "t", "Exec App", "Build an executable graph full-stack app",
                                         kind="fullstack", idempotency_key="b5-1")

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_enqueue_lease_complete_expiry_retry_and_defect(self):
        enq = GX.enqueue_tasks(self.c, "t", self.p["project_id"])
        self.assertGreaterEqual(enq["added"], 1)
        # idempotent re-enqueue
        enq2 = GX.enqueue_tasks(self.c, "t", self.p["project_id"])
        self.assertEqual(enq2["added"], 0); self.assertGreater(enq2["existing"], 0)
        task = GX.lease_task(self.c, "t", self.p["project_id"], "worker-1", ttl_seconds=60)
        self.assertIsNotNone(task); self.assertEqual(task["status"], "leased"); self.assertEqual(task["attempts"], 1)
        with self.assertRaises(GX.GraphTaskError):
            GX.complete_task(self.c, "t", self.p["project_id"], task["id"], "wrong-worker", {"x": 1}, passed=True)
        done = GX.complete_task(self.c, "t", self.p["project_id"], task["id"], "worker-1", {"check": "ok"}, passed=True)
        self.assertEqual(done["status"], "completed"); self.assertIn("evidence_sha256", done["evidence"])
        # second task: force failure to failure terminal -> defect recorded
        enq3 = GX.enqueue_tasks(self.c, "t", self.p["project_id"], tasks=[
            {"task_key": "failing-task", "task": "run_test", "target": "x", "max_attempts": 1, "priority": 500}])
        self.assertEqual(enq3["added"], 1)
        t2 = GX.lease_task(self.c, "t", self.p["project_id"], "worker-2", kinds=["run_test"])
        self.assertIsNotNone(t2)
        fail = GX.complete_task(self.c, "t", self.p["project_id"], t2["id"], "worker-2", {"err": "boom"}, passed=False, error="boom")
        self.assertEqual(fail["status"], "failed")
        g = __import__("server.dev_graph", fromlist=["get_graph"]).get_graph(self.c, "t", self.p["project_id"])
        self.assertGreaterEqual(g["counts"].get("defect", 0), 1)
        # expired lease recovery + bounded max attempts
        GX.enqueue_tasks(self.c, "t", self.p["project_id"], tasks=[{"task_key": "expire-task", "task": "run_test", "max_attempts": 2, "priority": 900}])
        t3 = GX.lease_task(self.c, "t", self.p["project_id"], "worker-x", kinds=["run_test"], ttl_seconds=5)
        self.c.execute("UPDATE dev_graph_tasks SET lease_expires_at = ? WHERE id = ?", (time.time() - 10, t3["id"])); self.c.commit()
        recovered = GX.recover_expired_leases(self.c, "t", self.p["project_id"])
        self.assertGreaterEqual(recovered, 1)
        row = self.c.execute("SELECT status, attempts FROM dev_graph_tasks WHERE id = ?", (t3["id"],)).fetchone()
        self.assertIn(row["status"], ("queued", "failed"))
        # cancel is idempotent
        GX.enqueue_tasks(self.c, "t", self.p["project_id"], tasks=[{"task_key": "cancel-me", "task": "run_test", "priority": 1}])
        tasks = [x for x in GX.list_tasks(self.c, "t", self.p["project_id"]) if x["task_key"] == "cancel-me"]
        c1 = GX.cancel_task(self.c, "t", self.p["project_id"], tasks[0]["id"]); c2 = GX.cancel_task(self.c, "t", self.p["project_id"], tasks[0]["id"])
        self.assertEqual(c1["status"], "cancelled"); self.assertTrue(c2["duplicate"])

    def test_run_next_executes_builtin_handler(self):
        GX.enqueue_tasks(self.c, "t", self.p["project_id"], tasks=[{"task_key": "phase:test", "task": "complete_phase",
                         "target": "test", "payload": {"phase": "test"}, "priority": 999}])
        out = GX.run_next(self.c, "t", self.p["project_id"], "worker-9")
        self.assertTrue(out["executed"]); self.assertTrue(out["result"]["passed"])
        proj = creation.get_project(self.c, "t", self.p["project_id"])
        self.assertEqual([p["status"] for p in proj["plan"] if p["phase"] == "test"], ["done"])


class TestAITeams(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "team.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('t','T')"); self.c.commit()
        self.patch = mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "secret-team", "POLSIA_LIVE_INFERENCE": "1"}, clear=False)
        self.patch.start()
        PM.add_connection(self.c, "t", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        self.calls = []

    def tearDown(self):
        self.patch.stop(); self.c.close(); self._td.cleanup()

    def fake_chat(self, conn, tenant_id, messages, *, system=None, model=None, **kw):
        self.calls.append({"system": system or "", "model": model, "messages": messages})
        base = {"usage": {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30}, "simulated": False,
                "ai_executed": True, "provider": "opencode_go"}
        if "main orchestrator" in (system or ""):
            return {**base, "provider": "opencode_go", "model": model or "gpt-5.6-luna",
                    "structured": {"summary": "Two-role plan", "tasks": [
                        {"role": "backend_engineer", "task": "Design API", "acceptance_criteria": "CRUD tests", "depends_on": []},
                        {"role": "test_engineer", "task": "Design tests", "acceptance_criteria": "Coverage", "depends_on": [0]}]}}
        if "independent verification agent" in (system or ""):
            return {**base, "provider": "opencode_go", "model": model or "gpt-5.6-luna",
                    "structured": {"verified": True, "summary": "Looks consistent", "issues": []}}
        role_model = model or "gpt-5.6-luna"
        return {**base, "provider": "opencode_go", "model": role_model,
                "structured": {"deliverable": "Deliverable from " + role_model, "assumptions": [], "risks": []}}

    def test_team_plan_execute_dependency_and_independent_verifier(self):
        with mock.patch.object(ai_runtime, "chat", side_effect=self.fake_chat):
            out = ai_teams.run_team(self.c, "t", "Design a safer upload flow with tests",
                                    orchestrator_model="gpt-5.6-luna",
                                    specialist_models={"backend_engineer": "deepseek-v4.1-flash-fast",
                                                       "test_engineer": "deepseek-v4.1-flash-fast",
                                                       "independent_verifier": "gpt-5.6-luna"})
        self.assertEqual(out["status"], "completed")
        self.assertEqual(len(out["tasks"]), 2)
        self.assertEqual(out["tasks"][0]["model"], "deepseek-v4.1-flash-fast")
        self.assertTrue(out["verification"]["verified"])
        self.assertTrue(out["verification"]["independent_identity"])
        self.assertTrue(out["verification"]["shared_provider"])
        self.assertEqual(out["verification"]["independence_level"], "distinct-model-shared-provider")
        self.assertFalse(out["evidence"]["independence_claimed"])
        # dependency context included in test_engineer prompt
        test_calls = [c for c in self.calls if "test_engineer" in c["system"]]
        self.assertTrue(test_calls)
        self.assertIn("Deliverable from deepseek-v4.1-flash-fast", json.dumps(test_calls[0]["messages"]))
        # same-model verifier is honestly marked shared dependency / not independent
        self.calls.clear()
        with mock.patch.object(ai_runtime, "chat", side_effect=self.fake_chat):
            same = ai_teams.run_team(self.c, "t", "Design a safer upload flow again",
                                     orchestrator_model="gpt-5.6-luna",
                                     specialist_models={"backend_engineer": "same-model", "test_engineer": "same-model",
                                                        "independent_verifier": "same-model"})
        self.assertFalse(same["verification"]["independent_identity"])
        self.assertEqual(same["verification"]["independence_level"], "same-provider-model")
        self.assertFalse(same["evidence"]["independence_claimed"])
        self.assertTrue(same["verification"]["shared_dependency"])
        runs = ai_teams.list_runs(self.c, "t"); self.assertEqual(len(runs), 2)
        self.assertEqual(ai_teams.get_run(self.c, "t", out["run_id"])["status"], "completed")
        self.assertNotIn("secret-team", json.dumps(out))

    def test_team_api_and_team_error_validation(self):
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        with mock.patch.object(ai_runtime, "chat", side_effect=self.fake_chat):
            st, out = api.handle("POST", "/api/v1/hive/teams/run", {"goal": "Design a safe API with tests"}, tok, "t")
        self.assertEqual(st, 201, out)
        st, lst = api.handle("GET", "/api/v1/hive/teams", token=tok, client="t")
        self.assertEqual(st, 200); self.assertIn("runs", lst["data"]); self.assertIn("roles", lst["data"])
        st, bad = api.handle("POST", "/api/v1/hive/teams/run", {"goal": "x"}, tok, "t")
        self.assertEqual(st, 422)


if __name__ == "__main__":
    unittest.main()
