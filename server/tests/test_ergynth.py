"""Ergynth review fixes: pricing, global cap, reconcile charging, router modes, consensus, currency isolation."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, finance, jobs, providers, router


def _db():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "x.db")); d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); c.commit()
    return td, d, c


class TestSpendControls(unittest.TestCase):
    def setUp(self):
        self._td, self.database, self.conn = _db()
    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_f096_missing_or_invalid_price_blocks_external(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        for price in ("", "abc", "-1", "0"):
            with self.subTest(price=price):
                with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": price}):
                    self.assertFalse(providers.spend_allowed(p))
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.02"}):
            self.assertTrue(providers.spend_allowed(p))
        self.assertTrue(providers.spend_allowed(providers.MockProvider()))  # free
        with self.assertRaises(providers.ProviderError):
            providers.price_usd(1000)                                        # active + unconfigured → raise

    def test_f097_system_wide_ceiling_across_tenants(self):
        env = {"POLSIA_MAX_SPEND_USD": "1", "POLSIA_PRICE_PER_1K_USD": "1", "POLSIA_ALLOW_PAID": "1"}
        with mock.patch.dict(os.environ, env):
            self.conn.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id, usd_limit) VALUES ('tn_a', 1), ('tn_b', 1)")
            self.conn.commit()
            a = jobs.budget_reserve(self.conn, "tn_a", 100, 0.6)          # 0.6 of the 1.00 system cap
            self.assertIsNotNone(a)
            # tenant B's own usd_limit allows 0.6, but the SYSTEM cap has only 0.4 left
            self.assertIsNone(jobs.budget_reserve(self.conn, "tn_b", 100, 0.6))
            b = jobs.budget_reserve(self.conn, "tn_b", 100, 0.3)
            self.assertIsNotNone(b)

    def test_f098_reconcile_charges_reserved_usd(self):
        with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "5"}):
            rid = jobs.budget_reserve(self.conn, "tn_a", 1000, 0.5)
        self.conn.execute("UPDATE budget_reservations SET created_at = '2000-01-01T00:00:00.000000Z' WHERE id = ?", (rid,))
        self.conn.commit()
        self.assertEqual(jobs.budget_reconcile(self.conn, older_than_seconds=1), 1)
        row = self.conn.execute("SELECT usd_used, usd_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertAlmostEqual(row["usd_used"], 0.5)
        self.assertEqual(row["usd_reserved"], 0)
        self.assertEqual(row["tokens_used"], 1000)


class TestRouterModes(unittest.TestCase):
    AVAIL = ["openai", "anthropic", "gemini", "ollama", "llamacpp", "genesis", "groq"]

    def test_f099_modes_are_distinct(self):
        routes = {m: router.route(m, self.AVAIL) for m in ("hybrid", "hive", "byok", "auto", "free_first", "genesis", "offline")}
        for m, r in routes.items():
            self.assertEqual(set(r), set(self.AVAIL) if m in ("hybrid", "hive", "byok", "auto", "free_first") else set(r), m)
        self.assertEqual(routes["hybrid"][0], "genesis")
        self.assertEqual(routes["hive"][0], "genesis")
        self.assertNotEqual(routes["hive"][1], routes["auto"][1])     # hive spreads adapters after genesis
        self.assertEqual(routes["byok"][0], "gemini")                  # third-party (user keys) first
        self.assertEqual(routes["free_first"][0], "ollama")
        self.assertNotEqual(routes["hybrid"], routes["free_first"])

    def test_f100_consensus_compares_independent_results(self):
        out = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "the quick brown fox" if k == "openai" else "the quick brown fox"})
        self.assertTrue(out["agreed"]); self.assertEqual(out["similarity"], 1.0)
        out2 = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "alpha beta gamma" if k == "openai" else "totally different answer"})
        self.assertFalse(out2["agreed"]); self.assertLess(out2["similarity"], 0.6)
        calls = []
        def flaky(k):
            calls.append(k)
            if k == "openai": raise RuntimeError("down")
            return {"text": "only one"}
        out3 = router.run_consensus(["openai", "anthropic"], flaky)
        self.assertFalse(out3["agreed"]); self.assertEqual(out3["chosen"], "only one")
        self.assertIn("error", out3["results"]["openai"])
        with self.assertRaises(providers.ProviderError):
            router.run_consensus(["openai"], lambda k: (_ for _ in ()).throw(RuntimeError("x")))

    def test_f099_provider_from_env_uses_catalogue(self):
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER": "gemini", "POLSIA_PROVIDER_KEY": "K", "POLSIA_PROVIDER_MODEL": "gemini-x"}):
            self.assertIsInstance(providers.provider_from_env(), providers.GeminiProvider)
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER": "openrouter", "POLSIA_PROVIDER_KEY": "K"}):
            p = providers.provider_from_env(); self.assertIsInstance(p, providers.OpenAICompatProvider); self.assertIn("openrouter", p.url)
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER": "ollama"}):
            self.assertIsInstance(providers.provider_from_env(), providers.OllamaProvider)
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER": "nonsense"}):
            with self.assertRaises(providers.ProviderError):
                providers.provider_from_env()


class TestFinanceIsolation(unittest.TestCase):
    def setUp(self):
        self._td, self.database, self.conn = _db()
        finance.create_account(self.conn, "tn_a", "1000", "Cash USD", "asset", currency="USD")
        finance.create_account(self.conn, "tn_a", "4000", "Revenue USD", "income", currency="USD")
        finance.create_account(self.conn, "tn_a", "1001", "Cash EUR", "asset", currency="EUR")
        finance.create_account(self.conn, "tn_a", "4001", "Revenue EUR", "income", currency="EUR")
    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_f101_entry_currency_must_match_accounts(self):
        ok = finance.post_entry(self.conn, "tn_a", "usd", [{"account": "1000", "debit_cents": 10}, {"account": "4000", "credit_cents": 10}], currency="USD")
        self.assertEqual(ok["total_cents"], 10)
        with self.assertRaises(finance.LedgerError):
            finance.post_entry(self.conn, "tn_a", "mixed", [{"account": "1000", "debit_cents": 10}, {"account": "4001", "credit_cents": 10}], currency="USD")
        eur = finance.post_entry(self.conn, "tn_a", "eur", [{"account": "1001", "debit_cents": 20}, {"account": "4001", "credit_cents": 20}], currency="EUR")
        self.assertEqual(eur["total_cents"], 20)


class TestReview2(unittest.TestCase):
    def setUp(self):
        self._td, self.database, self.conn = _db()
    def tearDown(self):
        self.conn.close(); self._td.cleanup()

    def test_f104_local_inference_is_not_priced(self):
        q = providers.build_provider("ollama", "llama3")   # kind=local, not Mock
        env = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "0"}
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.preflight"), mock.patch("server.providers.execute", return_value=b"{}"), \
             mock.patch.object(providers.OllamaProvider, "parse_response", return_value={"text": "ok", "usage": {"input_tokens": 3, "output_tokens": 2}, "stop_reason": "stop"}):
            os.environ.pop("POLSIA_PRICE_PER_1K_USD", None)
            out = providers.infer(q, [{"role": "user", "content": "hi"}], tenant_id="tn_a", conn=self.conn)
        self.assertEqual(out["text"], "ok")
        row = self.conn.execute("SELECT usd_used, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["usd_used"], 0.0)
        self.assertEqual(providers.provenance(q)["kind"], "local")

    def test_f105_external_requires_tenant_context(self):
        ext = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        env = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.01"}
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.execute") as ex:
            with self.assertRaises(providers.ProviderError) as cm:
                providers.infer(ext, [{"role": "user", "content": "hi"}])
            self.assertIn("durable budget reservation", str(cm.exception))
            ex.assert_not_called()
            with self.assertRaises(providers.ProviderError):
                providers.infer(ext, [{"role": "user", "content": "hi"}], tenant_id="tn_a", conn=None)

    def test_f106_non_finite_limits_rejected(self):
        for bad in (float("nan"), float("inf"), float("-inf"), -1.0):
            self.assertIsNone(jobs.budget_reserve(self.conn, "tn_a", 10, bad))
        self.assertIsNone(jobs.budget_reserve(self.conn, "tn_a", 10, 1e12))
        with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "inf", "POLSIA_PRICE_PER_1K_USD": "0.01", "POLSIA_ALLOW_PAID": "1"}):
            self.assertFalse(providers.spend_allowed(providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")))
        with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "nan"}):
            self.assertFalse(providers.spend_allowed(providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")))

    def test_f107_empty_and_contradictory_consensus(self):
        empty = lambda k: {"text": "   "}
        with self.assertRaises(providers.ProviderError):
            router.run_consensus(["openai", "anthropic"], empty)
        half = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "something" if k == "openai" else ""})
        self.assertFalse(half["agreed"]); self.assertEqual(half["similarity"], 0.0)
        self.assertIn("anthropic", half["empty_providers"]); self.assertIn("not factual", half["note"])
        contra = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "approve the loan" if k == "openai" else "reject the loan"})
        self.assertFalse(contra["agreed"]); self.assertLess(contra["similarity"], 0.6)

    def test_f108_trial_balance_never_mixes_currencies(self):
        finance.create_account(self.conn, "tn_a", "1000", "Cash USD", "asset", currency="USD")
        finance.create_account(self.conn, "tn_a", "4000", "Rev USD", "income", currency="USD")
        finance.create_account(self.conn, "tn_a", "1001", "Cash EUR", "asset", currency="EUR")
        finance.create_account(self.conn, "tn_a", "4001", "Rev EUR", "income", currency="EUR")
        finance.post_entry(self.conn, "tn_a", "u", [{"account": "1000", "debit_cents": 500}, {"account": "4000", "credit_cents": 500}], currency="USD")
        finance.post_entry(self.conn, "tn_a", "e", [{"account": "1001", "debit_cents": 900}, {"account": "4001", "credit_cents": 900}], currency="EUR")
        tb = finance.trial_balance(self.conn, "tn_a")
        self.assertIsNone(tb["total_debit_cents"])          # mixed currencies: no combined total
        self.assertEqual(tb["totals_by_currency"]["USD"]["debit_cents"], 500)
        self.assertEqual(tb["totals_by_currency"]["EUR"]["debit_cents"], 900)
        self.assertTrue(tb["balanced"])
        self.assertEqual({a["currency"] for a in tb["accounts"]}, {"USD", "EUR"})

