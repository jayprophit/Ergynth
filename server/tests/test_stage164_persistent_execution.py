import os, tempfile, unittest
from server import persistent_execution as pe

REQS = ["app", "backend", "bridge"]


class PersistentExecutionTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "exec.db")
        self.store = pe.PersistentExecutionStore(self.path)

    def tearDown(self):
        self.store.close(); self.td.cleanup()

    def register(self):
        return self.store.register("t1", "task-1", "jayprophit/Ergynth", "a" * 64, "b" * 64, "ci.yml", REQS)

    def advance_to_waiting(self):
        row = self.register()
        eid = row["id"]
        self.store.transition(eid, "t1", "AUTHORIZED")
        self.store.transition(eid, "t1", "DISPATCHED")
        return self.store.record_dispatch(eid, "t1", "run-1", "a" * 64, REQS)

    def test_register_and_duplicate_prevention(self):
        a = self.register(); b = self.register()
        self.assertFalse(a["duplicate"]); self.assertTrue(b["duplicate"])
        self.assertEqual(a["id"], b["id"]); self.assertEqual(a["state"], "REGISTERED")

    def test_invalid_transition_rejected(self):
        row = self.register()
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.transition(row["id"], "t1", "COMPLETED")

    def test_record_dispatch_binds_commit_and_required_jobs(self):
        row = self.advance_to_waiting()
        self.assertEqual(row["state"], "WAITING_EXTERNAL")
        self.assertEqual(row["external_run_id"], "run-1")
        self.assertEqual(row["checkpoint"]["required_jobs"], REQS)
        self.assertTrue(row["checkpoint"]["dispatched"])

    def test_wrong_commit_dispatch_rejected(self):
        row = self.register(); eid = row["id"]
        self.store.transition(eid, "t1", "AUTHORIZED"); self.store.transition(eid, "t1", "DISPATCHED")
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.record_dispatch(eid, "t1", "run-1", "c" * 64, REQS)

    def test_worker_released_while_waiting_external(self):
        row = self.advance_to_waiting()
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.acquire_lease(row["id"], "t1", "worker-1")
        self.assertIsNone(row["lease_owner"])

    def test_in_progress_external_is_not_failure(self):
        row = self.advance_to_waiting()
        out = self.store.reconcile_external(row["id"], "t1", status="in_progress", jobs=[])
        self.assertEqual(out["state"], "WAITING_EXTERNAL")
        self.assertTrue(out["checkpoint"]["external_pending"])
        self.assertEqual(len(self.store.pending_reconciliation("t1")), 1)

    def test_delayed_external_success_advances_idempotently(self):
        row = self.advance_to_waiting()
        jobs = [{"name": n, "conclusion": "success"} for n in REQS]
        out = self.store.reconcile_external(row["id"], "t1", status="success", jobs=jobs, observed_commit="a" * 64)
        self.assertEqual(out["state"], "AWAITING_ACCEPTANCE")
        self.assertTrue(out["checkpoint"]["verified_required_jobs"])

    def test_missing_required_job_marks_failed(self):
        row = self.advance_to_waiting()
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.reconcile_external(row["id"], "t1", status="success", jobs=[{"name": "app", "conclusion": "success"}])
        out = self.store._row(row["id"], "t1")
        self.assertEqual(out["state"], "FAILED")
        self.assertIn("required CI jobs", out["last_error"])

    def test_observed_commit_mismatch_marks_failed(self):
        row = self.advance_to_waiting()
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.reconcile_external(row["id"], "t1", status="success", jobs=[], observed_commit="d" * 64)
        self.assertEqual(self.store._row(row["id"], "t1")["state"], "FAILED")

    def test_external_timeout_records_structured_failure(self):
        row = self.advance_to_waiting()
        out = self.store.reconcile_external(row["id"], "t1", status="timed_out", jobs=[])
        self.assertEqual(out["state"], "FAILED")
        self.assertEqual(out["checkpoint"]["failure_reason"], "external CI timed_out")
        self.assertEqual(out["last_error"], "external CI timed_out")

    def test_checkpoint_persists_across_restart_reopen(self):
        row = self.advance_to_waiting()
        self.store.checkpoint(row["id"], "t1", {"custom": "state"})
        self.store.close()
        reopened = pe.PersistentExecutionStore(self.path)
        try:
            got = reopened._row(row["id"], "t1")
            self.assertEqual(got["checkpoint"]["custom"], "state")
            self.assertEqual(len(reopened.pending_reconciliation("t1")), 1)
        finally:
            reopened.close(); self.store = pe.PersistentExecutionStore(self.path)

    def test_expired_lease_recovered_for_safe_retry(self):
        row = self.register(); self.store.transition(row["id"], "t1", "AUTHORIZED")
        self.store.acquire_lease(row["id"], "t1", "worker-1", ttl_seconds=1)
        released = self.store.recover_expired_leases("t1", now="2999-01-01T00:00:00Z")
        self.assertEqual(released, [row["id"]])
        got = self.store._row(row["id"], "t1")
        self.assertIsNone(got["lease_owner"])
        self.assertIn("lease expired", got["last_error"])


