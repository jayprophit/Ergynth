"""Stage 109A: consolidation of legacy capital_* subsystem into canonical finance_ledger."""
import os
import tempfile
import unittest

from server import capital as cap, db, finance_consolidation as fc, finance_ledger as fl


def _policy():
    return ({"business_expansion": 3500, "long_term_investment": 2000, "trading": 1000,
             "reserves": 1500, "research_development": 1000, "owner_distribution": 1000},
            {"business_reinvestment": 5000, "retained_investment": 3000, "additional_reserves": 2000})


class FinanceConsolidationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "consol.db")
        self.d = db.Database(self.path)
        self.d.migrate()
        self.c = self.d.connect()
        with self.d.write_transaction() as c:
            for tid in ("t1", "t2"):
                c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
        a, r = _policy()
        cap.set_policy(self.c, "t1", "business", allocation=a, reinvestment=r)
        self.earn = cap.record_earnings(self.c, "t1", "business", revenue_minor=10_000_000,
                                        expenses_minor=6_000_000, tax_minor=1_000_000,
                                        protected_reserves_minor=1_000_000, idempotency_key="m1")
        self.gain = cap.simulate_trade(self.c, "t1", "business", asset="SIM_ETF", principal_minor=200_000,
                                       gross_gain_minor=20_000, fees_minor=2_000, idempotency_key="trade-1")
        self.loss = cap.simulate_trade(self.c, "t1", "business", asset="SIM_RISK", principal_minor=100_000,
                                       gross_gain_minor=-5_000, fees_minor=1_000, idempotency_key="trade-2")
        self.legacy_journals = self.c.execute("SELECT COUNT(*) FROM capital_journals WHERE tenant_id='t1'").fetchone()[0]
        self.legacy_accounts = self.c.execute(
            "SELECT scope,name,currency,balance_minor FROM capital_accounts WHERE tenant_id='t1' ORDER BY scope,name").fetchall()
        self.legacy_summary = cap.summary(self.c, "t1", "business")

    def tearDown(self):
        self.c.close()
        self.d.close()
        self.td.cleanup()

    def test_migration_033_present(self):
        self.assertGreaterEqual(self.d.expected_version(), 33)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM finance_consolidation_state").fetchone()[0], 0)

    def test_adoption_translates_journals_and_balances(self):
        res = fc.adopt_legacy_capital(self.c, "t1")
        self.assertFalse(res["already_adopted"])
        self.assertEqual(res["translated_journals"], self.legacy_journals)
        self.assertTrue(res["verification"]["digest_valid"])
        self.assertTrue(res["verification"]["balances_match"])
        self.assertTrue(res["canonical_trial_balance"]["balanced"])
        # canonical balances mirror the legacy capital balances per account
        stmt = fl.financial_statement(self.c, "t1", "business", "legacy:business")
        self.assertEqual(stmt["net_profit"]["GBP"], self.legacy_summary["profit_and_loss"]["net_income_minor"])
        self.assertEqual(stmt["assets"]["GBP"], self.legacy_summary["balance_sheet"]["assets_minor"])
        self.assertEqual(stmt["liabilities"]["GBP"], self.legacy_summary["balance_sheet"]["liabilities_minor"])
        # every legacy journal has a canonical counterpart with provenance key
        keys = {r["idempotency_key"] for r in self.c.execute(
            "SELECT idempotency_key FROM fin_journal_entries WHERE tenant_id='t1' AND kind=?", (fc.ADOPTION_KIND,)).fetchall()}
        legacy_ids = {r["id"] for r in self.c.execute("SELECT id FROM capital_journals WHERE tenant_id='t1'").fetchall()}
        self.assertEqual(keys, {"legacy-capital:" + i for i in legacy_ids})

    def test_adoption_is_idempotent(self):
        first = fc.adopt_legacy_capital(self.c, "t1")
        count_after_first = self.c.execute("SELECT COUNT(*) FROM fin_journal_entries WHERE tenant_id='t1'").fetchone()[0]
        second = fc.adopt_legacy_capital(self.c, "t1")
        self.assertTrue(second["already_adopted"])
        self.assertEqual(second["ledger_digest"], first["ledger_digest"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_journal_entries WHERE tenant_id='t1'").fetchone()[0],
                         count_after_first)
        self.assertTrue(second["verification"]["digest_valid"])
        self.assertTrue(second["verification"]["balances_match"])

    def test_legacy_rows_and_balances_preserved(self):
        fc.adopt_legacy_capital(self.c, "t1")
        after_accounts = self.c.execute(
            "SELECT scope,name,currency,balance_minor FROM capital_accounts WHERE tenant_id='t1' ORDER BY scope,name").fetchall()
        self.assertEqual([tuple(r) for r in after_accounts], [tuple(r) for r in self.legacy_accounts])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM capital_journals WHERE tenant_id='t1'").fetchone()[0],
                         self.legacy_journals)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM capital_trades WHERE tenant_id='t1'").fetchone()[0], 2)

    def test_legacy_writes_read_only_after_adoption_but_canonical_open(self):
        fc.adopt_legacy_capital(self.c, "t1")
        with self.assertRaises((cap.CapitalError, fc.ConsolidationError)):
            cap.record_earnings(self.c, "t1", "business", revenue_minor=1000, idempotency_key="blocked-earn")
        with self.assertRaises((cap.CapitalError, fc.ConsolidationError)):
            cap.simulate_trade(self.c, "t1", "business", asset="X", principal_minor=10,
                               gross_gain_minor=0, fees_minor=0, idempotency_key="blocked-trade")
        with self.assertRaises(fc.ConsolidationError) as ctx:
            cap.set_policy(self.c, "t1", "business", allocation={"trading": 10000},
                           reinvestment={"business_reinvestment": 10000})
        self.assertEqual(ctx.exception.code, "legacy_read_only")
        # canonical ledger remains writable and balanced
        cash = fl.create_account(self.c, "t1", "business", "legacy:business", "asset", "GBP", purpose="cash")
        equity = fl.create_account(self.c, "t1", "business", "legacy:business", "equity", "GBP", purpose="capital")
        cash_before = fl.account_balance(self.c, cash["id"])
        fl.post_entry(self.c, "t1", owner_type="business", owner_id="legacy:business",
                      idempotency_key="post-adoption-capital", description="canonical writable after adoption",
                      lines=[{"account_id": cash["id"], "direction": "debit", "amount_minor": 5000},
                             {"account_id": equity["id"], "direction": "credit", "amount_minor": 5000}])
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])
        self.assertEqual(fl.account_balance(self.c, cash["id"]), cash_before + 5000)

    def test_other_tenant_unaffected_and_not_mixed(self):
        fc.adopt_legacy_capital(self.c, "t1")
        # t2 is not adopted: no state, no canonical rows, legacy still writable
        self.assertFalse(fc.is_adopted(self.c, "t2"))
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_journal_entries WHERE tenant_id='t2'").fetchone()[0], 0)
        cap.set_policy(self.c, "t2", "individual", allocation={"trading": 10000},
                       reinvestment={"retained_investment": 10000})
        e = cap.record_earnings(self.c, "t2", "individual", revenue_minor=1000, idempotency_key="p1")
        self.assertEqual(e["allocations_minor"], {"trading": 1000})
        self.assertFalse(fc.is_adopted(self.c, "t2"))
        # adopting t2 afterwards works and stays tenant-scoped
        res = fc.adopt_legacy_capital(self.c, "t2")
        self.assertTrue(res["verification"]["balances_match"])
        self.assertTrue(fl.trial_balance(self.c, "t2")["balanced"])
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])
        t2_owners = {r["owner_id"] for r in self.c.execute(
            "SELECT owner_id FROM fin_journal_entries WHERE tenant_id='t2'").fetchall()}
        self.assertEqual(t2_owners, {"legacy:individual"})

    def test_every_translated_journal_is_balanced(self):
        fc.adopt_legacy_capital(self.c, "t1")
        rows = self.c.execute(
            "SELECT p.entry_id, SUM(CASE WHEN p.direction='debit' THEN p.amount_minor ELSE 0 END) d, "
            "SUM(CASE WHEN p.direction='credit' THEN p.amount_minor ELSE 0 END) c "
            "FROM fin_postings p JOIN fin_journal_entries e ON e.id=p.entry_id "
            "WHERE e.tenant_id='t1' AND e.kind=? GROUP BY p.entry_id", (fc.ADOPTION_KIND,)).fetchall()
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(int(r["d"]), int(r["c"]))

    def test_verify_reports_not_adopted_for_unknown_tenant(self):
        v = fc.verify_consolidation(self.c, "t1")
        self.assertFalse(v["adopted"])
        self.assertFalse(v["digest_valid"])
        self.assertFalse(v["balances_match"])


if __name__ == "__main__":
    unittest.main()
