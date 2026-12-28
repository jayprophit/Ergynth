"""Stage 108/3rd cycle: deterministic simulated capital allocation and reinvestment."""
import os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import capital as cap, db


def policy_bps():
    return ({"business_expansion": 3500, "long_term_investment": 2000, "trading": 1000,
             "reserves": 1500, "research_development": 1000, "owner_distribution": 1000},
            {"business_reinvestment": 5000, "retained_investment": 3000, "additional_reserves": 2000})


class TestCapitalManagement(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "cap.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1'),('t2','T2')"); self.c.commit()
        a, r = policy_bps(); cap.set_policy(self.c, "t1", "business", allocation=a, reinvestment=r)

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def test_exact_illustrative_lifecycle_and_reports(self):
        e = cap.record_earnings(self.c, "t1", "business", revenue_minor=10_000_000,
                                expenses_minor=6_000_000, tax_minor=1_000_000,
                                protected_reserves_minor=1_000_000, idempotency_key="month-1")
        self.assertEqual(e["available_surplus_minor"], 2_000_000)
        self.assertEqual(e["allocations_minor"], {"business_expansion": 700_000, "long_term_investment": 400_000,
                                                  "owner_distribution": 200_000, "research_development": 200_000,
                                                  "reserves": 300_000, "trading": 200_000})
        self.assertEqual(e["allocated_total_minor"], 2_000_000)
        self.assertTrue(e["simulated"]); self.assertFalse(e["reinvestment"])
        t = cap.simulate_trade(self.c, "t1", "business", asset="SIM_EQUITY_ETF", principal_minor=200_000,
                               gross_gain_minor=20_000, fees_minor=2_000, idempotency_key="trade-1")
        self.assertEqual(t["net_minor"], 18_000)
        self.assertEqual(t["distributions_minor"], {"additional_reserves": 3_600, "business_reinvestment": 9_000,
                                                    "retained_investment": 5_400})
        self.assertEqual(t["principal_preserved_minor"], 200_000)
        self.assertFalse(t["loss_distributed"]); self.assertTrue(t["simulated"])
        s = cap.summary(self.c, "t1", "business")
        self.assertTrue(s["balanced"]); self.assertEqual(s["trial_balance_sum_minor"], 0)
        self.assertEqual(s["buckets_minor"]["trading"], 200_000)  # principal preserved
        self.assertEqual(s["buckets_minor"]["business_expansion"], 700_000)
        self.assertEqual(s["buckets_minor"]["business_reinvestment"], 9_000)
        self.assertEqual(s["buckets_minor"]["retained_investment"], 5_400)
        self.assertEqual(s["buckets_minor"]["additional_reserves"], 3_600)
        self.assertEqual(s["profit_and_loss"]["net_income_minor"], 2_018_000)
        self.assertEqual(s["balance_sheet"]["assets_minor"], 4_018_000)
        self.assertEqual(s["balance_sheet"]["liabilities_minor"], 2_000_000)
        # duplicate event is idempotent and does not double count
        dup = cap.record_earnings(self.c, "t1", "business", revenue_minor=10_000_000,
                                  expenses_minor=6_000_000, tax_minor=1_000_000,
                                  protected_reserves_minor=1_000_000, idempotency_key="month-1")
        self.assertEqual(dup["allocations_minor"], e["allocations_minor"])
        tdup = cap.simulate_trade(self.c, "t1", "business", asset="SIM_EQUITY_ETF", principal_minor=200_000,
                                  gross_gain_minor=20_000, fees_minor=2_000, idempotency_key="trade-1")
        self.assertTrue(tdup["duplicate"])
        self.assertEqual(cap.summary(self.c, "t1", "business")["buckets_minor"]["trading"], 200_000)

    def test_loss_zero_gain_and_insufficient_capital(self):
        cap.record_earnings(self.c, "t1", "business", revenue_minor=10_000_000,
                            expenses_minor=6_000_000, tax_minor=1_000_000,
                            protected_reserves_minor=1_000_000, idempotency_key="m1")
        loss = cap.simulate_trade(self.c, "t1", "business", asset="SIM_RISK", principal_minor=200_000,
                                  gross_gain_minor=-5_000, fees_minor=1_000, idempotency_key="loss-1")
        self.assertEqual(loss["net_minor"], -6_000); self.assertEqual(loss["distributions_minor"], {})
        self.assertFalse(loss["loss_distributed"])
        zero = cap.simulate_trade(self.c, "t1", "business", asset="SIM_FLAT", principal_minor=50_000,
                                  gross_gain_minor=500, fees_minor=500, idempotency_key="flat-1")
        self.assertEqual(zero["net_minor"], 0); self.assertEqual(zero["distributions_minor"], {})
        with self.assertRaises(cap.CapitalError):
            cap.simulate_trade(self.c, "t1", "business", asset="SIM_BIG", principal_minor=500_000,
                               gross_gain_minor=0, fees_minor=0, idempotency_key="too-big")
        with self.assertRaises(cap.CapitalError):
            cap.record_earnings(self.c, "t1", "business", revenue_minor=100, expenses_minor=200,
                                idempotency_key="insufficient")
        with self.assertRaises(cap.CapitalError):  # losses cannot be distributed as profit
            cap.simulate_trade(self.c, "t1", "business", asset="SIM_X", principal_minor=100,
                               gross_gain_minor=-200, fees_minor=0, idempotency_key="bad-loss")
        s = cap.summary(self.c, "t1", "business")
        self.assertTrue(s["balanced"])
        self.assertEqual(s["buckets_minor"].get("business_reinvestment", 0), 0)

    def test_tenant_isolation_scope_and_policy_validation(self):
        with self.assertRaises(cap.CapitalError):
            cap.record_earnings(self.c, "t2", "business", revenue_minor=1000, idempotency_key="x")
        self.assertEqual(cap.summary(self.c, "t2", "business")["buckets_minor"], {})
        with self.assertRaises(cap.CapitalError):
            cap.set_policy(self.c, "t2", "business", allocation={"bogus_bucket": 10000},
                           reinvestment={"business_reinvestment": 10000})
        with self.assertRaises(cap.CapitalError):
            cap.set_policy(self.c, "t2", "business", allocation={"trading": 6000, "reserves": 5000},
                           reinvestment={"business_reinvestment": 10000})
        with self.assertRaises(cap.CapitalError):
            cap.set_policy(self.c, "t2", "joint", allocation={"trading": 10000},
                           reinvestment={"business_reinvestment": 10000})
        # individual scope independent accounting
        cap.set_policy(self.c, "t2", "individual", allocation={"trading": 10000},
                       reinvestment={"retained_investment": 10000})
        e = cap.record_earnings(self.c, "t2", "individual", revenue_minor=1000, idempotency_key="p1")
        self.assertEqual(e["allocations_minor"], {"trading": 1000})
        self.assertEqual(cap.summary(self.c, "t1", "business")["buckets_minor"].get("trading", 0), 0)

    def test_concurrent_transactions_and_atomicity(self):
        errors = []
        def worker(i):
            try:
                conn = db.Database(self.path).connect()
                cap.record_earnings(conn, "t1", "business", revenue_minor=1_000_000,
                                    expenses_minor=900_000, idempotency_key="conc-%d" % i)
                conn.close()
            except Exception as exc:
                errors.append(type(exc).__name__ + ": " + str(exc)[:120])
        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(errors, [])
        s = cap.summary(self.c, "t1", "business")
        # each 100_000 surplus allocated 10% trading = 10_000 * 4 = 40_000
        self.assertEqual(s["buckets_minor"]["trading"], 40_000)
        self.assertEqual(s["buckets_minor"]["business_expansion"], 140_000)
        self.assertTrue(s["balanced"])

    def test_rounding_conserves_exact_minor_units(self):
        alloc = cap.distribute_minor(100, {"trading": 3333, "reserves": 3333, "business_expansion": 3334})
        self.assertEqual(sum(alloc.values()), 100)
        self.assertEqual(sorted(alloc.values()), [33, 33, 34])
        alloc2 = cap.distribute_minor(101, {"trading": 5000, "reserves": 5000})
        self.assertEqual(sum(alloc2.values()), 101)


