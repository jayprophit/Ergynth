"""Wave 8 batch 6: streaming, validated tool calls and AI-team reliability tests."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import ai_runtime, ai_teams, ai_tools, api as api_mod, creation, db, provider_manager as PM, providers


class TestStreamingAndTools(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "b6.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()
        self.patch = mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "secret-b6", "POLSIA_LIVE_INFERENCE": "1"}, clear=False)
        self.patch.start()
        PM.add_connection(self.c, "t", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        self.proj = creation.create_project(self.c, "t", "Tool App", "Build a tool-enabled task application", kind="website", idempotency_key="b6-t")

    def tearDown(self):
        self.patch.stop(); self.c.close(); self._td.cleanup()

    def test_genuine_streaming_events_usage_and_truncation(self):
        def fake_stream(provider, req, on_line, timeout=60.0, signal=None):
            self.assertTrue(req.body.find(b'"stream": true') >= 0)
            on_line('data: {"choices":[{"delta":{"content":"Hello"}}]}')
            on_line('data: {"choices":[{"delta":{"content":" world"},"finish_reason":"stop"}],"usage":{"prompt_tokens":5,"completion_tokens":2,"total_tokens":7}}')
            on_line('data: [DONE]')
        with mock.patch.object(providers, "execute_stream", side_effect=fake_stream):
            events = list(ai_runtime.chat_stream(self.c, "t", [{"role": "user", "content": "hi"}], max_tokens=20))
        deltas = [e["text"] for e in events if e["type"] == "delta"]
        self.assertEqual(deltas, ["Hello", " world"])
        final = events[-1]
        self.assertEqual(final["type"], "final"); self.assertTrue(final["completed"])
        self.assertEqual(final["text"], "Hello world"); self.assertFalse(final["truncated"])
        self.assertEqual(final["usage"]["total_tokens"], 7)
        self.assertNotIn("secret-b6", json.dumps(events))
        # truncated stream is never marked completed
        def trunc_stream(provider, req, on_line, timeout=60.0, signal=None):
            on_line('data: {"choices":[{"delta":{"content":"partial"},"finish_reason":"length"}]}')
        with mock.patch.object(providers, "execute_stream", side_effect=trunc_stream):
            tev = list(ai_runtime.chat_stream(self.c, "t", [{"role": "user", "content": "hi"}], max_tokens=20))
        self.assertFalse(tev[-1]["completed"]); self.assertTrue(tev[-1]["truncated"])
        # transport error event
        with mock.patch.object(providers, "execute_stream", side_effect=providers.ProviderError("boom")):
            eev = list(ai_runtime.chat_stream(self.c, "t", [{"role": "user", "content": "hi"}], max_tokens=20))
        self.assertEqual(eev[-1]["type"], "error"); self.assertFalse(eev[-1]["completed"])

    def test_validated_tool_loop_grants_receipts_and_denial(self):
        calls = []
        def fake_chat(conn, tenant, messages, **kw):
            calls.append(messages)
            n = len(calls)
            base = {"usage": {"total_tokens": 10}, "provider": "opencode_go", "model": "gpt-5.6-luna", "simulated": False}
            if n == 1:
                return {**base, "structured": {"action": "tool", "tool": "project.get_graph", "args": {}, "final_answer": ""}}
            if n == 2:
                return {**base, "structured": {"action": "tool", "tool": "project.write_file", "args": {"path": "app.js", "content": "// hacked"}, "final_answer": ""}}
            return {**base, "structured": {"action": "final", "tool": "", "args": {}, "final_answer": "Graph inspected; write denied."}}
        with mock.patch.object(ai_runtime, "chat", side_effect=fake_chat):
            out = ai_tools.run_tool_loop(self.c, "t", self.proj["project_id"], "Inspect graph and try writing", granted=["creation.read"], max_steps=4)
        self.assertTrue(out["completed"]); self.assertEqual(out["mode"], "structured-tool-selection")
        self.assertFalse(out["native_tool_calling"])
        self.assertEqual(len(out["tool_calls"]), 2)
        self.assertTrue(out["tool_calls"][0]["executed"])
        self.assertIn("receipt", out["tool_calls"][0])
        self.assertFalse(out["tool_calls"][1]["executed"])
        # write must not have happened
        self.assertNotEqual(creation.get_project(self.c, "t", self.proj["project_id"])["files"]["app.js"], "// hacked")
        # grant write explicitly succeeds and records versioned update
        seq = iter([
            {"action": "tool", "tool": "project.write_file", "args": {"path": "app.js", "content": "// approved"}, "final_answer": ""},
            {"action": "final", "tool": "", "args": {}, "final_answer": "Updated"}])
        def fake_chat2(conn, tenant, messages, **kw):
            return {"usage": {"total_tokens": 5}, "provider": "opencode_go", "model": "gpt-5.6-luna", "simulated": False, "structured": next(seq)}
        with mock.patch.object(ai_runtime, "chat", side_effect=fake_chat2):
            out2 = ai_tools.run_tool_loop(self.c, "t", self.proj["project_id"], "Update app.js", granted=["creation.read", "creation.write"])
        self.assertTrue(out2["completed"]); self.assertTrue(out2["tool_calls"][0]["executed"])
        self.assertEqual(creation.get_project(self.c, "t", self.proj["project_id"])["files"]["app.js"], "// approved")


class TestTeamReliability(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "rel.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()
        self.patch = mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "secret-r", "POLSIA_LIVE_INFERENCE": "1"}, clear=False); self.patch.start()
        PM.add_connection(self.c, "t", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")

    def tearDown(self):
        self.patch.stop(); self.c.close(); self._td.cleanup()

    def test_bounded_retry_fallback_records_attempts_and_recovers(self):
        seen = []
        def fake(conn, tenant, messages, *, system=None, model=None, **kw):
            seen.append((system or "", model))
            base = {"usage": {"total_tokens": 11}, "provider": "opencode_go", "model": model or "gpt-5.6-luna", "simulated": False}
            if "main orchestrator" in (system or ""):
                return {**base, "structured": {"summary": "plan", "tasks": [
                    {"role": "backend_engineer", "task": "Design backend", "depends_on": [], "acceptance_criteria": "api"}]}}
            if "independent verification agent" in (system or ""):
                return {**base, "provider": "distinct_provider", "structured": {"verified": True, "summary": "ok", "issues": []}}
            if model == "bad-model":
                raise ai_runtime.AIError("structured output schema validation failed")
            return {**base, "structured": {"deliverable": "Validated backend design", "assumptions": [], "risks": []}}
        with mock.patch.object(ai_runtime, "chat", side_effect=fake):
            out = ai_teams.run_team(self.c, "t", "Design backend API", orchestrator_model="gpt-5.6-luna",
                                    specialist_models={"backend_engineer": "bad-model"})
        self.assertEqual(out["status"], "completed")
        t = out["tasks"][0]
        self.assertTrue(t["status"]); self.assertEqual(t["model"], "gpt-5.6-luna")
        run = ai_teams.get_run(self.c, "t", out["run_id"])
        detail = run["tasks_detail"][0]
        self.assertTrue(detail["result"]["_dispatch"]["fallback_used"])
        self.assertEqual(len(detail["result"]["_dispatch"]["attempts"]), 3)
        # distinct provider verifier is full independence
        self.assertEqual(out["verification"]["independence_level"], "distinct-model-distinct-provider")
        self.assertFalse(out["verification"]["shared_provider"])
        self.assertTrue(out["evidence"]["independence_claimed"])
        self.assertTrue(any(m == "bad-model" for _, m in seen))
        perf = ai_teams.model_performance(self.c, "t")
        self.assertTrue(any(x["model"] == "gpt-5.6-luna" and x["completed"] == 1 for x in perf))

    def test_tool_api_route(self):
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        st, p = api.handle("POST", "/api/v1/creation/projects", {"name": "API Tool", "idea": "Build a tool API project", "kind": "website", "idempotency_key": "api-tool"}, tok, "t")
        pid = p["data"]["project_id"]
        def fake(conn, tenant, messages, **kw):
            return {"usage": {"total_tokens": 1}, "provider": "opencode_go", "model": "gpt-5.6-luna",
                    "structured": {"action": "final", "tool": "", "args": {}, "final_answer": "done"}}
        with mock.patch.object(ai_runtime, "chat", side_effect=fake):
            st, out = api.handle("POST", f"/api/v1/creation/projects/{pid}/ai-tools", {"prompt": "Summarise"}, tok, "t")
        self.assertEqual(st, 200); self.assertTrue(out["data"]["completed"])
        st, bad = api.handle("POST", f"/api/v1/creation/projects/{pid}/ai-tools", {"prompt": "x", "granted": ["root"]}, tok, "t")
        self.assertEqual(st, 422)


if __name__ == "__main__":
    unittest.main()
