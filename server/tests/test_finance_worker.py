"""Finance ledger engine (POL-P12) and worker hardening tests (F066…F080). Offline."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import db, finance, jobs, providers, worker  # noqa: E402


class FinanceCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "f.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A')")
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_b', 'B')")
        self.conn.commit()
        self.cash = finance.create_account(self.conn, "tn_a", "1000", "Cash", "asset")
        self.revenue = finance.create_account(self.conn, "tn_a", "4000", "Revenue", "income")

    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_post_entry_requires_balance(self):
        with self.assertRaises(finance.LedgerError):
            finance.post_entry(self.conn, "tn_a", "unbalanced", [
                {"account": "1000", "debit_cents": 100}, {"account": "4000", "credit_cents": 99}])
        with self.assertRaises(finance.LedgerError):
            finance.post_entry(self.conn, "tn_a", "one line", [{"account": "1000", "debit_cents": 100}])
        with self.assertRaises(finance.LedgerError):
            finance.post_entry(self.conn, "tn_a", "both sides", [
                {"account": "1000", "debit_cents": 100, "credit_cents": 100},
                {"account": "4000", "credit_cents": 100}])
        self.assertEqual(finance.entries(self.conn, "tn_a"), [])

    def test_balanced_entry_and_trial_balance(self):
        e = finance.post_entry(self.conn, "tn_a", "Invoice paid", [
            {"account": "1000", "debit_cents": 125000}, {"account": "4000", "credit_cents": 125000}])
        self.assertTrue(e["id"].startswith("je_"))
        tb = finance.trial_balance(self.conn, "tn_a")
        self.assertTrue(tb["balanced"])
        self.assertEqual(tb["total_debit_cents"], tb["total_credit_cents"])
        by_code = {a["code"]: a for a in tb["accounts"]}
        self.assertEqual(by_code["1000"]["balance_cents"], 125000)
        self.assertEqual(by_code["4000"]["balance_cents"], -125000)

    def test_tenant_isolation_and_duplicate_code(self):
        with self.assertRaises(finance.LedgerError):
            finance.create_account(self.conn, "tn_a", "1000", "Dup", "asset")
        with self.assertRaises(finance.LedgerError):     # tn_b cannot reference tn_a's account
            finance.post_entry(self.conn, "tn_b", "cross", [
                {"account": "1000", "debit_cents": 5}, {"account": "4000", "credit_cents": 5}])
        finance.create_account(self.conn, "tn_b", "1000", "Cash B", "asset")
        self.assertEqual(finance.trial_balance(self.conn, "tn_b")["total_debit_cents"], 0)


class TestFinanceApi(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "fa.db"))
        self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "fin@example.com", "password": "correct horse battery"}, None, "t")
        self.token = p["data"]["token"]

    def tearDown(self):
        self._td.cleanup()

    def test_accounts_journal_trial_balance_over_http(self):
        for code, name, kind in (("1000", "Cash", "asset"), ("4000", "Revenue", "income")):
            st, r = self.api.handle("POST", "/api/v1/accounts", {"code": code, "name": name, "kind": kind}, self.token, "t")
            self.assertEqual(st, 201, r)
        st, bad = self.api.handle("POST", "/api/v1/accounts", {"code": "1000", "name": "dup", "kind": "asset"}, self.token, "t")
        self.assertEqual(st, 422)
        st, bad = self.api.handle("POST", "/api/v1/accounts", {"code": "x", "name": "x", "kind": "nonsense"}, self.token, "t")
        self.assertEqual(st, 422)
        st, je = self.api.handle("POST", "/api/v1/journal", {"memo": "sale", "lines": [
            {"account": "1000", "debit_cents": 5000}, {"account": "4000", "credit_cents": 5000}]}, self.token, "t")
        self.assertEqual(st, 201, je)
        st, bad = self.api.handle("POST", "/api/v1/journal", {"memo": "x", "lines": [
            {"account": "1000", "debit_cents": 5000}, {"account": "4000", "credit_cents": 1}]}, self.token, "t")
        self.assertEqual(st, 422)
        self.assertEqual(bad["error"]["code"], "invalid_entry")
        st, tb = self.api.handle("GET", "/api/v1/trial-balance", token=self.token, client="t")
        self.assertEqual(st, 200)
        self.assertTrue(tb["data"]["balanced"])
        self.assertEqual(tb["data"]["total_debit_cents"], 5000)
        st, acc = self.api.handle("GET", "/api/v1/accounts", token=self.token, client="t")
        self.assertEqual(len(acc["data"]), 2)

    def test_viewer_cannot_post(self):
        conn = self.database.connect(); conn.execute("UPDATE users SET role='viewer'"); conn.commit(); conn.close()
        st, _ = self.api.handle("POST", "/api/v1/accounts", {"code": "1", "name": "x", "kind": "asset"}, self.token, "t")
        self.assertEqual(st, 403)


class WorkerHardening(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self._td.name, "w.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A')"); self.conn.commit()

    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def enqueue(self):
        return jobs.enqueue(self.conn, "tn_a", "task.execute", {"task_id": "t1", "title": "plan"})

    def test_f066_heartbeat_keeps_lease_alive_during_long_job(self):
        jid = self.enqueue()
        w = worker.Worker(self.database, worker_id="hb", lease_seconds=0.8)

        def slow(conn, job, signal=None):
            time.sleep(1.8)             # longer than the 0.8 s lease → needs renewals
            c = self.database.connect()
            try:
                other = jobs.lease(c, "intruder", lease_seconds=5)   # nobody else may take it
            finally:
                c.close()
            if other is not None:
                raise AssertionError("lease expired while handler was running")
            return {"ok": True}

        w.handle = slow
        summary = w.run_once()
        self.assertEqual(summary["status"], "done")
        self.assertEqual(jobs.get(self.conn, "tn_a", jid)["status"], "done")

    def test_f066_lease_lost_discards_result(self):
        self.enqueue()
        w = worker.Worker(self.database, worker_id="lost", lease_seconds=0.2)

        def slow_cancel(conn, job, signal=None):
            time.sleep(0.6)
            c = self.database.connect()
            c.execute("UPDATE jobs SET fence = fence + 100 WHERE id = ?", (job["id"],))  # simulates another worker's claim
            c.commit(); c.close()
            return {"should": "be discarded"}

        w.handle = slow_cancel
        summary = w.run_once()
        self.assertTrue(summary["status"] in ("lease_lost", "retrying", "dead"), summary)

    def test_f078_worker_registered_and_health(self):
        w = worker.Worker(self.database, worker_id="reg-1")
        w.run_once()
        health = w.health()
        self.assertEqual(health["worker_id"], "reg-1")
        self.assertIsNotNone(health["registered"])
        self.assertEqual(health["registered"]["provider"].count("simulated"), 1)
        conn = self.database.connect()
        rows = conn.execute("SELECT worker_id FROM workers").fetchall(); conn.close()
        self.assertEqual([r[0] for r in rows], ["reg-1"])
        w.close()
        self.assertEqual(w.health()["registered"]["status"], "stopped")

    def test_f067_f068_run_is_a_streaming_generator(self):
        self.enqueue()
        w = worker.Worker(self.database, worker_id="gen")
        gen = w.run(poll_interval=0.01, max_jobs=1)
        self.assertTrue(hasattr(gen, "__next__"))       # generator, not a growing list
        first = next(gen)
        self.assertEqual(first["status"], "done")
        self.assertIsNone(next(gen, None))

    def test_f080_max_jobs_zero_and_negative(self):
        self.enqueue()
        w = worker.Worker(self.database, worker_id="zero")
        self.assertEqual(list(w.run(poll_interval=0.01, max_jobs=0)), [])
        with self.assertRaises(ValueError):
            list(w.run(max_jobs=-1))
        with self.assertRaises(ValueError):
            worker.Worker(self.database, worker_id="bad", lease_seconds=0)

    def test_f069_f074_provider_signal_and_budget_settle_on_failure(self):
        self.assertTrue(jobs.budget_reserve(self.conn, "tn_a", 1000))
        jobs.budget_settle(self.conn, "tn_a", 1000, 0)
        before = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((before["tokens_reserved"], before["tokens_used"]), (0, 0))
        p = providers.MockProvider(reply="x")
        with mock.patch.object(providers.MockProvider, "parse_response", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                providers.infer(p, [{"role": "user", "content": "hi"}], max_tokens=100, tenant_id="tn_a", conn=self.conn)
        after = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(after["tokens_reserved"], 0)          # F074: reservation released on failure

    def test_f075_input_tokens_counted_and_settled(self):
        out = providers.infer(providers.MockProvider(reply="ok"), [{"role": "user", "content": "x" * 400}],
                              max_tokens=50, tenant_id="tn_a", conn=self.conn)
        row = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 0)
        self.assertGreater(row["tokens_used"], 50)       # input estimate (≈100) + output inside the settled usage
        self.assertEqual(out["provenance"]["kind"], "mock")
        self.assertGreater(providers.estimate_input_tokens([{"role": "user", "content": "x" * 400}]), 90)

    def test_f076_zero_spend_gate_blocks_external_providers(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-x")
        self.assertFalse(providers.spend_allowed(p))
        req = p.build_request([{"role": "user", "content": "hi"}])
        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1"}, clear=False):
            os.environ.pop("POLSIA_ALLOW_PAID", None)
            with self.assertRaises(providers.ProviderError) as cm:
                providers.execute(p, req)
            self.assertIn("zero-spend", str(cm.exception))
            os.environ.pop("POLSIA_LIVE_INFERENCE", None)
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5"}):
            self.assertTrue(providers.spend_allowed(p))
        self.assertTrue(providers.spend_allowed(providers.MockProvider()))

    def test_f072_redirects_are_refused(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-x")
        req = p.build_request([{"role": "user", "content": "hi"}])

        class FakeResp:
            status = 302
            def read(self, n): return b""
            def close(self): pass

        def fake_pinned(method, url, headers, body, timeout, context_ssl=None):
            return object(), FakeResp()

        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5"}), \
             mock.patch("server.providers.preflight"), \
             mock.patch("server.providers._pinned_open", side_effect=fake_pinned):
            with self.assertRaises(providers.ProviderError) as cm:
                providers.execute(p, req)
            self.assertIn("redirect", str(cm.exception))

    def test_f077_worker_error_is_redacted(self):
        self.enqueue()
        w = worker.Worker(self.database, worker_id="red", provider=providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-very-secret"))
        def boom(conn, job, signal=None):
            raise RuntimeError("failed with sk-very-secret inside")
        w.handle = boom
        summary = w.run_once()
        self.assertNotIn("sk-very-secret", json.dumps(summary))
        self.assertIn("***", summary.get("error", ""))


if __name__ == "__main__":
    unittest.main()
