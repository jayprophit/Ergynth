"""Stage 109: finance ledger, allocation policy and simulated trading qualification."""
import os
import tempfile
import unittest

from server import db, finance_ledger as fl


class FinanceLedgerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "finance.db")
        self.d = db.Database(self.path)
        self.d.migrate()
        self.c = self.d.connect()
        with self.d.write_transaction() as c:
            for tid in ("t1", "t2"):
                c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
        self.biz = fl.create_account(self.c, "t1", "business", "b1", "asset", "GBP", purpose="cash")
        self.personal = fl.create_account(self.c, "t1", "personal", "p1", "asset", "GBP", purpose="cash")
        self.equity = fl.create_account(self.c, "t1", "business", "b1", "equity", "GBP", purpose="capital")
        self.revenue = fl.create_account(self.c, "t1", "business", "b1", "income", "GBP", purpose="revenue")

    def tearDown(self):
        self.c.close()
        self.d.close()
        self.td.cleanup()

    def _fund(self, amount_minor, key="fund-1", to=None):
        return fl.post_entry(self.c, "t1", owner_type="business", owner_id="b1",
                             idempotency_key=key, description="owner capital",
                             lines=[{"account_id": to or self.biz["id"], "direction": "debit", "amount_minor": amount_minor},
                                    {"account_id": self.equity["id"], "direction": "credit", "amount_minor": amount_minor}])

    def test_migration_031_present(self):
        names = {r[0] for r in self.c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("fin_accounts", "fin_journal_entries", "fin_postings", "fin_allocation_policies",
                  "fin_positions", "fin_sim_trades", "fin_reinvestments"):
            self.assertIn(t, names)
        self.assertGreaterEqual(self.d.expected_version(), 31)

    def test_double_entry_balance_and_idempotency(self):
        res = self._fund(50000)
        self.assertFalse(res["duplicate_suppressed"])
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 50000)
        self.assertEqual(fl.account_balance(self.c, self.equity["id"]), 50000)
        again = self._fund(50000)
        self.assertTrue(again["duplicate_suppressed"])
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 50000)
        tb = fl.trial_balance(self.c, "t1")
        self.assertTrue(tb["balanced"])
        self.assertEqual(tb["per_currency"]["GBP"]["debit_minor"], 50000)
        with self.assertRaises(fl.FinanceError):
            fl._post_entry_in_tx(self.c, "t1", owner_type="business", owner_id="b1",
                                 idempotency_key="bad", description="unbalanced",
                                 lines=[{"account_id": self.biz["id"], "direction": "debit", "amount_minor": 10},
                                        {"account_id": self.equity["id"], "direction": "credit", "amount_minor": 9}],
                                 extra_owners=None)
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.post_entry(self.c, "t1", owner_type="business", owner_id="b1", idempotency_key="fund-1",
                          description="owner capital",
                          lines=[{"account_id": self.biz["id"], "direction": "debit", "amount_minor": 60000},
                                 {"account_id": self.equity["id"], "direction": "credit", "amount_minor": 60000}])
        self.assertEqual(ctx.exception.code, "conflict")

    def test_reversal_creates_compensating_entry(self):
        res = self._fund(50000)
        rev = fl.reverse_entry(self.c, "t1", entry_id=res["entry_id"], idempotency_key="rev-1", reason="mistake")
        self.assertFalse(rev["duplicate_suppressed"])
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 0)
        entry = self.c.execute("SELECT reversal_of,kind FROM fin_journal_entries WHERE id=?", (rev["entry_id"],)).fetchone()
        self.assertEqual(entry["reversal_of"], res["entry_id"])
        self.assertEqual(entry["kind"], "reversal")
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])

    def test_owner_separation_and_recorded_distribution(self):
        self._fund(100000)
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.post_entry(self.c, "t1", owner_type="business", owner_id="b1", idempotency_key="cross",
                          description="mix owners",
                          lines=[{"account_id": self.biz["id"], "direction": "debit", "amount_minor": 100},
                                 {"account_id": self.personal["id"], "direction": "credit", "amount_minor": 100}])
        self.assertEqual(ctx.exception.code, "owner_scope")
        dist = fl.owner_distribution(self.c, "t1", from_owner_id="b1", to_owner_id="p1", currency="GBP",
                                     amount_minor=20000, idempotency_key="dist-1")
        self.assertIn("entry_id", dist)
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 80000)
        self.assertEqual(fl.account_balance(self.c, self.personal["id"]), 20000)
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.owner_distribution(self.c, "t1", from_owner_id="b1", to_owner_id="p1", currency="GBP",
                                  amount_minor=999999, idempotency_key="dist-2")
        self.assertEqual(ctx.exception.code, "insufficient_funds")
        # business funds never enter the personal account implicitly: personal balance only changes via distribution
        self.assertEqual(fl.account_balance(self.c, self.personal["id"]), 20000)

    def test_cash_balances_exclude_protected_accounts(self):
        self._fund(180000, key="fund-avail")
        reserve = fl.create_account(self.c, "t1", "business", "b1", "asset", "GBP", purpose="reserve", restricted=True)
        self._fund(120000, key="to-reserve", to=reserve["id"])
        cash = fl.cash_balances(self.c, "t1", "business", "b1", "GBP")
        self.assertEqual(cash["available_minor"], 180000)
        self.assertEqual(cash["protected_minor"], 120000)

    def test_allocation_plan_example_and_conservative_surplus(self):
        self._fund(2000000)  # GBP 20,000.00 monthly revenue held as cash
        policy = fl.create_policy(self.c, "t1", owner_type="business", owner_id="b1", created_by="u1", buckets=[
            {"bucket": "business_expansion", "bps": 4000},
            {"bucket": "long_term_investment", "bps": 2000},
            {"bucket": "trading_capital", "bps": 1000},
            {"bucket": "reserves", "bps": 1500},
            {"bucket": "owner_distribution", "bps": 1500},
        ])
        plan = fl.plan_allocation(self.c, "t1", owner_type="business", owner_id="b1", currency="GBP",
                                  operating_reserve_minor=1200000, committed_obligations_minor=300000,
                                  additional_reserves_minor=0)
        self.assertEqual(plan["available_surplus_minor"], 500000)
        self.assertEqual(plan["allocations"], {
            "business_expansion": 200000, "long_term_investment": 100000, "trading_capital": 50000,
            "reserves": 75000, "owner_distribution": 75000})
        self.assertEqual(sum(plan["allocations"].values()), 500000)
        self.assertEqual(plan["unallocated_minor"], 0)
        self.assertEqual(plan["live_allocated_minor"], 0)
        self.assertFalse(plan["live_authorised"])
        self.assertEqual(plan["policy_id"], policy["policy_id"])
        # never beyond available cash
        tight = fl.plan_allocation(self.c, "t1", owner_type="business", owner_id="b1", currency="GBP",
                                   operating_reserve_minor=2500000)
        self.assertEqual(tight["available_surplus_minor"], 0)
        self.assertEqual(tight["allocations"], {})
        self.assertEqual(tight["unallocated_minor"], 0)

    def test_policy_versioning_and_live_allocation_defaults(self):
        p1 = fl.create_policy(self.c, "t1", owner_type="business", owner_id="b1", created_by="u1",
                              buckets=[{"bucket": "reserves", "bps": 10000}])
        p2 = fl.create_policy(self.c, "t1", owner_type="business", owner_id="b1", created_by="u1",
                              buckets=[{"bucket": "reserves", "bps": 5000},
                                       {"bucket": "trading_capital", "bps": 5000}], max_total_minor=100000)
        self.assertEqual((p1["version"], p2["version"]), (1, 2))
        self.assertEqual(fl.latest_policy(self.c, "t1", "business", "b1")["policy_id"], p2["policy_id"])
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.create_policy(self.c, "t1", owner_type="business", owner_id="b1", created_by="u1",
                             buckets=[{"bucket": "reserves", "bps": 6000}, {"bucket": "trading_capital", "bps": 5000}])
        self.assertEqual(ctx.exception.code, "invalid_policy")
        with self.assertRaises(fl.FinanceError):
            fl.create_policy(self.c, "t1", owner_type="business", owner_id="b1", created_by="u1",
                             buckets=[{"bucket": "reserves", "bps": 10000}], mode="simulation", live_bps=1000)
        # explicit policy reference still yields a simulation-only plan
        self._fund(500000)
        plan = fl.plan_allocation(self.c, "t1", owner_type="business", owner_id="b1", currency="GBP", policy_id=p1["policy_id"])
        self.assertEqual(plan["allocated_minor"], 500000)
        self.assertEqual(plan["live_allocated_minor"], 0)

    def test_paper_buy_sell_realised_profit_and_loss(self):
        self._fund(30000, key="fund-t")
        buy = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="ASSET", side="buy",
                             quantity_micros=1_000_000, price_micros=100_000_000, currency="GBP",
                             fee_bps=100, slippage_bps=0, idempotency_key="trade-buy-1")
        self.assertEqual(buy["gross_minor"], 10000)
        self.assertEqual(buy["fee_minor"], 100)
        self.assertEqual(buy["net_minor"], 10100)
        self.assertTrue(buy["simulated"])
        sell = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="ASSET", side="sell",
                              quantity_micros=1_000_000, price_micros=120_000_000, currency="GBP",
                              fee_bps=100, slippage_bps=0, idempotency_key="trade-sell-1")
        self.assertEqual(sell["gross_minor"], 12000)
        self.assertEqual(sell["fee_minor"], 120)
        self.assertEqual(sell["net_minor"], 11880)
        self.assertEqual(sell["realised_pnl_minor"], 1780)
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 30000 - 10100 + 11880)
        stmt = fl.financial_statement(self.c, "t1", "business", "b1")
        self.assertEqual(stmt["net_profit"]["GBP"], 1780)
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])
        # losing sell
        fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="ASSET", side="buy",
                       quantity_micros=1_000_000, price_micros=200_000_000, currency="GBP",
                       fee_bps=0, idempotency_key="trade-buy-2")
        loss = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="ASSET", side="sell",
                              quantity_micros=1_000_000, price_micros=150_000_000, currency="GBP",
                              fee_bps=0, idempotency_key="trade-sell-2")
        self.assertEqual(loss["realised_pnl_minor"], -5000)
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])

    def test_slippage_and_insufficient_funds_or_position(self):
        self._fund(10000, key="fund-s")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                           quantity_micros=1_000_000, price_micros=200_000_000, fee_bps=0, idempotency_key="too-big")
        self.assertEqual(ctx.exception.code, "insufficient_funds")
        order = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                               quantity_micros=500_000, price_micros=100_000_000, fee_bps=0, slippage_bps=100,
                               idempotency_key="slip-1")
        self.assertEqual(order["exec_price_micros"], 101_000_000)
        self.assertEqual(order["gross_minor"], 5050)
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="sell",
                           quantity_micros=900_000, price_micros=100_000_000, idempotency_key="oversell")
        self.assertEqual(ctx.exception.code, "insufficient_position")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_sim_trades WHERE tenant_id='t1'").fetchone()[0], 1)

    def test_deterministic_risk_controls(self):
        self._fund(500000, key="fund-r")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                           quantity_micros=1_000_000, price_micros=100_000_000,
                           idempotency_key="risk-kill", risk_limits={"kill_switch": True})
        self.assertEqual(ctx.exception.code, "risk_rejected")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                           quantity_micros=1_000_000, price_micros=100_000_000,
                           idempotency_key="risk-order", risk_limits={"max_order_minor": 5000})
        self.assertEqual(ctx.exception.code, "risk_rejected")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                           quantity_micros=1_000_000, price_micros=100_000_000,
                           idempotency_key="risk-position", risk_limits={"max_position_minor": 5000})
        self.assertEqual(ctx.exception.code, "risk_rejected")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                           quantity_micros=1_000_000, price_micros=100_000_000,
                           idempotency_key="risk-exposure", risk_limits={"max_exposure_minor": 5000})
        self.assertEqual(ctx.exception.code, "risk_rejected")
        # daily loss limit
        fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="buy",
                       quantity_micros=2_000_000, price_micros=100_000_000, idempotency_key="buy-for-loss")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="sell",
                           quantity_micros=2_000_000, price_micros=50_000_000, idempotency_key="big-loss",
                           risk_limits={"max_daily_loss_minor": 5000})
        self.assertEqual(ctx.exception.code, "risk_rejected")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_sim_trades WHERE tenant_id='t1'").fetchone()[0], 1)

    def test_trade_idempotency_and_conflict(self):
        self._fund(500000, key="fund-i")
        first = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="Y", side="buy",
                               quantity_micros=1_000_000, price_micros=100_000_000,
                               fee_bps=10, idempotency_key="same-key")
        second = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="Y", side="buy",
                                quantity_micros=1_000_000, price_micros=100_000_000,
                                fee_bps=10, idempotency_key="same-key")
        self.assertTrue(second["duplicate_suppressed"])
        self.assertEqual(first["trade_id"], second["trade_id"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_sim_trades WHERE tenant_id='t1'").fetchone()[0], 1)
        self.assertEqual(fl.account_balance(self.c, self.biz["id"]), 500000 - 10010)
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="Y", side="buy",
                           quantity_micros=2_000_000, price_micros=100_000_000,
                           fee_bps=10, idempotency_key="same-key")
        self.assertEqual(ctx.exception.code, "conflict")

    def test_reinvestment_of_realised_profit_only_once(self):
        self._fund(30000, key="fund-reinv")
        buy = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="Z", side="buy",
                             quantity_micros=1_000_000, price_micros=100_000_000, idempotency_key="z-buy")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.reinvest_realised(self.c, "t1", trade_id=buy["trade_id"], buckets=[{"bucket": "reserves", "bps": 10000}],
                                 idempotency_key="reinv-buy")
        self.assertEqual(ctx.exception.code, "no_realised_profit")
        sell = fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="Z", side="sell",
                              quantity_micros=1_000_000, price_micros=120_000_000, idempotency_key="z-sell")
        self.assertEqual(sell["realised_pnl_minor"], 2000)
        plan = fl.reinvest_realised(self.c, "t1", trade_id=sell["trade_id"],
                                    buckets=[{"bucket": "business_expansion", "bps": 5000},
                                             {"bucket": "reserves", "bps": 5000}], idempotency_key="reinv-1")
        self.assertEqual(plan["allocations"], {"business_expansion": 1000, "reserves": 1000})
        self.assertEqual(plan["total_minor"], 2000)
        dup = fl.reinvest_realised(self.c, "t1", trade_id=sell["trade_id"],
                                   buckets=[{"bucket": "business_expansion", "bps": 5000},
                                            {"bucket": "reserves", "bps": 5000}], idempotency_key="reinv-1")
        self.assertTrue(dup["duplicate_suppressed"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM fin_reinvestments WHERE trade_id=?", (sell["trade_id"],)).fetchone()[0], 2)
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.reinvest_realised(self.c, "t1", trade_id=sell["trade_id"],
                                 buckets=[{"bucket": "reserves", "bps": 10000}], idempotency_key="reinv-2")
        self.assertEqual(ctx.exception.code, "conflict")
        self.assertTrue(fl.trial_balance(self.c, "t1")["balanced"])

    def test_tenant_isolation(self):
        self._fund(50000, key="t1-fund")
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.post_entry(self.c, "t2", owner_type="business", owner_id="b1", idempotency_key="steal",
                          description="cross tenant",
                          lines=[{"account_id": self.biz["id"], "direction": "debit", "amount_minor": 100},
                                 {"account_id": self.equity["id"], "direction": "credit", "amount_minor": 100}])
        self.assertEqual(ctx.exception.code, "unknown_account")
        self.assertEqual(fl.trial_balance(self.c, "t2")["per_currency"], {})
        self.assertIsNone(fl.latest_policy(self.c, "t2", "business", "b1"))

    def test_backup_restore_preserves_ledger(self):
        self._fund(50000, key="backup-fund")
        fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="B", side="buy",
                       quantity_micros=1_000_000, price_micros=100_000_000, idempotency_key="backup-buy")
        backup = self.d.backup_with_manifest(os.path.join(self.td.name, "finance-backup.db"))
        fl.post_entry(self.c, "t1", owner_type="business", owner_id="b1", idempotency_key="after-backup",
                      description="additional revenue",
                      lines=[{"account_id": self.biz["id"], "direction": "debit", "amount_minor": 7000},
                             {"account_id": self.revenue["id"], "direction": "credit", "amount_minor": 7000}])
        self.assertTrue(self.d.restore(backup["backup"], expected_schema_version=self.d.expected_version())["ok"])
        c2 = self.d.connect()
        try:
            self.assertEqual(fl.account_balance(c2, self.biz["id"]), 50000 - 10000)
            self.assertIsNone(c2.execute("SELECT 1 FROM fin_journal_entries WHERE idempotency_key='after-backup'").fetchone())
            self.assertTrue(fl.trial_balance(c2, "t1")["balanced"])
        finally:
            c2.close()

    def test_live_accounts_and_invalid_inputs_rejected(self):
        with self.assertRaises(fl.FinanceError) as ctx:
            fl.create_account(self.c, "t1", "business", "b1", "asset", "GBP", mode="live")
        self.assertEqual(ctx.exception.code, "live_not_authorised")
        with self.assertRaises(fl.FinanceError):
            fl.money_to_minor(True)
        self.assertEqual(fl.money_to_minor("123.455"), 12346)
        self.assertEqual(fl.minor_to_money(12346), "123.46")
        with self.assertRaises(fl.FinanceError):
            fl.paper_trade(self.c, "t1", owner_type="business", owner_id="b1", symbol="X", side="hold",
                           quantity_micros=1, price_micros=1, idempotency_key="bad-side")


if __name__ == "__main__":
    unittest.main()
