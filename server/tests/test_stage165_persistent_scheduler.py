import os, tempfile, unittest
from server import persistent_execution as pe, persistent_scheduler as ps

REQS = ["app", "backend", "bridge"]
JOBS_OK = [{"name": n, "conclusion": "success"} for n in REQS]


class PersistentSchedulerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "exec.db")
        self.store = pe.PersistentExecutionStore(self.path)
        self.sched = ps.PersistentReconciliationScheduler(self.store, max_failures=3)

    def tearDown(self):
        self.store.close(); self.td.cleanup()

    def waiting(self, task_id="task-1", tenant="t1", commit="a" * 64):
        row = self.store.register(tenant, task_id, "jayprophit/Ergynth", commit, "b" * 64, "ci.yml", REQS)
        self.store.transition(row["id"], tenant, "AUTHORIZED")
        self.store.transition(row["id"], tenant, "DISPATCHED")
        return self.store.record_dispatch(row["id"], tenant, "run-" + task_id, commit, REQS)

    def test_tick_reconciles_delayed_success_and_advances(self):
        task = self.waiting()
        result = self.sched.tick("t1", lambda t: {"status": "success", "jobs": JOBS_OK, "observed_commit": "a" * 64})
        self.assertEqual(len(result["outcomes"]), 1)
        self.assertEqual(result["outcomes"][0]["outcome"], "reconciled")
        self.assertEqual(self.store._row(task["id"], "t1")["state"], "AWAITING_ACCEPTANCE")
        second = self.sched.tick("t1", lambda t: {"status": "success", "jobs": JOBS_OK})
        self.assertEqual(second["examined"], 0)

    def test_tick_waits_when_resolver_returns_none(self):
        task = self.waiting()
        result = self.sched.tick("t1", lambda t: None)
        self.assertEqual(result["outcomes"][0]["outcome"], "waiting_external")
        row = self.store._row(task["id"], "t1")
        self.assertEqual(row["state"], "WAITING_EXTERNAL")
        self.assertTrue(row["checkpoint"]["reconciliation_waiting"])
        self.assertEqual(row["checkpoint"]["reconciliation_polls"], 1)

    def test_tick_retries_transient_errors_then_fails_bounded(self):
        task = self.waiting()
        def broken(_):
            raise RuntimeError("CI provider unavailable")
        for i in range(2):
            result = self.sched.tick("t1", broken)
            self.assertEqual(result["outcomes"][0]["outcome"], "retry_scheduled")
            self.assertEqual(self.store._row(task["id"], "t1")["checkpoint"]["reconcile_failures"], i + 1)
        result = self.sched.tick("t1", broken)
        self.assertEqual(result["outcomes"][0]["outcome"], "failed_after_max_failures")
        row = self.store._row(task["id"], "t1")
        self.assertEqual(row["state"], "FAILED")
        self.assertIn("reconciliation failure limit", row["last_error"])

    def test_invalid_resolver_observation_is_bounded_error(self):
        task = self.waiting()
        result = self.sched.tick("t1", lambda t: {"status": "success"})
        self.assertEqual(result["outcomes"][0]["outcome"], "retry_scheduled")
        self.assertIn("missing status or jobs", self.store._row(task["id"], "t1")["checkpoint"]["last_reconcile_error"])

    def test_tick_reclaims_expired_lease(self):
        row = self.store.register("t1", "lease-task", "jayprophit/Ergynth", "c" * 64, "d" * 64, "ci.yml", REQS)
        self.store.transition(row["id"], "t1", "AUTHORIZED")
        self.store.acquire_lease(row["id"], "t1", "worker-dead", ttl_seconds=1)
        # Force expiry into the past deterministically.
        self.store.conn.execute("UPDATE persistent_executions SET lease_expires_at='2000-01-01T00:00:00Z' WHERE id=?", (row["id"],))
        self.store.conn.commit()
        result = self.sched.tick("t1", lambda t: None)
        self.assertEqual(result["reclaimed_leases"], [row["id"]])
        self.assertIsNone(self.store._row(row["id"], "t1")["lease_owner"])

    def test_tick_tenant_isolation(self):
        t1 = self.waiting("task-t1", "t1")
        t2 = self.waiting("task-t2", "t2", "e" * 64)
        result = self.sched.tick("t1", lambda t: {"status": "success", "jobs": JOBS_OK, "observed_commit": "a" * 64})
        self.assertEqual(result["examined"], 1)
        self.assertEqual(self.store._row(t2["id"], "t2")["state"], "WAITING_EXTERNAL")

    def test_max_tasks_bound(self):
        for i in range(4):
            self.waiting("task-%d" % i, "t1", str(i) * 64)
        result = self.sched.tick("t1", lambda t: None, max_tasks=2)
        self.assertEqual(result["examined"], 2)
        self.assertEqual(len(self.store.pending_reconciliation("t1")), 4)

    def test_run_until_idle_auto_advances_eligible_work(self):
        self.waiting()
        out = self.sched.run("t1", lambda t: {"status": "success", "jobs": JOBS_OK, "observed_commit": "a" * 64}, max_ticks=5)
        self.assertEqual(out["remaining_pending"], 0)
        self.assertTrue(any(o["outcome"] == "reconciled" for t in out["results"] for o in t["outcomes"]))

    def test_missing_required_job_marks_task_failed_and_skips_later(self):
        task = self.waiting()
        result = self.sched.tick("t1", lambda t: {"status": "success", "jobs": [{"name": "app", "conclusion": "success"}], "observed_commit": "a" * 64})
        self.assertEqual(result["outcomes"][0]["outcome"], "terminal_error")
        self.assertEqual(self.store._row(task["id"], "t1")["state"], "FAILED")
        self.assertEqual(self.sched.tick("t1", lambda t: None)["examined"], 0)


    def test_active_reconciliation_claim_excludes_other_scheduler(self):
        task = self.waiting()
        token = self.store.claim_reconciliation(task["id"], "t1", "scheduler-a", ttl_seconds=60)
        result = self.sched.tick("t1", lambda t: {"status": "success", "jobs": JOBS_OK, "observed_commit": "a" * 64})
        self.assertEqual(result["outcomes"][0]["outcome"], "skipped_claim")
        self.assertEqual(self.store._row(task["id"], "t1")["state"], "WAITING_EXTERNAL")
        self.store.release_reconciliation(task["id"], "t1", "scheduler-a", token)

    def test_stale_reconciliation_claim_released_and_reclaimed(self):
        task = self.waiting()
        token = self.store.claim_reconciliation(task["id"], "t1", "scheduler-dead", ttl_seconds=1)
        row = self.store._row(task["id"], "t1")
        cp = dict(row["checkpoint"]); cp["reconcile_lease_expires"] = "2000-01-01T00:00:00Z"
        self.store.checkpoint(task["id"], "t1", cp)
        result = self.sched.tick("t1", lambda t: {"status": "success", "jobs": JOBS_OK, "observed_commit": "a" * 64})
        self.assertEqual(result["outcomes"][0]["outcome"], "reconciled")
        self.assertEqual(self.store._row(task["id"], "t1")["state"], "AWAITING_ACCEPTANCE")


if __name__ == "__main__":
    unittest.main()
