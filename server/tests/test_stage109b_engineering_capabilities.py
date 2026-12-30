"""Stage 109B: bounded Ergynth engineering capabilities qualification."""
import os
import tempfile
import unittest
from pathlib import Path

from server import engineering_capabilities as ec


class EngineeringCapabilityTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "src").mkdir()
        (self.root / "src" / "app.py").write_text("VALUE = 1\n\ndef add(a, b):\n    return a + b\n", encoding="utf-8")
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_app.py").write_text("import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n", encoding="utf-8")
        (self.root / "README.md").write_text("# fixture\n", encoding="utf-8")

    def tearDown(self):
        self.td.cleanup()

    def call(self, capability, payload=None, **kw):
        return ec.dispatch(capability, payload or {}, root=str(self.root), **kw)

    def test_registry_and_unknown_capability(self):
        desc = ec.describe()
        names = {c["name"] for c in desc["capabilities"]}
        self.assertEqual(names, set(ec.CAPABILITIES))
        out = self.call("engineering.shell_execute", {"cmd": "ls"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["code"], "capability_unavailable")

    def test_discover_lists_files_with_tree_digest(self):
        out = self.call("engineering.discover", {"max_files": 50}, task_id="TASK-1", agent_id="agent-a")
        self.assertTrue(out["ok"])
        paths = [f["path"] for f in out["result"]["files"]]
        self.assertIn("src/app.py", paths)
        self.assertIn("tests/test_app.py", paths)
        self.assertTrue(out["result"]["tree_digest"].startswith("sha256:"))
        self.assertTrue(out["evidence_digest"].startswith("sha256:"))
        self.assertEqual(out["evidence"]["task_id"], "TASK-1")
        # deterministic tree digest
        again = self.call("engineering.discover", {"max_files": 50})
        self.assertEqual(again["result"]["tree_digest"], out["result"]["tree_digest"])

    def test_source_read_and_path_guards(self):
        out = self.call("engineering.source_read", {"path": "src/app.py"})
        self.assertTrue(out["ok"])
        self.assertIn("def add", out["result"]["content"])
        self.assertEqual(out["result"]["bytes"], len(out["result"]["content"].encode()))
        for bad in ("../secret.txt", "/etc/passwd", "a/../../x", "", "src\\app.py"):
            r = self.call("engineering.source_read", {"path": bad})
            self.assertFalse(r["ok"], bad)
            self.assertIn(r["error"]["code"], ("path_escape", "invalid_path", "not_found"))
        self.assertEqual(self.call("engineering.source_read", {"path": "missing.py"})["error"]["code"], "not_found")

    def test_symlink_escape_refused(self):
        outside = tempfile.TemporaryDirectory()
        try:
            secret = Path(outside.name) / "secret.txt"
            secret.write_text("do not read", encoding="utf-8")
            os.symlink(secret, self.root / "leak.txt")
            r = self.call("engineering.source_read", {"path": "leak.txt"})
            self.assertFalse(r["ok"])
        finally:
            os.unlink(self.root / "leak.txt")
            outside.cleanup()

    def test_test_discover(self):
        out = self.call("engineering.test_discover", {})
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["tests"], ["tests/test_app.py"])
        self.assertTrue(out["result"]["tests_digest"].startswith("sha256:"))

    def test_plan_requires_goal_and_criteria(self):
        out = self.call("engineering.plan", {"goal": "Add migration guard to CI workflow", "acceptance_criteria": ["guard runs in ci"]})
        self.assertTrue(out["ok"])
        roles = [s["role"] for s in out["result"]["plan"]["steps"]]
        self.assertEqual(roles, ["requirements_analyst", "backend_engineer", "test_engineer", "independent_reviewer"])
        self.assertFalse(self.call("engineering.plan", {"goal": "x"})["ok"])

    def test_work_package_validation_and_digest(self):
        wp = {"task_id": "TASK-109B-001", "requirement_id": "REQ-1", "goal": "Add migration guard to CI workflow",
              "repository": "jayprophit/Ergynth", "base_commit": "ff9f27a3b80ceb57", "allowed_paths": [".github/workflows"],
              "acceptance_criteria": ["guard step present", "workflow valid YAML"],
              "capabilities": ["engineering.discover", "engineering.source_read", "engineering.implement"],
              "budget": {"max_steps": 8}, "deadline_seconds": 300}
        out = self.call("engineering.work_package", wp)
        self.assertTrue(out["ok"])
        self.assertTrue(out["result"]["work_package_id"].startswith("wp_"))
        self.assertEqual(out["result"]["work_package_digest"][:7], "sha256:")
        bad = dict(wp, capabilities=["engineering.shell"])
        self.assertEqual(self.call("engineering.work_package", bad)["error"]["code"], "invalid_request")
        bad2 = dict(wp, allowed_paths=["../outside"])
        self.assertEqual(self.call("engineering.work_package", bad2)["error"]["code"], "invalid_request")
        bad3 = dict(wp, base_commit="not-a-commit")
        self.assertFalse(self.call("engineering.work_package", bad3)["ok"])

    def test_implement_applies_bounded_edits_and_refuses_escapes(self):
        edit = {"path": "src/app.py", "find": "VALUE = 1", "replace": "VALUE = 2"}
        out = self.call("engineering.implement", {"edits": [edit], "allowed_paths": ["src"]})
        self.assertTrue(out["ok"])
        self.assertEqual(out["result"]["changed"][0]["path"], "src/app.py")
        self.assertIn("VALUE = 2", (self.root / "src" / "app.py").read_text())
        # outside allowed_paths
        r = self.call("engineering.implement", {"edits": [{"path": "README.md", "content": "x"}], "allowed_paths": ["src"]})
        self.assertFalse(r["ok"])
        self.assertEqual(r["error"]["code"], "permission_denied")
        # path escape
        r = self.call("engineering.implement", {"edits": [{"path": "../evil.py", "content": "x"}], "allowed_paths": ["."]})
        self.assertFalse(r["ok"])
        # .git refused
        r = self.call("engineering.implement", {"edits": [{"path": ".git/config", "content": "x"}], "allowed_paths": [".git"]})
        self.assertEqual(r["error"]["code"], "permission_denied")
        # find not present -> whole request refused, nothing written
        r = self.call("engineering.implement", {"edits": [{"path": "src/app.py", "find": "NOPE", "replace": "x"}], "allowed_paths": ["src"]})
        self.assertEqual(r["error"]["code"], "edit_not_applicable")
        self.assertIn("VALUE = 2", (self.root / "src" / "app.py").read_text())

    def test_test_execute_only_allows_restricted_unittest(self):
        for argv in (["bash", "-c", "id"], ["python3", "-c", "print(1)"], ["python3", "-m", "unittest", "../../etc"],
                     ["python3", "-m", "unittest", "tests.test_app", "; rm -rf /"]):
            r = self.call("engineering.test_execute", {"argv": argv})
            self.assertFalse(r["ok"], argv)
            self.assertEqual(r["error"]["code"], "permission_denied")
        r = self.call("engineering.test_execute", {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"], "timeout_seconds": 30, "include_paths": ["src", "tests"]})
        self.assertTrue(r["ok"])
        self.assertIn(r["result"]["status"], ("passed", "failed", "execution_unavailable", "isolation_unavailable", "timeout"))
        if r["result"]["status"] == "execution_unavailable":
            self.assertEqual(r["result"]["error_code"], "processes_unsupported")

    def test_checkpoint_and_verify(self):
        cp = self.call("engineering.checkpoint", {"task_id": "TASK-109B-001", "note": "after plan", "files": ["src/app.py"]}, task_id="TASK-109B-001", agent_id="agent-a")
        self.assertTrue(cp["ok"])
        body = cp["result"]["checkpoint"]
        self.assertTrue(body["digest"].startswith("sha256:"))
        v = self.call("engineering.verify", {"checkpoint_id": body["checkpoint_id"]})
        self.assertTrue(v["ok"])
        self.assertTrue(v["result"]["digest_valid"])
        path = self.root / ec.CHECKPOINT_DIR / (body["checkpoint_id"] + ".json")
        tampered = path.read_text().replace("after plan", "after tamper")
        path.write_text(tampered)
        v2 = self.call("engineering.verify", {"checkpoint_id": body["checkpoint_id"]})
        self.assertTrue(v2["ok"])
        self.assertFalse(v2["result"]["digest_valid"])
        self.assertEqual(self.call("engineering.verify", {"checkpoint_id": "cp_missing"})["error"]["code"], "not_found")

    def test_evidence_digest_binds_capability_payload_and_result(self):
        a = self.call("engineering.source_read", {"path": "src/app.py"}, task_id="T1")
        b = self.call("engineering.source_read", {"path": "README.md"}, task_id="T1")
        self.assertNotEqual(a["evidence"]["payload_sha256"], b["evidence"]["payload_sha256"])
        self.assertNotEqual(a["evidence_digest"], b["evidence_digest"])


if __name__ == "__main__":
    unittest.main()
