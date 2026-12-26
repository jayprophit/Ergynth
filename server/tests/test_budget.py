"""Regression tests for POL-F081…F095 (budget ownership, monetary ceiling, finance hardening)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock
from server.tests import _scope

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import db, finance, jobs, providers, worker  # noqa: E402


def _db():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "x.db"))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a', 'A'), ('tn_b', 'B')")
    c.commit()
    return td, d, c


class TestBudgetFixes(unittest.TestCase):
    def setUp(self):
        self._td, self.database, self.conn = _db()

    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_f081_rejected_reservation_does_not_touch_other_reservations(self):
        a = jobs.budget_reserve(self.conn, "tn_a", 70000)
        self.assertIsNotNone(a)
        self.assertIsNone(jobs.budget_reserve(self.conn, "tn_a", 50000))    # rejected (would exceed 100k)
        row = self.conn.execute("SELECT tokens_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 70000)                     # unchanged by the rejection
        # and infer() with a rejected reservation must not settle someone else's tokens
        before = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        with self.assertRaises(providers.ProviderError):
            providers.infer(providers.MockProvider(), [{"role": "user", "content": "x" * 40}], max_tokens=40000,
                            tenant_id="tn_a", conn=self.conn)
        after = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((after["tokens_reserved"], after["tokens_used"]), (before["tokens_reserved"], before["tokens_used"]))

    def test_f081_settlement_is_idempotent_per_reservation(self):
        a = jobs.budget_reserve(self.conn, "tn_a", 1000)
        b = jobs.budget_reserve(self.conn, "tn_a", 2000)
        self.assertTrue(jobs.budget_settle(self.conn, a, 600, 0))
        self.assertFalse(jobs.budget_settle(self.conn, a, 999, 0))          # second settle ignored
        row = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (2000, 600))  # b untouched
        self.assertTrue(jobs.budget_settle(self.conn, b, 100, 0))
        self.assertFalse(jobs.budget_settle(self.conn, "br_unknown", 1, 0))

    def test_f082_monetary_ceiling_is_enforced(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-x")
        env = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "1", "POLSIA_PRICE_PER_1K_USD": "1"}
        with mock.patch.dict(os.environ, env):
            self.conn.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id) VALUES ('tn_a')")
            self.conn.execute("UPDATE tenant_budgets SET usd_limit = 0.001 WHERE tenant_id='tn_a'"); self.conn.commit()
            with self.assertRaises(providers.ProviderError) as cm:
                providers.infer(p, [{"role": "user", "content": "hello"}], max_tokens=500, tenant_id="tn_a", conn=self.conn)
            self.assertTrue("ceiling" in str(cm.exception) or "budget" in str(cm.exception))
        # with a sufficient ceiling and a fake transport the call succeeds and spend is recorded
        self.conn.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id) VALUES ('tn_a')")
        self.conn.execute("UPDATE tenant_budgets SET usd_limit = 100 WHERE tenant_id='tn_a'"); self.conn.commit()
        good = json.dumps({"choices": [{"message": {"content": "hi"}}], "usage": {"total_tokens": 120}}).encode()
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.execute", return_value=good):
            out = providers.infer(p, [{"role": "user", "content": "hello"}], max_tokens=100, tenant_id="tn_a", conn=self.conn)
        self.assertEqual(out["text"], "hi")
        row = self.conn.execute("SELECT usd_used, usd_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertGreater(row["usd_used"], 0)
        self.assertEqual(row["usd_reserved"], 0)

    def test_f083_failed_external_call_settles_and_counts_input(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-x")
        env = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "100", "POLSIA_PRICE_PER_1K_USD": "0.01"}
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.execute", side_effect=providers.ProviderError("boom")):
            with self.assertRaises(providers.ProviderError):
                providers.infer(p, [{"role": "user", "content": "hello world " * 20}], max_tokens=50, tenant_id="tn_a", conn=self.conn)
        row = self.conn.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 0)
        self.assertGreater(row["tokens_used"], 0)                            # input estimate charged

    def test_f084_local_provider_skips_public_pinning(self):
        captured = {}

        class FakeConn:
            def __init__(self, host, port=None, timeout=None):
                captured["host"] = host

            def request(self, *a, **k):
                pass

            def getresponse(self):
                return object()
        with mock.patch.object(providers, "PRIVATE_ALLOWED", True), \
             mock.patch.object(providers, "resolve_public_host", side_effect=AssertionError("must not validate local")), \
             mock.patch("http.client.HTTPConnection", FakeConn):
            providers._pinned_open("POST", "http://localhost:11434/api/chat", {}, b"{}", 5)
        self.assertEqual(captured["host"], "localhost")

    def test_f086_stream_line_size_is_bounded(self):
        class Resp:
            status = 200
            def readline(self, n=None): return b"x" * (n or 10)
            def read(self, n=None): return b""
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk-x")
        req = p.build_request([{"role": "user", "content": "hi"}], stream=True)
        env = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.01"}
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.preflight"), \
             mock.patch("server.providers._pinned_open", return_value=(object(), Resp())):
            with _scope.active_scope(), self.assertRaises(providers.ProviderError) as cm:
                providers.execute_stream(p, req, lambda line: None)
            self.assertIn("64 KiB", str(cm.exception))

    def test_f088_workers_endpoint_is_admin_only_and_redacted(self):
        self.database.migrate()
        worker.Worker(self.database, worker_id="w1")
        api = api_mod.Api(self.database, auth_limit=100)
        st, p = api.handle("POST", "/api/v1/auth/register", {"email": "a@b.co", "password": "correct horse battery"}, None, "t")
        token = p["data"]["token"]
        st, r = api.handle("GET", "/api/v1/workers", token=token, client="t")
        self.assertEqual(st, 200)
        self.assertEqual(r["data"][0]["worker_id"], "w1")
        for leaked in ("hostname", "pid"):
            self.assertNotIn(leaked, r["data"][0])
        conn = self.database.connect(); conn.execute("UPDATE users SET role='viewer'"); conn.commit(); conn.close()
        st, r = api.handle("GET", "/api/v1/workers", token=token, client="t")
        self.assertEqual(st, 403)

    def test_f090_safe_summary_is_valid_json(self):
        big = {"id": "jb_1", "status": "done", "result": {"text": "y" * 5000, "n": 1}, "error": "e" * 900}
        out = worker.safe_summary(big)
        text = json.dumps(out)
        self.assertLess(len(text), 2500)
        self.assertEqual(json.loads(text)["result"]["n"], 1)      # still valid JSON, no mid-string cut


class TestFinanceHardening(unittest.TestCase):
    def setUp(self):
        self._td, self.database, self.conn = _db()
        finance.create_account(self.conn, "tn_a", "1000", "Cash", "asset")
        finance.create_account(self.conn, "tn_a", "4000", "Revenue", "income")

    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_f091_floats_strings_and_bools_are_rejected(self):
        for bad in (10.5, "10.50", True, -1, "1e3"):
            with self.subTest(value=bad):
                with self.assertRaises(finance.LedgerError):
                    finance.post_entry(self.conn, "tn_a", "bad", [
                        {"account": "1000", "debit_cents": bad}, {"account": "4000", "credit_cents": 1000}])
        ok = finance.post_entry(self.conn, "tn_a", "good", [
            {"account": "1000", "debit_cents": "500"}, {"account": "4000", "credit_cents": 500}])
        self.assertEqual(ok["total_cents"], 500)

    def test_f092_database_trigger_blocks_cross_tenant_lines(self):
        finance.create_account(self.conn, "tn_b", "1000", "Cash B", "asset")
        aid_b = self.conn.execute("SELECT id FROM accounts WHERE tenant_id='tn_b'").fetchone()[0]
        self.conn.execute("INSERT INTO journal_entries (id, tenant_id, memo) VALUES ('je_x', 'tn_a', 'x')")
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO journal_lines (entry_id, account_id, debit_cents, credit_cents) VALUES ('je_x', ?, 100, 0)", (aid_b,))
        self.conn.rollback()
        with self.assertRaises(Exception):
            self.conn.execute("INSERT INTO journal_lines (entry_id, account_id, debit_cents, credit_cents) VALUES ('je_x', ?, 100, 100)", (aid_b,))
        self.conn.rollback()

    def test_f093_trial_balance_ignores_foreign_lines(self):
        finance.post_entry(self.conn, "tn_a", "sale", [{"account": "1000", "debit_cents": 300}, {"account": "4000", "credit_cents": 300}])
        tb = finance.trial_balance(self.conn, "tn_b")
        self.assertEqual(tb["total_debit_cents"], 0)
        self.assertTrue(tb["balanced"])

    def test_f094_idempotent_posting(self):
        a = finance.post_entry(self.conn, "tn_a", "inv", [{"account": "1000", "debit_cents": 700}, {"account": "4000", "credit_cents": 700}], idempotency_key="k1")
        b = finance.post_entry(self.conn, "tn_a", "inv", [{"account": "1000", "debit_cents": 700}, {"account": "4000", "credit_cents": 700}], idempotency_key="k1")
        self.assertEqual(a["id"], b["id"])
        self.assertTrue(b.get("duplicate"))
        self.assertEqual(len(finance.entries(self.conn, "tn_a")), 1)

    def test_f095_currency_and_company_fields(self):
        with self.assertRaises(finance.LedgerError):
            finance.post_entry(self.conn, "tn_a", "x", [{"account": "1000", "debit_cents": 1}, {"account": "4000", "credit_cents": 1}], currency="XYZ")
        with self.assertRaises(finance.LedgerError):   # USD accounts cannot be used in a EUR entry
            finance.post_entry(self.conn, "tn_a", "eur sale", [{"account": "1000", "debit_cents": 100}, {"account": "4000", "credit_cents": 100}], currency="EUR")
        finance.create_account(self.conn, "tn_a", "1002", "Cash EUR", "asset", currency="EUR")
        finance.create_account(self.conn, "tn_a", "4002", "Revenue EUR", "income", currency="EUR")
        e = finance.post_entry(self.conn, "tn_a", "eur sale", [{"account": "1002", "debit_cents": 100}, {"account": "4002", "credit_cents": 100}], currency="EUR")
        self.assertEqual(e["total_cents"], 100)
        acc = finance.list_accounts(self.conn, "tn_a")
        self.assertEqual(acc[0]["currency"], "USD")


if __name__ == "__main__":
    unittest.main()
