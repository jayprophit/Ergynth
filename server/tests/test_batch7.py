"""Wave 8 batch 7: controlled file mutation, tools and autonomous self-development pipeline (mocked AI)."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import ai_tools, ai_teams, auto_dev, creation, db, file_mutation, tools

BASELINE = {
    "math_util.py": "def add(a, b):\n    return a + b\n",
    "test_baseline.py": "import unittest\nimport math_util\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(math_util.add(2, 3), 5)\n",
}


class TestBatch7(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "b7.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()
        self.p = creation.create_project(self.c, "t", "Mutate", "Build a project for mutation tests", kind="website", idempotency_key="m1")

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_file_mutation_tools_protection_secrets_preconditions_and_compare(self):
        reg = ai_tools.build_project_registry(self.c, "t", self.p["project_id"])
        grants = ["creation.read", "creation.write", "creation.test"]
        # protected policy path rejected
        with self.assertRaises(tools.ToolError):
            reg.invoke("project.write_file", {"path": "server/auth.py", "content": "x"}, granted=grants, tenant_id="t")
        with self.assertRaises(tools.ToolError):
            reg.invoke("project.create_file", {"path": "server/auth.py", "content": "x"}, granted=grants, tenant_id="t")
        # secret content rejected
        with self.assertRaises(tools.ToolError):
            reg.invoke("project.create_file", {"path": "new.js", "content": "const k='sk-abcdefghijklmnopqrstuvwx';"}, granted=grants, tenant_id="t")
        # create file + compare + patch + stale precondition + delete
        cr = reg.invoke("project.create_file", {"path": "helper.py", "content": "VALUE = 1\n"}, granted=grants, tenant_id="t")
        self.assertEqual(cr["output"]["checkpoint"], 2)
        digest = cr["output"]["file_digest"]
        patched = reg.invoke("project.apply_patch", {"path": "helper.py", "expected_digest": digest,
                                                     "patches": [{"find": "VALUE = 1", "replace": "VALUE = 2"}]},
                             granted=grants, tenant_id="t")
        self.assertEqual(patched["output"]["checkpoint"], 3)
        stale = reg.invoke("project.apply_patch", {"path": "helper.py", "expected_digest": digest,
                                                   "patches": [{"find": "VALUE = 2", "replace": "VALUE = 3"}]},
                           granted=grants, tenant_id="t")
        self.assertFalse(stale["output"]["ok"]); self.assertIn("precondition", stale["output"]["error"])
        diff = reg.invoke("project.compare_versions", {"version_a": 2, "version_b": 3}, granted=grants, tenant_id="t")
        self.assertEqual(diff["output"]["changed_paths"], ["helper.py"])
        self.assertIn("VALUE = 2", diff["output"]["diffs"]["helper.py"]["diff"])
        deleted = reg.invoke("project.remove_file", {"path": "helper.py", "expected_digest": patched["output"]["new_file_digest"]},
                             granted=grants, tenant_id="t")
        self.assertEqual(deleted["output"]["checkpoint"], 4)
        # write without grant denied
        with self.assertRaises(tools.ToolError):
            reg.invoke("project.write_file", {"path": "app.js", "content": "x"}, granted=["creation.read"], tenant_id="t")

    def test_autonomous_self_development_pipeline_and_rollback(self):
        def fake_team(conn, tenant, goal, **kw):
            return {"run_id": "atr_fake", "status": "completed",
                    "tasks": [{"role": "backend_engineer", "model": "gpt-5.6-luna", "status": True,
                               "deliverable": "Add multiply(a,b) to math_util.py and a unittest."}],
                    "evidence": {"usage_total": {"total_tokens": 100}}}

        def fake_loop(conn, tenant, pid, prompt, *, model=None, granted=None, registry=None, max_steps=10, **kw):
            reg = registry or ai_tools.build_project_registry(conn, tenant, pid)
            g = granted or ["creation.read", "creation.write", "creation.test"]
            steps = []
            if "Repair" not in prompt and "repair" not in prompt[:120]:
                inv = reg.invoke("project.apply_patch", {
                    "path": "math_util.py",
                    "expected_digest": "sha256:" + __import__("hashlib").sha256(BASELINE["math_util.py"].encode()).hexdigest(),
                    "patches": [{"find": "    return a + b\n", "replace": "    return a + b\n\ndef multiply(a, b):\n    return a * b\n"}]},
                    granted=g, tenant_id=tenant)
                steps.append({"tool": "project.apply_patch", "executed": True})
                inv2 = reg.invoke("project.create_file", {
                    "path": "test_extra.py",
                    "content": "import unittest\nimport math_util\nclass Extra(unittest.TestCase):\n    def test_multiply(self):\n        self.assertEqual(math_util.multiply(3, 4), 12)\n"},
                    granted=g, tenant_id=tenant)
                steps.append({"tool": "project.create_file", "executed": True})
                reg.invoke("project.run_python_tests", {}, granted=g, tenant_id=tenant)
                steps.append({"tool": "project.run_python_tests", "executed": True})
            return {"completed": True, "answer": "Implemented multiply with tests.", "mode": "structured-tool-selection",
                    "native_tool_calling": False, "steps": steps, "tool_calls": steps,
                    "usage_total": {"total_tokens": 250}}

        def fake_verify(conn, tenant, requirement, artifacts, **kw):
            self.assertTrue(artifacts["changed_paths"])
            self.assertTrue(artifacts["tests_after"]["passed"])
            self.assertGreaterEqual(artifacts["tests_after"]["tests_run"], 2)
            return {"verified": True, "summary": "Artifacts show change and passing tests", "issues": [],
                    "provider": "opencode_go", "model": "glm-5.3-flash", "independent_identity": True,
                    "shared_provider": True, "independence_level": "distinct-model-shared-provider",
                    "shared_dependency": False, "independence_claimed": False,
                    "artifacts_digest": "sha256:abc", "review_state": "verified_with_artifacts"}

        with mock.patch.object(ai_teams, "run_team", side_effect=fake_team), \
             mock.patch.object(ai_tools, "run_tool_loop", side_effect=fake_loop), \
             mock.patch.object(ai_teams, "verify_artifacts", side_effect=fake_verify):
            out = auto_dev.run_self_development(self.c, "t", "Self Dev", "Add multiply(a,b) and tests", BASELINE)
        self.assertTrue(out["ok"], out)
        self.assertFalse(out["production_repository_modified"])
        self.assertTrue(out["implementation"]["passed"])
        self.assertIn("math_util.py", out["implementation"]["changed_paths"])
        self.assertIn("test_extra.py", out["implementation"]["changed_paths"])
        self.assertTrue(out["implementation"]["tests_after"]["passed"])
        self.assertGreaterEqual(out["implementation"]["tests_after"]["tests_run"], 2)
        self.assertTrue(out["verification"]["verified"])
        self.assertEqual(out["verification"]["independence_level"], "distinct-model-shared-provider")
        self.assertFalse(out["verification"]["independence_claimed"])
        self.assertTrue(out["rollback"]["performed"]); self.assertTrue(out["rollback"]["verified"])
        self.assertGreaterEqual(len(out["rollback"]["history_versions"]), 3)
        self.assertTrue(out["implementation"]["completion"]["passed"])
        self.assertTrue(out["verification_task"]["passed"])
        # graph recorded tasks
        self.assertTrue(any(t["task_key"] == "selfdev:implement" and t["status"] == "completed" for t in out["graph"]["task_states"]))


if __name__ == "__main__":
    unittest.main()
