"""F087/F115 regression tests: reservation ownership/expiry, atomic creation,
single-use settlement, concurrent spending, streaming usage, provider
reconciliation, cancellation/refunds, duplicate-charge prevention, zero and
system-wide budgets and durable audit evidence."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import budgets, db, jobs, providers


def _setup():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "b.db"))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')")
    c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES ('tn_a', 100000, 100), ('tn_b', 100000, 100)")
    c.commit()
    return td, d, c


class TestBudgetReservations(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _row(self, rid):
        return self.c.execute("SELECT * FROM budget_reservations WHERE id = ?", (rid,)).fetchone()

    def test_ownership_expiry_and_audit_events(self):
        rid = budgets.reserve(self.c, "tn_a", 1000, 0.5, owner="agent-1", task_id="task-9",
                              worker_id="w-1", ttl_seconds=30, provider="mock")
        r = self._row(rid)
        self.assertEqual((r["owner"], r["task_id"], r["worker_id"], r["status"], r["provider"]),
                         ("agent-1", "task-9", "w-1", "open", "mock"))
        ev = [e["event"] for e in budgets.events(self.c, rid)]
        self.assertEqual(ev, ["reserved"])
        # expire the hold and verify the tenant balance is released
        self.c.execute("UPDATE budget_reservations SET expires_at = '2000-01-01T00:00:00.000000Z' WHERE id = ?", (rid,))
        self.c.commit()
        self.assertFalse(providers._reservation_active(self.c, rid))
        # another reserve triggers expiry cleanup; full hold becomes available again
        rid2 = budgets.reserve(self.c, "tn_a", 100000, 0.0)
        self.assertIsNotNone(rid2)
        row = self.c.execute("SELECT tokens_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 100000)
        self.assertEqual(self._row(rid)["status"], "expired")
        self.assertIn("expired", [e["event"] for e in budgets.events(self.c, rid)])

    def test_single_use_settlement_and_refund_of_unused_hold(self):
        rid = jobs.budget_reserve(self.c, "tn_a", 1000, 0.1)
        self.assertTrue(jobs.budget_settle(self.c, rid, 400, 0.04))
        self.assertFalse(jobs.budget_settle(self.c, rid, 900, 0.09))
        row = self.c.execute("SELECT tokens_reserved, tokens_used, usd_reserved, usd_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (0, 400))
        self.assertAlmostEqual(row["usd_used"], 0.04)
        self.assertAlmostEqual(row["usd_reserved"], 0.0)
        r = self._row(rid)
        self.assertEqual(r["status"], "settled")
        self.assertEqual(r["refunded_tokens"], 600)

    def test_streaming_usage_and_overrun_and_idempotent_events(self):
        rid = budgets.reserve(self.c, "tn_a", 1000, 0.1)
        u1 = budgets.usage(self.c, rid, 300, 0.03, event_key="chunk-1")
        self.assertFalse(u1["duplicate"])
        dup = budgets.usage(self.c, rid, 300, 0.03, event_key="chunk-1")
        self.assertTrue(dup["duplicate"])
        row = self.c.execute("SELECT tokens_reserved, tokens_used, usd_reserved, usd_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (700, 300))   # event not double-charged
        budgets.usage(self.c, rid, 700, 0.07, event_key="chunk-2")
        with self.assertRaises(budgets.BudgetError):
            budgets.usage(self.c, rid, 1, 0.0, event_key="chunk-3")   # budget exhausted
        # settling with the cumulative total does not charge the partial usage twice
        self.assertTrue(budgets.settle(self.c, rid, 900, 0.09))
        row = self.c.execute("SELECT tokens_reserved, tokens_used, usd_reserved, usd_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (0, 900))
        self.assertAlmostEqual(row["usd_used"], 0.09)

    def test_cancel_and_refund(self):
        rid = budgets.reserve(self.c, "tn_a", 1000, 0.2)
        budgets.usage(self.c, rid, 100, 0.01)
        ref = budgets.refund(self.c, rid, 200, 0.04)
        self.assertTrue(ref["refunded"])
        out = budgets.cancel(self.c, rid, "provider unavailable")
        self.assertTrue(out["cancelled"])
        self.assertEqual(out["refunded_tokens"], 700)
        self.assertFalse(budgets.cancel(self.c, rid)["cancelled"])   # single-use terminal
        row = self.c.execute("SELECT tokens_reserved, tokens_used, usd_reserved, usd_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (0, 100))
        self.assertAlmostEqual(row["usd_reserved"], 0.0)
        self.assertAlmostEqual(row["usd_used"], 0.01)

    def test_provider_usage_reconciliation_and_duplicate_charge_prevention(self):
        rid = budgets.reserve(self.c, "tn_a", 1000, 0.10)
        budgets.usage(self.c, rid, 200, 0.02, event_key="p1")
        first = budgets.reconcile_provider_usage(self.c, "openai", "req-1", 450, 0.05, reservation_id=rid)
        self.assertFalse(first["duplicate"])
        self.assertTrue(first["reconciled"])
        # duplicate provider report is ignored (never double-charged)
        dup = budgets.reconcile_provider_usage(self.c, "openai", "req-1", 450, 0.05, reservation_id=rid)
        self.assertTrue(dup["duplicate"])
        row = self.c.execute("SELECT tokens_reserved, tokens_used, usd_reserved, usd_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (0, 450))
        self.assertAlmostEqual(row["usd_used"], 0.05)
        r = self._row(rid)
        self.assertEqual(r["status"], "reconciled")
        self.assertEqual(r["provider_request_id"], None)  # provider_usage table holds the id
        # a provider report above the hold is capped and audited
        rid2 = budgets.reserve(self.c, "tn_a", 100, 0.0)
        capped = budgets.reconcile_provider_usage(self.c, "openai", "req-2", 999, 0.0, reservation_id=rid2)
        self.assertTrue(capped["capped"])
        self.assertEqual(self._row(rid2)["tokens_used"], 100)
        self.assertIn("provider_usage_capped", [e["event"] for e in budgets.events(self.c, rid2)])

    def test_zero_budget_and_system_wide_limits(self):
        self.c.execute("UPDATE tenant_budgets SET token_limit = 0 WHERE tenant_id = 'tn_a'")
        self.c.commit()
        self.assertIsNone(budgets.reserve(self.c, "tn_a", 1))
        rejected = self.c.execute("SELECT detail FROM budget_events WHERE tenant_id='tn_a' AND event='rejected'").fetchall()
        self.assertEqual(len(rejected), 1)
        self.assertIn("zero_budget", rejected[0]["detail"])
        self.c.execute("UPDATE tenant_budgets SET token_limit = 100000 WHERE tenant_id = 'tn_a'")
        self.c.commit()
        with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "1.0"}):
            a = budgets.reserve(self.c, "tn_a", 10, 0.6)
            self.assertIsNotNone(a)
            self.assertIsNone(budgets.reserve(self.c, "tn_b", 10, 0.6))     # system-wide cap
            self.assertIsNotNone(budgets.reserve(self.c, "tn_b", 10, 0.3))
        # explicit global limit table is also enforced
        budgets.set_system_limit(self.c, 0.25)
        with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "100"}), \
             mock.patch.object(budgets, "_system_limit", return_value=0.25):
            self.assertIsNone(budgets.reserve(self.c, "tn_b", 10, 0.2))     # 0.9 used+reserved already > 0.25

    def test_concurrent_spending_never_exceeds_limit(self):
        barrier = threading.Barrier(4)
        results = []
        lock = threading.Lock()

        def worker(i):
            conn = self.d.connect()
            try:
                barrier.wait(timeout=10)
                rid = budgets.reserve(conn, "tn_a", 40000, 0.0)     # limit 100000 -> max 2 succeed
                with lock:
                    results.append(rid)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=30)
        succeeded = [r for r in results if r]
        self.assertEqual(len(succeeded), 2, results)
        row = self.c.execute("SELECT tokens_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 80000)

    def test_concurrent_settlement_exactly_one_wins(self):
        rid = budgets.reserve(self.c, "tn_a", 1000, 0.0)
        barrier = threading.Barrier(4)
        results, lock = [], threading.Lock()

        def worker(i):
            conn = self.d.connect()
            try:
                barrier.wait(timeout=10)
                ok = budgets.settle(conn, rid, 100 + i, 0.0)
                with lock:
                    results.append(ok)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=30)
        self.assertEqual(results.count(True), 1, results)
        row = self.c.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 0)
        self.assertIn(row["tokens_used"], (100, 101, 102, 103))

    def test_audit_events_are_durable_and_invalid_usd_rejected(self):
        for bad in (float("nan"), float("inf"), -1, 1e12, True):
            self.assertIsNone(jobs.budget_reserve(self.c, "tn_a", 10, bad))
        rid = budgets.reserve(self.c, "tn_a", 10, 0.0, owner="o")
        budgets.settle(self.c, rid, 5, 0.0)
        events = [e["event"] for e in budgets.events(self.c, rid)]
        self.assertEqual(events, ["reserved", "settled"])


if __name__ == "__main__":
    unittest.main()