class PersistentExecutionExtendedTests(PersistentExecutionTests):
    def test_same_identity_different_spec_rejected(self):
        self.register()
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.register("t1", "task-1", "jayprophit/Ergynth", "a" * 64, "c" * 64, "ci.yml", REQS)
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.register("t1", "task-1", "jayprophit/Ergynth", "a" * 64, "b" * 64, "ci.yml", ["app"])

    def test_fenced_transition_rejects_stale_released_token(self):
        row = self.register(); eid = row["id"]
        self.store.transition(eid, "t1", "AUTHORIZED")
        leased = self.store.acquire_lease(eid, "t1", "worker-1", ttl_seconds=60)
        self.assertTrue(leased["lease_token"])
        out = self.store.fenced_transition(eid, "t1", "DISPATCHED", lease_owner="worker-1", lease_token=leased["lease_token"])
        self.assertEqual(out["state"], "DISPATCHED")
        self.store.release_lease(eid, "t1")
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.fenced_transition(eid, "t1", "WAITING_EXTERNAL", lease_owner="worker-1", lease_token=leased["lease_token"])

    def test_cancelled_task_cannot_complete(self):
        row = self.advance_to_waiting()
        cancelled = self.store.cancel(row["id"], "t1", reason="owner cancelled")
        self.assertEqual(cancelled["state"], "CANCELLED")
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.reconcile_external(row["id"], "t1", status="success", jobs=[{"name": n, "conclusion": "success"} for n in REQS])

    def test_ambiguous_dispatch_recovery_reuses_external_run_without_redispatch(self):
        row = self.register(); eid = row["id"]
        self.store.transition(eid, "t1", "AUTHORIZED"); self.store.transition(eid, "t1", "DISPATCHED")
        amb = self.store.record_ambiguous_dispatch(eid, "t1")
        self.assertTrue(amb["checkpoint"]["dispatch_ambiguous"])
        with self.assertRaises(pe.PersistentExecutionError):
            self.store.recover_ambiguous_dispatch(eid, "t1", external_run_id="run-9", observed_commit="d" * 64)
        recovered = self.store.recover_ambiguous_dispatch(eid, "t1", external_run_id="run-9", observed_commit="a" * 64)
        self.assertEqual(recovered["state"], "WAITING_EXTERNAL")
        self.assertEqual(recovered["external_run_id"], "run-9")
        self.assertFalse(recovered["checkpoint"]["dispatch_ambiguous"])

    def test_events_record_state_lineage(self):
        row = self.advance_to_waiting()
        events = self.store.events(row["id"], "t1")
        transitions = [e["detail"]["to"] for e in events if e["event_type"] == "state_transition"]
        self.assertEqual(transitions, ["AUTHORIZED", "DISPATCHED", "WAITING_EXTERNAL"])

    def test_cross_tenant_access_rejected(self):
        row = self.register()
        with self.assertRaises(LookupError):
            self.store._row(row["id"], "t2")
        with self.assertRaises(LookupError):
            self.store.transition(row["id"], "t2", "AUTHORIZED")


if __name__ == "__main__":
    unittest.main()
