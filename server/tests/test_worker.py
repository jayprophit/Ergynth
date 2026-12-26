"""Worker runtime + hardening tests for POL-F045…F065. Offline, no sockets."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock
from server.tests import _scope

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import db, jobs, providers, webhooks, worker  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "w.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A')")
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_b', 'B')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self._td.cleanup()

    def task_job(self, tenant="tn_a", title="Launch the company", **kw):
        return jobs.enqueue(self.conn, tenant, "task.execute", {"task_id": "t1", "title": title}, **kw)


class TestWorker(Base):
    def test_worker_processes_a_task_job_with_mock_provenance(self):
        jid = self.task_job()
        w = worker.Worker(self.database, worker_id="w1")
        summary = w.run_once()
        self.assertEqual(summary["status"], "done")
        self.assertEqual(summary["id"], jid)
        row = jobs.get(self.conn, "tn_a", jid)
        self.assertEqual(row["status"], "done")
        result = json.loads(row["result"])
        self.assertEqual(result["provenance"], {"provider": "mock", "kind": "mock", "simulated": True})
        self.assertTrue(result["text"].startswith("MOCK:"))
        names = [e["event"] for e in jobs.events(self.conn, jid, "tn_a")]
        self.assertEqual(names, ["queued", "leased", "done"])
        self.assertEqual(w.run_once(), None)             # nothing left
        self.assertEqual(w.health()["processed"], 1)

    def test_mock_provider_can_be_refused_explicitly(self):
        self.task_job()
        w = worker.Worker(self.database, worker_id="w1")
        with mock.patch.dict(os.environ, {"POLSIA_REQUIRE_REAL_PROVIDER": "1"}):
            summary = w.run_once()
        self.assertIn(summary["status"], ("retrying", "dead"))
        self.assertIn("mock provider refused", summary.get("error", ""))

    def test_two_workers_do_not_process_the_same_job(self):
        jid = self.task_job()
        w1 = worker.Worker(self.database, worker_id="w1")
        w2 = worker.Worker(self.database, worker_id="w2")
        s1, s2 = w1.run_once(), w2.run_once()
        done = [s for s in (s1, s2) if s and s.get("status") == "done"]
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["id"], jid)

    def test_crash_recovery_worker_takes_over_after_lease_expiry(self):
        jid = self.task_job()
        dead = jobs.lease(self.conn, "dead-worker", lease_seconds=-1)   # lease already expired
        self.assertEqual(dead["id"], jid)
        w = worker.Worker(self.database, worker_id="fresh")
        summary = w.run_once()
        self.assertEqual(summary["status"], "done")
        self.assertFalse(jobs.complete(self.conn, jid, "dead-worker", dead["fence"], {"late": True}))  # late worker fenced

    def test_cancel_while_queued_prevents_execution(self):
        jid = self.task_job()
        jobs.cancel(self.conn, "tn_a", jid)
        self.assertIsNone(worker.Worker(self.database, worker_id="w1").run_once())

    def test_cancel_after_lease_is_detected_before_work(self):
        jid = self.task_job()
        jobs.lease(self.conn, "w1", lease_seconds=30)
        jobs.cancel(self.conn, "tn_a", jid)
        self.assertTrue(jobs.cancel_requested(self.conn, jid))

    def test_run_loop_processes_max_jobs(self):
        self.task_job(title="one"); self.task_job(title="two")
        w = worker.Worker(self.database, worker_id="w1")
        out = list(w.run(poll_interval=0.01, max_jobs=2))
        self.assertEqual(len(out), 2)
        self.assertTrue(all(s["status"] == "done" for s in out))


class TestJobHardening(Base):
    def test_f045_attempts_cannot_exceed_max_attempts(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {}, max_attempts=1)
        c = jobs.lease(self.conn, "w1", lease_seconds=-1)          # crashes without reporting
        self.assertIsNone(jobs.lease(self.conn, "w2"))             # lease() marks the crash-looper dead (F045)
        self.assertEqual(jobs.get(self.conn, "tn_a", jid)["status"], "dead")

    def test_f046_expired_worker_cannot_heartbeat_or_complete(self):
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        c = jobs.lease(self.conn, "w1", lease_seconds=-1)
        self.assertFalse(jobs.heartbeat(self.conn, jid, "w1", c["fence"]))
        self.assertFalse(jobs.complete(self.conn, jid, "w1", c["fence"], {"x": 1}))
        self.assertEqual(jobs.fail(self.conn, jid, "w1", c["fence"], "too late", retry_delay=0), "stale")
        # another worker can take it now
        c2 = jobs.lease(self.conn, "w2", lease_seconds=30)
        self.assertEqual(c2["fence"], 2)

    def test_f047_payload_limits_never_truncate_json(self):
        with self.assertRaises(jobs.JobError):
            jobs.enqueue(self.conn, "tn_a", "k", {"big": "x" * 200_000})
        with self.assertRaises(jobs.JobError):
            jobs.enqueue(self.conn, "tn_a", "k", {"bad": {1, 2, 3}})
        jid = jobs.enqueue(self.conn, "tn_a", "k", {})
        c = jobs.lease(self.conn, "w1")
        with self.assertRaises(jobs.JobError):
            jobs.complete(self.conn, jid, "w1", c["fence"], {"big": "y" * 300_000})
        row = jobs.get(self.conn, "tn_a", jid)
        self.assertEqual(row["status"], "running")               # not half-written
        self.assertIsNone(row["result"])

    def test_f048_lease_carries_tenant_and_f049_events_need_tenant(self):
        jid = self.task_job()
        c = jobs.lease(self.conn, "w1")
        self.assertEqual(c["tenant_id"], "tn_a")
        with self.assertRaises(jobs.JobError):
            jobs.events(self.conn, jid)
        self.assertEqual(jobs.events(self.conn, jid, "tn_b"), [])  # another tenant sees nothing
        self.assertGreaterEqual(len(jobs.events(self.conn, jid, "tn_a")), 1)

    def test_f051_idempotency_key_dedupes_per_tenant(self):
        a1 = jobs.enqueue(self.conn, "tn_a", "k", {"x": 1}, idempotency_key="req-1")
        a2 = jobs.enqueue(self.conn, "tn_a", "k", {"x": 2}, idempotency_key="req-1")
        b1 = jobs.enqueue(self.conn, "tn_b", "k", {}, idempotency_key="req-1")
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b1)

    def test_f052_tenant_quota_and_fairness(self):
        for _ in range(3):
            jobs.enqueue(self.conn, "tn_a", "k", {})
        jobs.enqueue(self.conn, "tn_b", "k", {})
        first = jobs.lease(self.conn, "w1", tenant_quota=1)
        second = jobs.lease(self.conn, "w2", tenant_quota=1)
        self.assertEqual(first["tenant_id"], "tn_a")
        self.assertEqual(second["tenant_id"], "tn_b")   # A is at quota → B gets a turn (fairness)

    def test_budget_reservation_is_atomic_and_bounded(self):
        a = jobs.budget_reserve(self.conn, "tn_a", 60000)
        b = jobs.budget_reserve(self.conn, "tn_a", 40000)
        self.assertTrue(a and b)
        self.assertIsNone(jobs.budget_reserve(self.conn, "tn_a", 1))      # 100000 limit reached
        self.assertTrue(jobs.budget_settle(self.conn, a, 5000, 0.0))
        self.assertFalse(jobs.budget_settle(self.conn, a, 9999, 0.0))    # idempotent: second settle ignored
        self.assertIsNotNone(jobs.budget_reserve(self.conn, "tn_a", 55000))
        row = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_used"], 5000)
        self.assertEqual(row["tokens_reserved"], 40000 + 55000)


class TestProviderHardening(unittest.TestCase):
    def test_f054_f055_https_and_no_private_urls(self):
        with self.assertRaises(providers.ProviderError):
            providers.OpenAICompatProvider("http://api.example.com/v1", "m", "k")      # plain http remote
        with self.assertRaises(providers.ProviderError):
            providers.OllamaProvider("http://10.0.0.5:11434", "m")                   # private literal
        with self.assertRaises(providers.ProviderError):
            providers.resolve_public_host("localhost")

    def test_f054_dns_answers_are_validated(self):
        fake = [(2, 1, 6, "", ("93.184.216.34", 0))]
        with mock.patch("server.providers.socket.getaddrinfo", return_value=fake):
            self.assertEqual(providers.resolve_public_host("api.example.com"), ["93.184.216.34"])
            p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "k")
            providers.preflight(p)                                                    # no raise
        fake_private = [(2, 1, 6, "", ("10.1.2.3", 0))]
        with mock.patch("server.providers.socket.getaddrinfo", return_value=fake_private):
            with self.assertRaises(providers.ProviderError):
                providers.resolve_public_host("rebind.example.com")

    def test_f059_f060_transport_off_by_default_and_redacts_errors(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-secret-key")
        req = p.build_request([{"role": "user", "content": "hi"}])
        with self.assertRaises(providers.ProviderError) as cm:
            providers.execute(p, req)                     # live disabled by default
        self.assertIn("live inference is disabled", str(cm.exception))
        fake_public = [(2, 1, 6, "", ("93.184.216.34", 0))]

        def boom(*a, **k):
            raise OSError("connect failed for sk-secret-key")
        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.01"}), \
             mock.patch("server.providers.socket.getaddrinfo", return_value=fake_public):
            with _scope.active_scope(), self.assertRaises(providers.ProviderError) as cm2:
                providers.execute(p, req, opener=boom)
        self.assertIn("***", str(cm2.exception))
        self.assertNotIn("sk-secret-key", str(cm2.exception))

    def test_f057_streamed_tool_calls_and_usage_are_reassembled(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m")
        col = providers.StreamCollector(p)
        lines = [
            'data: {"choices":[{"delta":{"content":"Hel"}}]}',
            'data: {"choices":[{"delta":{"content":"lo"}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_1","function":{"name":"create_company","arguments":"{\\"name\\":"}}]}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"arguments":"\\"Acme\\"}"}}]},"finish_reason":"tool_calls"}],"usage":{"total_tokens":42}}',
            'data: [DONE]',
        ]
        for line in lines:
            col.feed(line)
        out = col.result()
        self.assertEqual(out["text"], "Hello")
        self.assertEqual(out["tool_calls"], [{"id": "call_1", "name": "create_company", "arguments": '{"name":"Acme"}'}])
        self.assertEqual(out["usage"], {"total_tokens": 42})
        self.assertEqual(out["finish_reason"], "tool_calls")

    def test_anthropic_stream_tool_use_reassembled(self):
        p = providers.AnthropicProvider("https://api.anthropic.com", "c")
        col = providers.StreamCollector(p)
        col.feed('data: {"type":"message_start","message":{"usage":{"input_tokens":7}}}')
        col.feed('data: {"type":"content_block_start","index":0,"content_block":{"type":"tool_use","id":"toolu_1","name":"search"}}')
        col.feed('data: {"type":"content_block_delta","index":0,"delta":{"type":"input_json_delta","partial_json":"{\\"q\\":\\"x\\"}"}}')
        col.feed('data: {"type":"message_delta","delta":{"stop_reason":"tool_use"},"usage":{"output_tokens":3}}')
        out = col.result()
        self.assertEqual(out["tool_calls"], [{"id": "toolu_1", "name": "search", "arguments": '{"q":"x"}'}])
        self.assertEqual(out["usage"]["input_tokens"], 7)
        self.assertEqual(out["finish_reason"], "tool_use")

    def test_f061_mock_provenance(self):
        self.assertEqual(providers.provenance(providers.MockProvider()), {"provider": "mock", "kind": "mock", "simulated": True})
        self.assertEqual(providers.provenance(providers.OpenAICompatProvider("https://api.openai.com/v1", "m", "k"))["simulated"], False)


class TestWebhookHardening(Base):
    def _h(self, raw, ts, secret="s3cret"):
        return {webhooks.HEADER_TS: str(ts), webhooks.HEADER_SIG: webhooks.sign(secret, raw, ts)}

    def test_f063_malformed_signature_is_refused_not_raised(self):
        raw = b"{}"
        ts = int(time.time())
        for bad in ("zzzz", "abc", "é" * 64, "0" * 63, {"x": 1}):
            ok, code, _m, _e = webhooks.verify(self.conn, "tn_a", "s3cret", raw,
                                               {webhooks.HEADER_TS: str(ts), webhooks.HEADER_SIG: str(bad)}, now=ts)
            self.assertEqual((ok, code), (False, "invalid_signature"), bad)

    def test_f062_f065_durable_delivery_state_and_event_id(self):
        raw = b'{"event":"invoice.paid","id":"evt_1"}'
        ts = int(time.time())
        ok, code, _m, event_id = webhooks.verify(self.conn, "tn_a", "s3cret", raw, self._h(raw, ts), now=ts)
        self.assertTrue(ok)
        self.assertTrue(event_id.startswith("evt_"))
        pending = webhooks.pending(self.conn, "tn_a")
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["event_type"], "invoice.paid")
        self.assertEqual(webhooks.pending(self.conn, "tn_b"), [])
        self.assertTrue(webhooks.mark_processed(self.conn, "tn_a", pending[0]["signature"]))
        self.assertEqual(webhooks.pending(self.conn, "tn_a"), [])   # processed → no longer pending
        ok2, code2, _m2, _e2 = webhooks.verify(self.conn, "tn_a", "s3cret", raw, self._h(raw, ts), now=ts)
        self.assertEqual((ok2, code2), (False, "replay"))

    def test_f064_retention_purge(self):
        raw = b"{}"; ts = int(time.time()) - 40 * 86400
        ok, _c, _m, _e = webhooks.verify(self.conn, "tn_a", "s3cret", raw, self._h(raw, ts), now=ts)
        self.assertTrue(ok)
        self.assertEqual(webhooks.purge_older_than(self.conn, days=30), 1)


if __name__ == "__main__":
    unittest.main()
