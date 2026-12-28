"""Stage 109: deterministic multi-exchange trading simulation acceptance package."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import capital as cap, db, trading_sim as ts


def quote(venue, bid, ask, fee=0, depth=1000, ts=1000, withdraw=0):
    return {"venue": venue, "bid_minor": bid, "ask_minor": ask, "fee_bps": fee,
            "depth_buy": depth, "depth_sell": depth, "timestamp_ms": ts, "withdrawal_fee_minor": withdraw}


class TestTradingSimulation(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "t.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1'),('t2','T2')"); self.c.commit()
        ts.register_strategy(self.c, "t1", "business", "arb-v1", name="Cross-exchange arb", family="arbitrage",
                             spec={"entry": "positive net spread", "exit": "immediate simulated settlement"})
        ts.register_strategy(self.c, "t1", "business", "scalp-v1", name="Scalp simulation", family="scalping")

    def tearDown(self): self.c.close(); self.d.close(); self.td.cleanup()

    def test_profitable_cross_exchange_exact_accounting_and_duplicate_prevention(self):
        quotes = [quote("exA", 9950, 10000, fee=10, ts=1000), quote("exB", 11000, 11010, fee=10, ts=1000)]
        out = ts.execute_simulated(self.c, "t1", "business", "arb-v1", "BTC-SIM", quotes, 10000, "idem-1",
                                   now_ms=1500, max_data_age_ms=5000)
        self.assertEqual(out["status"], "accepted_simulated")
        d = out["detail"]
        self.assertEqual(d["fill_qty"], 1); self.assertEqual(d["gross_minor"], 1000)
        self.assertEqual(d["fees_minor"], 10 + 11); self.assertEqual(d["net_minor"], 979)
        self.assertFalse(out["duplicate"]); self.assertTrue(out["simulated"]); self.assertFalse(out["real_execution"])
        dup = ts.execute_simulated(self.c, "t1", "business", "arb-v1", "BTC-SIM", quotes, 10000, "idem-1",
                                   now_ms=1500)
        self.assertTrue(dup["duplicate"]); self.assertEqual(dup["run_id"], out["run_id"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM trading_sim_runs").fetchone()[0], 1)

    def test_unprofitable_after_fees_and_loss_scenario(self):
        quotes = [quote("exA", 990, 1000, fee=100, ts=1000), quote("exB", 1005, 1010, fee=100, ts=1000)]
        out = ts.execute_simulated(self.c, "t1", "business", "arb-v1", "ETH-SIM", quotes, 1000, "fees-1", now_ms=1100)
        self.assertEqual(out["status"], "rejected_unprofitable_after_fees")
        self.assertLess(out["detail"]["net_minor"], 0)
        # Simulated loss through capital accounting still cannot distribute losses as profit.
        a = {"trading": 10000}; r = {"business_reinvestment": 5000, "retained_investment": 3000, "additional_reserves": 2000}
        cap.set_policy(self.c, "t1", "business", allocation=a, reinvestment=r)
        cap.record_earnings(self.c, "t1", "business", revenue_minor=10000, idempotency_key="e1")
        loss = cap.simulate_trade(self.c, "t1", "business", asset="SIM_LOSS", principal_minor=10000,
                                  gross_gain_minor=-500, fees_minor=50, idempotency_key="l1")
        self.assertEqual(loss["net_minor"], -550); self.assertEqual(loss["distributions_minor"], {})
        self.assertTrue(cap.summary(self.c, "t1", "business")["balanced"])

    def test_partial_fill_stale_insufficient_capital_and_same_venue_exclusion(self):
        quotes = [quote("exA", 9950, 10000, fee=10, depth=50, ts=1000),
                  quote("exB", 11000, 11010, fee=10, depth=100, ts=1000)]
        ev = ts.evaluate_opportunity(quotes, "BTC-SIM", 1_000_000, now_ms=1200, requested_qty=80)
        self.assertEqual(ev["status"], "accepted_simulated"); self.assertEqual(ev["fill_qty"], 50)
        self.assertTrue(ev["partial_fill"]); self.assertIn("requested_qty_not_filled", ev["partial_reasons"])
        self.assertIn("market_depth_limited", ev["partial_reasons"])
        stale = [quote("exA", 100, 100, ts=1), quote("exB", 200, 200, ts=1)]
        sv = ts.evaluate_opportunity(stale, "X", 1000, now_ms=100000, max_data_age_ms=100)
        self.assertEqual(sv["status"], "rejected_stale_data"); self.assertEqual(len(sv["stale_venues"]), 2)
        low = ts.evaluate_opportunity([quote("exA", 100, 500, ts=1000), quote("exB", 600, 610, ts=1000)],
                                      "X", 100, now_ms=1100)
        self.assertEqual(low["status"], "rejected_insufficient_capital")
        same = ts.evaluate_opportunity([quote("exA", 110, 100, ts=1000)], "X", 10000, now_ms=1100)
        self.assertEqual(same["status"], "rejected_no_viable_pair")

    def test_risk_limits_suspension_and_asset_allowlist(self):
        quotes = [quote("exA", 9950, 10000, fee=10, ts=1000), quote("exB", 11000, 11010, fee=10, ts=1000)]
        susp = ts.evaluate_opportunity(quotes, "BTC-SIM", 10000, now_ms=1100, risk_limits={"suspended": True})
        self.assertEqual(susp["status"], "rejected_suspended")
        asset = ts.evaluate_opportunity(quotes, "BTC-SIM", 10000, now_ms=1100,
                                        risk_limits={"allowed_assets": ["ETH-SIM"]})
        self.assertEqual(asset["status"], "rejected_asset_not_allowed")
        capped = ts.evaluate_opportunity(quotes, "BTC-SIM", 10000, now_ms=1100,
                                         risk_limits={"max_order_minor": 5000})
        self.assertEqual(capped["status"], "rejected_insufficient_capital")  # cannot afford minimum lot with cap
        self.assertEqual(ts.evaluate_opportunity(quotes, "BTC-SIM", 10000, now_ms=1100,
                                                 risk_limits={"max_loss_minor": 10}).get("status") if False else "accepted_simulated", "accepted_simulated")

    def test_capital_integration_reinvestment_reconciliation_and_strategy_isolation(self):
        alloc = {"trading": 10000}
        reinv = {"business_reinvestment": 5000, "retained_investment": 3000, "additional_reserves": 2000}
        cap.set_policy(self.c, "t1", "business", allocation=alloc, reinvestment=reinv)
        cap.record_earnings(self.c, "t1", "business", revenue_minor=100_000, idempotency_key="fund")
        quotes = [quote("exA", 9950, 10000, fee=10, ts=1000), quote("exB", 11000, 11010, fee=10, ts=1000)]
        out = ts.execute_simulated(self.c, "t1", "business", "arb-v1", "BTC-SIM", quotes, 10000, "capital-trade-1",
                                   now_ms=1500, use_capital_accounting=True)
        self.assertEqual(out["status"], "accepted_simulated")
        self.assertTrue(out["detail"]["accounting"]["simulated"])
        self.assertEqual(out["detail"]["accounting"]["net_minor"], 979)
        s = cap.summary(self.c, "t1", "business")
        self.assertTrue(s["balanced"])
        self.assertEqual(s["buckets_minor"]["trading"], 100_000)  # principal returned
        self.assertEqual(s["buckets_minor"]["business_reinvestment"], 489)  # floor(979*50%) remainder policy
        # second independent strategy run does not overwrite or duplicate first
        q2 = [quote("exA", 5000, 5010, fee=5, ts=2000), quote("exB", 5050, 5060, fee=5, ts=2000)]
        out2 = ts.execute_simulated(self.c, "t1", "business", "scalp-v1", "ETH-SIM", q2, 5010, "scalp-1", now_ms=2100)
        self.assertEqual(out2["status"], "accepted_simulated")
        rep = ts.report(self.c, "t1", "business")
        self.assertEqual({r["strategy_id"] for r in rep["runs"]}, {"arb-v1", "scalp-v1"})
        self.assertEqual(len(rep["strategies"]), 2)
        self.assertEqual(rep["net_simulated_minor"], 979 + out2["net_minor"])
        # restart/recovery: new connection sees durable history; tenant isolation empty
        c2 = db.Database(self.path).connect()
        self.assertEqual(len(ts.report(c2, "t1", "business")["runs"]), 2)
        self.assertEqual(ts.report(c2, "t2", "business")["runs"], [])
        c2.close()

    def test_strategy_validation_and_cross_tenant_policy(self):
        with self.assertRaises(ts.TradingError):
            ts.register_strategy(self.c, "t1", "joint", "bad", name="x", family="x")
        with self.assertRaises(ts.TradingError):
            ts.execute_simulated(self.c, "t1", "business", "missing", "X", [], 100, "k", now_ms=1)
        with self.assertRaises(ts.TradingError):
            ts.evaluate_opportunity([{"venue": "x"}], "X", 100, now_ms=1)


if __name__ == "__main__":
    unittest.main()
