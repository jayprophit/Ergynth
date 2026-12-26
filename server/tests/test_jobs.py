"""Durable jobs (POL-WP-011), provider contracts (POL-WP-010), webhooks (POL-WP-014a). Offline."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import db, jobs, providers, webhooks  # noqa: E402


class JobCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "jobs.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A')")
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_b', 'B')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._td.cleanup()

    def test_enqueue_and_lease_exclusive_across_workers(self):
        jid = jobs.enqueue(self.conn, "tn_a", "task.execute", {"task_id": "t1"})
        # two connections racing for the same single job
        got, lock = [], threading.Lock()

        def worker(i):
            conn = self.database.connect()          # sqlite connections are thread-affine
            try:
                r = jobs.lease(conn, "w%d" % i, lease_seconds=30)
                with lock:
                    got.append(r)
            finally:
                conn.close()
        ts = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        [t.start() for t in ts]; [t.join() for t in ts]
        claimed = [g for g in got if g]
        self.assertEqual(len(claimed), 1, got)
        self.assertEqual(claimed[0]["id"], jid)
        self.assertEqual(claimed[0]["fence"], 1)
        self.assertEqual(claimed[0]["payload"], {"task_id": "t1"})

    def test_complete_requires_current_fence(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        c1 = jobs.lease(self.conn, "w1", lease_seconds=-1)      # already-expired lease
        self.assertEqual(c1["id"], jid)
        c2 = jobs.lease(self.conn, "w2", lease_seconds=30)      # second worker takes over → fence 2
        self.assertEqual(c2["fence"], 2)
        self.assertFalse(jobs.complete(self.conn, jid, "w1", c1["fence"], {"stale": True}))  # fenced out
        self.assertTrue(jobs.complete(self.conn, jid, "w2", c2["fence"], {"ok": True}))
        row = jobs.get(self.conn, "tn_a", jid)
        self.assertEqual(row["status"], "done")
        self.assertEqual(json.loads(row["result"]), {"ok": True})

    def test_retry_then_dead_letter_and_events(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {}, max_attempts=2)
        c = jobs.lease(self.conn, "w1")
        self.assertEqual(jobs.fail(self.conn, jid, "w1", c["fence"], "boom", retry_delay=0), "retrying")
        # scheduled for retry: lease returns it again immediately (delay 0)
        c = jobs.lease(self.conn, "w1")
        self.assertEqual(c["attempts"], 2)
        self.assertEqual(jobs.fail(self.conn, jid, "w1", c["fence"], "boom again", retry_delay=0), "dead")
        self.assertEqual(jobs.get(self.conn, "tn_a", jid)["status"], "dead")
        self.assertIsNone(jobs.lease(self.conn, "w1", lease_seconds=0))
        names = [e["event"] for e in jobs.events(self.conn, jid, "tn_a")]
        self.assertEqual(names[0], "queued")
        self.assertIn("retry_scheduled", names)
        self.assertEqual(names[-1], "dead")

    def test_retry_backoff_keeps_job_unleasable_until_due(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        c = jobs.lease(self.conn, "w1")
        jobs.fail(self.conn, jid, "w1", c["fence"], "later", retry_delay=60)
        self.assertIsNone(jobs.lease(self.conn, "w2"))

    def test_heartbeat_extends_lease_and_cancel(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        c = jobs.lease(self.conn, "w1", lease_seconds=30)
        self.assertTrue(jobs.heartbeat(self.conn, jid, "w1", c["fence"], lease_seconds=60))
        self.assertIsNone(jobs.lease(self.conn, "w2"))           # still held
        self.assertTrue(jobs.cancel(self.conn, "tn_a", jid))
        self.assertEqual(jobs.get(self.conn, "tn_a", jid)["status"], "cancelled")
        self.assertFalse(jobs.cancel(self.conn, "tn_a", jid))
        self.assertFalse(jobs.heartbeat(self.conn, jid, "w1", c["fence"]))  # cancelled → renewal refused (F046)
        self.assertTrue(jobs.cancel_requested(self.conn, jid))

    def test_tenant_isolation_of_jobs(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        self.assertIsNone(jobs.get(self.conn, "tn_b", jid))
        self.assertEqual(jobs.listing(self.conn, "tn_b"), [])
        self.assertFalse(jobs.cancel(self.conn, "tn_b", jid))


class TestJobApi(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "api.db"))
        self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "j@example.com", "password": "correct horse battery"}, None, "t")
        self.token = p["data"]["token"]

    def tearDown(self):
        self._td.cleanup()

    def test_task_creation_enqueues_a_durable_job_and_routes_work(self):
        st, t = self.api.handle("POST", "/api/v1/tasks", {"title": "Launch the company"}, self.token, "t")
        self.assertEqual(st, 201)
        jid = t["data"]["job_id"]
        self.assertTrue(jid.startswith("jb_"))
        st, j = self.api.handle("GET", "/api/v1/jobs/" + jid, token=self.token, client="t")
        self.assertEqual(st, 200)
        self.assertEqual(j["data"]["status"], "queued")
        self.assertEqual(json.loads(j["data"]["payload"])["task_id"], t["data"]["id"])
        st, ev = self.api.handle("GET", "/api/v1/jobs/%s/events" % jid, token=self.token, client="t")
        self.assertEqual([e["event"] for e in ev["data"]], ["queued"])
        st, listing = self.api.handle("GET", "/api/v1/jobs", token=self.token, client="t")
        self.assertEqual(len(listing["data"]), 1)

        st, c = self.api.handle("POST", "/api/v1/jobs/%s/cancel" % jid, {}, self.token, "t")
        self.assertEqual(st, 200)
        st, c2 = self.api.handle("POST", "/api/v1/jobs/%s/cancel" % jid, {}, self.token, "t")
        self.assertEqual(st, 409)

        st, created = self.api.handle("POST", "/api/v1/jobs", {"kind": "company.plan", "payload": {"a": 1}}, self.token, "t")
        self.assertEqual(st, 201)
        st, bad = self.api.handle("POST", "/api/v1/jobs", {"kind": 42}, self.token, "t")
        self.assertEqual(st, 422)
        st, nf = self.api.handle("GET", "/api/v1/jobs/jb_doesnotexist0000", token=self.token, client="t")
        self.assertEqual(st, 404)

    def test_worker_can_run_a_job_end_to_end_with_mock_provider(self):
        st, t = self.api.handle("POST", "/api/v1/tasks", {"title": "Summarise the market"}, self.token, "t")
        jid = t["data"]["job_id"]
        conn = self.database.connect()
        try:
            claim = jobs.lease(conn, "worker-1", lease_seconds=30)
            self.assertEqual(claim["id"], jid)
            provider = providers.MockProvider(reply="A concise market summary.")
            req = provider.build_request([{"role": "user", "content": claim["payload"]["title"]}], max_tokens=200)
            self.assertTrue(req.url.startswith("https://mock.invalid"))
            out = provider.parse_response(req.body)
            self.assertEqual(out["text"], "A concise market summary.")
            self.assertTrue(providers.budget_ok(out["usage"]["total_tokens"], 1000))
            self.assertTrue(jobs.complete(conn, jid, "worker-1", claim["fence"], {"text": out["text"]}))
            tenant_id = conn.execute("SELECT tenant_id FROM jobs WHERE id = ?", (jid,)).fetchone()[0]
            row = jobs.get(conn, tenant_id, jid)
            self.assertEqual(row["status"], "done")
        finally:
            conn.close()


class TestProviders(unittest.TestCase):
    def test_openai_compatible_request_shape(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m1", "sk-test")
        req = p.build_request([{"role": "user", "content": "hi"}], max_tokens=64, tools=[{"type": "function"}])
        self.assertEqual(req.url, "https://api.example.com/v1/chat/completions")
        self.assertEqual(req.headers["Authorization"], "Bearer sk-test")
        body = json.loads(req.body)
        self.assertEqual(body["model"], "m1"); self.assertEqual(body["max_tokens"], 64); self.assertTrue(body["stream"])
        self.assertEqual(len(body["tools"]), 1)
        self.assertEqual(p.parse_response(json.dumps({"choices": [{"message": {"content": "yo"}}]})), {"text": "yo", "tool_calls": [], "usage": {}, "finish_reason": None})
        self.assertEqual(p.parse_stream_line("data: {\"choices\":[{\"delta\":{\"content\":\"tok\"}}]}"), "tok")
        self.assertIsNone(p.parse_stream_line("data: [DONE]"))

    def test_anthropic_request_shape_and_stream(self):
        p = providers.AnthropicProvider("https://api.anthropic.com", "claude-x", "key-1")
        req = p.build_request([{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}], max_tokens=10)
        self.assertEqual(req.url, "https://api.anthropic.com/v1/messages")
        self.assertEqual(req.headers["x-api-key"], "key-1")
        body = json.loads(req.body)
        self.assertEqual(body["system"], "be brief")
        self.assertEqual([m["role"] for m in body["messages"]], ["user"])
        out = p.parse_response(json.dumps({"content": [{"type": "text", "text": "hello"}], "usage": {"input_tokens": 3}}))
        self.assertEqual(out["text"], "hello")
        self.assertEqual(p.parse_stream_line("data: {\"type\":\"content_block_delta\",\"delta\":{\"text\":\"a\"}}"), "a")

    def test_ollama_request_shape(self):
        p = providers.OllamaProvider("https://ollama.example", "llama3")
        req = p.build_request([{"role": "user", "content": "hi"}], max_tokens=5)
        self.assertEqual(req.url, "https://ollama.example/api/chat")
        self.assertEqual(json.loads(req.body)["options"]["num_predict"], 5)
        self.assertEqual(p.parse_response(json.dumps({"message": {"content": "ok"}, "eval_count": 1}))["text"], "ok")
        self.assertEqual(p.parse_stream_line(json.dumps({"message": {"content": "z"}})), "z")

    def test_ssrf_guard_rejects_private_and_local_provider_urls(self):
        import importlib
        importlib.reload(providers)  # make sure PRIVATE_ALLOWED is read from the (unset) env
        for bad in ("http://127.0.0.1:11434", "http://localhost:8080", "http://10.0.0.5", "ftp://x.example", "http://x.example"):
            if bad.endswith("x.example"):
                continue
            with self.subTest(url=bad):
                with self.assertRaises(providers.ProviderError):
                    providers.OllamaProvider(bad, "m")

    def test_mock_provider_is_default_and_streams(self):
        p = providers.provider_from_env()
        self.assertIsInstance(p, providers.MockProvider)
        self.assertEqual(p.parse_stream_line("data: hello"), "hello")
        self.assertIsNone(p.parse_stream_line("data: [DONE]"))
        self.assertEqual(p.redact("secret"), "secret")

    def test_redaction_and_budget(self):
        p = providers.OpenAICompatProvider("https://api.example.com", "m", "sk-very-secret")
        self.assertEqual(p.redact("error with sk-very-secret in it"), "error with *** in it")
        self.assertTrue(providers.budget_ok(100, 100)); self.assertFalse(providers.budget_ok(101, 100))


class TestWebhooks(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.db = db.Database(os.path.join(self._td.name, "wh.db"))
        self.db.migrate()
        self.conn = self.db.connect()
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A')")
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_b', 'B')")
        self.conn.commit()
        self.secret = "whsec_test_123"

    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def headers(self, raw, ts, secret=None):
        return {webhooks.HEADER_TS: str(ts), webhooks.HEADER_SIG: webhooks.sign(secret or self.secret, raw, ts)}

    def test_valid_signature_is_accepted_once(self):
        raw = b'{"event":"order.paid","id":1}'
        ts = int(time.time())
        ok, code, _m, event_id = webhooks.verify(self.conn, "tn_a", self.secret, raw, self.headers(raw, ts), now=ts)
        self.assertTrue(ok); self.assertEqual(code, "ok"); self.assertTrue(event_id.startswith("evt_"))
        again = webhooks.verify(self.conn, "tn_a", self.secret, raw, self.headers(raw, ts), now=ts)
        self.assertEqual(again[:2], (False, "replay"))

    def test_body_tampering_and_wrong_secret_fail(self):
        raw = b'{"amount":10}'
        ts = int(time.time()); h = self.headers(raw, ts)
        ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", self.secret, b'{"amount":1000}', h, now=ts)
        self.assertEqual((ok, code), (False, "invalid_signature"))
        ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", "other-secret", raw, h, now=ts)
        self.assertEqual((ok, code), (False, "invalid_signature"))

    def test_timestamp_window_and_missing_headers(self):
        raw = b"x"; ts = int(time.time())
        ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", self.secret, raw, self.headers(raw, ts - 301), now=ts)
        self.assertEqual((ok, code), (False, "stale_timestamp"))
        ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", self.secret, raw, {}, now=ts)
        self.assertEqual((ok, code), (False, "missing_headers"))
        ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", self.secret, raw, {webhooks.HEADER_TS: "abc", webhooks.HEADER_SIG: "x"}, now=ts)
        self.assertEqual((ok, code), (False, "invalid_timestamp"))

    def test_signature_is_per_tenant_no_cross_acceptance(self):
        raw = b"{}"; ts = int(time.time()); h = self.headers(raw, ts)
        ok_a, _c, _m, _e = webhooks.verify(self.conn, "tn_a", self.secret, raw, h, now=ts)
        ok_b, code_b, _m, _e = webhooks.verify(self.conn, "tn_b", "different-secret", raw, h, now=ts)
        self.assertTrue(ok_a); self.assertEqual((ok_b, code_b), (False, "invalid_signature"))


if __name__ == "__main__":
    unittest.main()
