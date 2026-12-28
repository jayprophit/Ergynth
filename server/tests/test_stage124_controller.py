import json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_hardening as h, collaboration_controller as ctrl, db


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "ctrl.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Controller qualification", reviewer_id="rev", executor_id="exec",
                                   budget_minor=20, idempotency_key="cyc1")
        self.worker = h.register_worker(self.c, "t1", "worker-1", ["engineering"])

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def seed_work(self):
        return ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering",
            "instruction": "Implement bounded controller test", "requirement_ids": ["R-1"]})

    def test_start_checkpoint_transitions_and_outbox_idempotency(self):
        out = ctrl.start(self.c, "t1", self.cyc["id"])
        self.assertEqual(out["cycle"]["status"], "running")
        self.assertTrue(out["checkpoint"]["authenticated"])
        self.assertTrue(ctrl.enqueue_outbox(self.c, "t1", self.cyc["id"], "cycle_started", {"x": 1}, "cycle_started:" + self.cyc["id"])["duplicate"])
        with self.assertRaises(ctrl.ControllerError):
            ctrl.transition(self.c, "t1", self.cyc["id"], "completed")
        with self.assertRaises(ctrl.ControllerError):
            ctrl.transition(self.c, "t1", self.cyc["id"], "planned")
        pending = ctrl.pending_outbox(self.c, "t1", self.cyc["id"])
        self.assertEqual(len(pending), 1)
        dispatched = ctrl.dispatch_outbox(self.c, "t1", self.cyc["id"])
        self.assertEqual(len(dispatched), 1)
        ack = ctrl.acknowledge_outbox(self.c, "t1", dispatched[0]["id"])
        self.assertTrue(ack["changed"]); self.assertFalse(ctrl.acknowledge_outbox(self.c, "t1", dispatched[0]["id"])["changed"])
        self.assertEqual(ctrl.pending_outbox(self.c, "t1", self.cyc["id"]), [])

    def test_dispatch_reserve_budget_acquire_lease_and_complete_with_fencing(self):
        ctrl.start(self.c, "t1", self.cyc["id"]); wi = self.seed_work()
        out = ctrl.dispatch_work(self.c, "t1", self.cyc["id"], "worker-1", lease_seconds=30, budget_amount=5)
        self.assertTrue(out["dispatched"])
        self.assertEqual(out["budget_reservation"]["amount_minor"], 5)
        self.assertEqual(out["lease"]["fencing_token"], 1)
        self.assertEqual(ac.get_cycle(self.c, "t1", self.cyc["id"])["spent_minor"], 5)
        self.assertFalse(ctrl.dispatch_work(self.c, "t1", self.cyc["id"], "worker-1")["dispatched"])
        with self.assertRaises(h.HardeningError):
            ctrl.record_worker_completion(self.c, "t1", out["lease"]["lease_id"], out["lease"]["lease_token"], 99, "worker-1", "sha256:x", "docs/evidence/x.json")
        done = ctrl.record_worker_completion(self.c, "t1", out["lease"]["lease_id"], out["lease"]["lease_token"], 1, "worker-1", "sha256:x", "docs/evidence/x.json")
        self.assertEqual(done["completion"]["status"], "completed")
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_work_items WHERE id=?", (wi,)).fetchone()[0], "completed")
        events = ctrl.pending_outbox(self.c, "t1", self.cyc["id"])
        self.assertTrue(any(e["event_type"] == "review_requested" for e in events))

    def test_review_outcomes_structured_changes_blocked_and_acceptance(self):
        ctrl.start(self.c, "t1", self.cyc["id"])
        changes = json.dumps({"decision": "revise", "instructions": [], "findings": ["needs tests"], "evidence_checked": True,
            "summary": "changes", "next_tasks": [{"capability": "engineering", "instruction": "Add tests", "requirement_ids": ["R-2"]}]})
        out = ctrl.record_review_outcome(self.c, "t1", self.cyc["id"], outcome="CHANGES_REQUIRED",
            payload={"content": changes}, provider_id="p", model_id="m", reviewer_id="rev")
        self.assertEqual(out["outcome"], "CHANGES_REQUIRED")
        self.assertEqual(len(out["response"]["work_items"]), 1)
        with self.assertRaises(ctrl.ControllerError):
            ctrl.record_review_outcome(self.c, "t1", self.cyc["id"], outcome="BOGUS", payload={})
        blocked = ctrl.record_review_outcome(self.c, "t1", self.cyc["id"], outcome="RATE_LIMITED", payload={"retry_after": 60})
        self.assertTrue(blocked["paused"])
        self.assertEqual(ac.get_cycle(self.c, "t1", self.cyc["id"])["status"], "paused")
        # new cycle for accept path
        c2 = ac.create_cycle(self.c, "t1", "Accept path", reviewer_id="rev", executor_id="exec", idempotency_key="cyc2")
        ctrl.start(self.c, "t1", c2["id"])
        accepted = json.dumps({"decision": "approve", "instructions": ["Ship verified change"], "findings": ["ok"], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        res = ctrl.record_review_outcome(self.c, "t1", c2["id"], outcome="ACCEPTED", payload={"content": accepted}, provider_id="p2", model_id="m2", reviewer_id="rev")
        self.assertEqual(res["response"]["cycle_status"], "completed")
        self.assertEqual(ac.get_cycle(self.c, "t1", c2["id"])["acceptance_status"], "unverified")

    def test_recovery_expires_stale_lease_and_preserves_state(self):
        ctrl.start(self.c, "t1", self.cyc["id"]); wi = self.seed_work()
        lease = ctrl.dispatch_work(self.c, "t1", self.cyc["id"], "worker-1", lease_seconds=30)["lease"]
        self.c.execute("UPDATE collaboration_leases SET expires_at='2000-01-01T00:00:00Z' WHERE id=?", (lease["lease_id"],)); self.c.commit()
        rec = ctrl.recover(self.c, "t1", self.cyc["id"])
        self.assertEqual(rec["expired_leases"]["expired"], 1)
        self.assertTrue(rec["recovery"]["authenticated"])
        with self.assertRaises(h.HardeningError):
            ctrl.record_worker_completion(self.c, "t1", lease["lease_id"], lease["lease_token"], 1, "worker-1", "sha256:x", "docs/x")
        w2 = h.register_worker(self.c, "t1", "worker-2", ["engineering"])
        nxt = ctrl.dispatch_work(self.c, "t1", self.cyc["id"], "worker-2", lease_seconds=30)
        self.assertEqual(nxt["lease"]["fencing_token"], 2)
        self.assertEqual(ac.get_cycle(self.c, "t1", self.cyc["id"])["status"], "running")


if __name__ == "__main__": unittest.main()