class TestOwnerExpansionInventory(unittest.TestCase):
    def test_expansion_inventory_separate_and_complete_fields(self):
        import json
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                            "requirements", "expansions", "owner-capabilities-v1.json")
        inv = json.load(open(path))
        self.assertEqual(inv["schema"], "ergynth.owner-capability-expansion/v1")
        ids = [c["id"] for c in inv["capabilities"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(inv["families"]), 12)
        families = {f["id"] for f in inv["families"]}
        for c in inv["capabilities"]:
            for field in ("id", "parent", "source_reference", "owner_requirement", "canonical_project",
                          "consuming_projects", "existing_requirement_refs", "existing_implementation",
                          "missing_functionality", "dependencies", "decision", "third_party_licence",
                          "acceptance_criteria", "tests", "evidence", "status", "security_classification",
                          "financial_execution_permission", "deployment_requirements"):
                self.assertIn(field, c)
            if c["parent"] is not None: self.assertIn(c["parent"], families)
            self.assertNotIn(c["status"], ("COMPLETE", "LIVE_VERIFIED", "INDEPENDENTLY_VERIFIED"))
        self.assertIn("EXP-CAPITAL", families)
        self.assertIn("EXP-CLOUD", families); self.assertIn("EXP-WEBOS", families)
        # locked registry remains 630
        reg = json.load(open(os.path.join(os.path.dirname(path), "..", "registry.json")))
        total = sum(len(wp["requirements"]) for wp in reg["work_packages"])
        self.assertEqual(total, 630)
        self.assertIn("separate locked 630", inv["relationship_to_locked_registries"]["ergynth_registry"])


if __name__ == "__main__":
    unittest.main()
