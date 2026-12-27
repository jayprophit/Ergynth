"""Wave 8 batch 3: genuine AI full-stack pipeline, execution and bounded repair tests."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import ai_runtime, creation, db, fullstack_ai, fullstack_templates, provider_manager as PM


def fake_chat_factory(reference, fail_first_backend=False):
    state = {"backend_calls": 0}
    def fake(conn, tenant_id, messages, *, system=None, **kw):
        usage = {"prompt_tokens": 10, "completion_tokens": 20, "total_tokens": 30, "cost": 0}
        base = {"provider": "opencode_go", "provider_name": "opencode-go", "model": "gpt-5.6-luna",
                "connection_id": "pc_x", "simulated": False, "ai_executed": True, "usage": usage,
                "billing_class": "subscription", "attempts": 1, "text": "{}"}
        sysmsg = system or ""
        if "keys requirements" in sysmsg:
            return {**base, "structured": {"requirements": ["Auth", "CRUD", "Tenant isolation"],
                                           "architecture": "stdlib backend + sqlite + responsive frontend",
                                           "components": ["backend", "frontend", "tests"]}}
        if "backend engineer" in sysmsg:
            state["backend_calls"] += 1
            if fail_first_backend and state["backend_calls"] == 1:
                return {**base, "structured": {"content": "def broken(:\n    pass\n", "summary": "buggy draft"}}
            return {**base, "structured": {"content": reference["backend/app.py"], "summary": "backend"}}
        if "test engineer" in sysmsg:
            return {**base, "structured": {"content": reference["backend/test_app.py"], "summary": "tests"}}
        if "frontend engineer" in sysmsg:
            files = {k: reference[k] for k in ("index.html", "styles.css", "app.js", "README.md")}
            return {**base, "structured": {"files": files, "summary": "frontend"}}
        if "repair engineer" in sysmsg:
            return {**base, "structured": {"app": reference["backend/app.py"],
                                           "tests": reference["backend/test_app.py"],
                                           "summary": "replaced syntax-broken backend with working implementation"}}
        raise AssertionError("unexpected system prompt: " + sysmsg[:80])
    return fake


class TestFullStackAI(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "fsai.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A')"); self.c.commit()
        self.patch = mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "secret-fs", "POLSIA_LIVE_INFERENCE": "1"}, clear=False)
        self.patch.start()
        PM.add_connection(self.c, "tn_a", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        self.ref = fullstack_templates.generate_fullstack_files("Ref", "Reference")

    def tearDown(self):
        self.patch.stop(); self.c.close(); self._td.cleanup()

    def test_pipeline_generates_executes_and_records_component_provenance(self):
        with mock.patch.object(ai_runtime, "chat", side_effect=fake_chat_factory(self.ref)):
            out = fullstack_ai.generate_fullstack_ai(self.c, "tn_a", "AI Full", "Build a genuine task system")
        self.assertTrue(out["provenance"]["ai_executed"])
        self.assertEqual(out["provenance"]["pipeline"], "architecture->backend->tests->frontend->execute->repair")
        self.assertEqual(out["execution"]["contract"]["passed"], True)
        self.assertEqual(out["execution"]["tests_run"], 2); self.assertTrue(out["execution"]["passed"])
        self.assertEqual(len(out["provenance"]["calls"]), 4)
        self.assertNotIn("secret-fs", json.dumps(out))

    def test_bounded_repair_recovers_syntax_failure(self):
        with mock.patch.object(ai_runtime, "chat", side_effect=fake_chat_factory(self.ref, fail_first_backend=True)):
            out = fullstack_ai.generate_fullstack_ai(self.c, "tn_a", "Repair App", "Build and repair")
        self.assertEqual(out["provenance"]["repair_attempts"], 1)
        self.assertFalse(out["provenance"]["repair_history"][0]["before"]["contract_passed"])
        self.assertTrue(out["provenance"]["repair_history"][0]["after"]["passed"])
        self.assertIn("working implementation", out["provenance"]["repair_history"][0]["summary"])
        self.assertTrue(out["execution"]["passed"])

    def test_creation_engine_use_ai_fullstack_is_genuine_and_records_architecture(self):
        with mock.patch.object(ai_runtime, "chat", side_effect=fake_chat_factory(self.ref)):
            out = creation.create_project(self.c, "tn_a", "AI Stack", "Build a tenant isolated task system",
                                          kind="fullstack", idempotency_key="ai-fs-1", use_ai=True, allow_fallback=False)
        prov = out["provenance"]
        self.assertTrue(prov["ai_executed"]); self.assertEqual(prov["engine"], "ai-provider")
        self.assertEqual(prov["pipeline"], "architecture->backend->tests->frontend->execute->repair")
        self.assertTrue(prov["execution"]["passed"]); self.assertEqual(prov["execution"]["tests_run"], 2)
        self.assertTrue(any(r["id"].startswith("AIR") for r in out["requirements"]))
        self.assertIn("backend/app.py", out["files"])
        msgs = creation.messages(self.c, "tn_a", out["project_id"])
        self.assertEqual(msgs[-1]["engine"], "ai-provider")


if __name__ == "__main__":
    unittest.main()
