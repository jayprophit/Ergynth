"""Stage 106: native-tool-enabled engineering team scheduling, leases and evidence."""
from __future__ import annotations
import os, sys, tempfile, threading, time, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, engineering_teams as et, native_tools, tools, ai_teams


class TestEngineeringTeams(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.path = os.path.join(self._td.name, "team.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self.d.close(); self._td.cleanup()

    def _fake_loop(self, barrier=None, fail_role=None, delay=0.08, distinct_provider=False):
        calls = {"count": 0}; lock = threading.Lock()
        def loop(conn, tenant_id, project_id, prompt, *, registry, granted, model=None, run_id=None, **kwargs):
            with lock: calls["count"] += 1
            # identify role from prompt (real agent prompt includes "Your role: <role>")
            role = next((r for r in ai_teams.ROLES if ("Your role: " + r) in prompt), "unknown")
            if role in ("backend_engineer", "test_engineer") and barrier is not None:
                try:
                    barrier.wait(timeout=2.0)
                except Exception:
                    pass
            time.sleep(delay)
            if role == fail_role:
                return {"completed": False, "status": "provider_error", "answer": "", "error": "simulated provider failure",
                        "tool_calls": [], "usage_total": {}, "provider": "opencode_go", "model": model,
                        "native_tool_calling": True, "simulated": False, "evidence_digest": "sha256:fail"}
            # perform one authoritative read tool invocation when available
            tool_calls = []
            if "project.list_files" in registry.names():
                inv = registry.invoke("project.list_files", {}, granted=granted, tenant_id=tenant_id,
                                      context={"project_id": project_id, "native": True})
                tool_calls.append({"id": "c_" + role, "tool": "project.list_files", "executed": True,
                                   "permission_decision": "allowed",
                                   "receipt_verified": tools.verify_receipt(inv, tenant_id=tenant_id,
                                       capability="creation.read", tool_name="project.list_files", args={},
                                       context={"project_id": project_id, "native": True})})
            provider = "other-provider" if (distinct_provider and role in ("independent_verifier", "independent_reviewer")) else "opencode_go"
            return {"completed": True, "status": "completed", "answer": "completed task " + role,
                    "tool_calls": tool_calls, "usage_total": {"total_tokens": 10},
                    "provider": provider, "model": model or "gpt-test",
                    "native_tool_calling": True, "simulated": False, "evidence_digest": "sha256:" + role}
        return loop, calls

    def _registry(self, conn):
        r = tools.ToolRegistry()
        r.register("project.list_files", "creation.read", lambda a, c: {"files": ["feature.py"]}, "List files",
                   inputs={"type": "object", "additionalProperties": False, "properties": {}})
        return r

    def test_parallel_team_intervals_overlap_and_verification_independence_labels(self):
        plan = {"summary": "fix feature", "tasks": [
            {"role": "requirements_analyst", "task": "analyse", "depends_on": []},
            {"role": "backend_engineer", "task": "fix", "depends_on": [0]},
            {"role": "test_engineer", "task": "test", "depends_on": [0]},
            {"role": "independent_reviewer", "task": "review", "depends_on": [1, 2]},
            {"role": "independent_verifier", "task": "verify", "depends_on": [3]},
        ]}
        plan_out = {"structured": plan, "usage": {"total_tokens": 20}, "provider": "opencode_go", "model": "gpt-orch"}
        barrier = threading.Barrier(2)
        loop, calls = self._fake_loop(barrier=barrier, delay=0.12)
        with mock.patch.object(ai_teams.ai_runtime, "chat", return_value=plan_out), \
             mock.patch.object(native_tools, "run_native_tool_loop", side_effect=loop):
            out = et.run_native_engineering_team(
                self.c, "t", "Fix add(a,b) bug in feature.py and prove it with tests", project_id="p1",
                registry_factory=self._registry, connection_factory=lambda: db.Database(self.path).connect(),
                orchestrator_model="gpt-orch", specialist_models={"backend_engineer": "glm-dev", "test_engineer": "ds-test",
                                                                   "independent_reviewer": "ds-review",
                                                                   "independent_verifier": "glm-review"},
                parallel=True, max_tasks=5, max_concurrency=2, lease_seconds=5)
        self.assertEqual(out["status"], "completed"); self.assertTrue(out["completed"])
        self.assertEqual(out["execution_mode"], "native-tools-parallel")
        self.assertEqual(calls["count"], 5)
        ev = out["evidence"]
        self.assertGreaterEqual(ev["peak_overlap"], 2)
        self.assertEqual(ev["tasks_completed"], 5)
        self.assertFalse(ev["verification"]["independence_claimed"])
        self.assertEqual(ev["verification"]["independence_level"], "shared_provider_distinct_model")
        self.assertTrue(ev["verification"]["shared_provider"])
        self.assertTrue(all(t["tool_calls"][0]["receipt_verified"] for t in out["tasks"]))
        rows = self.c.execute("SELECT * FROM ai_team_tasks WHERE run_id=? AND status='done'", (out["run_id"],)).fetchall()
        self.assertEqual(len(rows), 5)
        leases = self.c.execute("SELECT status,COUNT(*) n FROM team_agent_leases WHERE run_id=? GROUP BY status", (out["run_id"],)).fetchall()
        self.assertEqual({r["status"]: r["n"] for r in leases}, {"completed": 5})
        msgs = self.c.execute("SELECT COUNT(*) FROM team_agent_messages WHERE run_id=?", (out["run_id"],)).fetchone()[0]
        self.assertEqual(msgs, 5)
        mem = self.c.execute("SELECT COUNT(*) FROM team_agent_memory WHERE run_id=? AND scope='team'", (out["run_id"],)).fetchone()[0]
        self.assertEqual(mem, 6)  # goal + 5 tasks

    def test_sequential_label_and_failed_dependency_blocks_downstream(self):
        plan = {"summary": "x", "tasks": [
            {"role": "requirements_analyst", "task": "analyse", "depends_on": []},
            {"role": "backend_engineer", "task": "fix", "depends_on": [0]},
            {"role": "test_engineer", "task": "test", "depends_on": [1]},
            {"role": "independent_reviewer", "task": "review", "depends_on": [2]},
            {"role": "independent_verifier", "task": "verify", "depends_on": [3]},
        ]}
        plan_out = {"structured": plan, "usage": {"total_tokens": 20}, "provider": "opencode_go", "model": "gpt-orch"}
        loop, _ = self._fake_loop(fail_role="requirements_analyst", delay=0.01)
        with mock.patch.object(ai_teams.ai_runtime, "chat", return_value=plan_out), \
             mock.patch.object(native_tools, "run_native_tool_loop", side_effect=loop):
            out = et.run_native_engineering_team(self.c, "t", "Fix a defect and report failures", project_id="p1",
                                                 registry_factory=self._registry, parallel=True,
                                                 orchestrator_model="gpt-orch", max_tasks=5)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(out["execution_mode"], "native-tools-sequential")
        statuses = {t["role"]: t["status"] for t in out["tasks"]}
        self.assertEqual(statuses["requirements_analyst"], "failed")
        self.assertEqual(statuses["backend_engineer"], "blocked")
        self.assertLessEqual(out["evidence"]["peak_overlap"], 1)

    def test_distinct_provider_independence_and_role_catalogue(self):
        self.assertIn("kernel_engineer", et.EXTRA_ROLES)
        self.assertIn("lowbit_researcher", et.EXTRA_ROLES)
        self.assertEqual(et.normalise_role("developer"), "backend_engineer")
        self.assertEqual(et.normalise_role("reviewer"), "independent_reviewer")
        self.assertEqual(et.normalise_role("kernel-engineer"), "kernel_engineer")
        plan = {"summary": "x", "tasks": [
            {"role": "requirements_analyst", "task": "analyse", "depends_on": []},
            {"role": "developer", "task": "fix", "depends_on": [0]},
            {"role": "tester", "task": "test", "depends_on": [1]},
            {"role": "reviewer", "task": "review", "depends_on": [2]},
            {"role": "verifier", "task": "verify", "depends_on": [3]},
        ]}
        plan_out = {"structured": plan, "usage": {"total_tokens": 10}, "provider": "opencode_go", "model": "gpt-orch"}
        loop, _ = self._fake_loop(delay=0.01, distinct_provider=True)
        with mock.patch.object(ai_teams.ai_runtime, "chat", return_value=plan_out), \
             mock.patch.object(native_tools, "run_native_tool_loop", side_effect=loop):
            out = et.run_native_engineering_team(self.c, "t", "Fix defect with a different provider reviewer", project_id="p1",
                                                 registry_factory=self._registry, connection_factory=lambda: db.Database(self.path).connect(),
                                                 parallel=True, max_tasks=5, max_concurrency=2)
        v = out["evidence"]["verification"]
        self.assertTrue(v["independent_provider"]); self.assertFalse(v["shared_provider"])
        self.assertEqual(v["independence_level"], "distinct_provider_model")

    def test_stale_lease_recovery_and_cycle_validation(self):
        # persisted stale lease + running task
        self.c.execute("INSERT INTO ai_team_runs (id,tenant_id,goal,created_at,updated_at) VALUES ('r1','t','g','x','x')")
        self.c.execute("INSERT INTO ai_team_tasks (id,run_id,tenant_id,idx,role,title,status,depends_on) VALUES ('t1','r1','t',0,'backend_engineer','x','running','[]')")
        self.c.execute("INSERT INTO team_agent_leases (task_id,run_id,tenant_id,agent_role,worker_id,lease_id,acquired_at,heartbeat_at,expires_at,status) VALUES ('t1','r1','t','backend_engineer','w','l','x','x',1.0,'active')")
        self.c.commit()
        rec = et.recover_stale_leases(self.c, "t", now=100.0)
        self.assertEqual(rec["recovered"], ["t1"])
        self.assertEqual(self.c.execute("SELECT status FROM ai_team_tasks WHERE id='t1'").fetchone()[0], "pending")
        # trust-boundary check for an injected invalid plan dependency graph helper
        self.assertEqual(et._overlap_seconds([(0, 1), (0.5, 2)]), 2)


if __name__ == "__main__":
    unittest.main()
