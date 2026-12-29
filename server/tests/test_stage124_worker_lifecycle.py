import json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_hardening as h, db


class WorkerLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "w.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t2','T2')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Worker lifecycle qualification", reviewer_id="rev", executor_id="exec", budget_minor=100, idempotency_key="c1")
        self.w1 = h.register_worker(self.c, "t1", "worker-1", ["engineering"])
        self.w2 = h.register_worker(self.c, "t1", "worker-2", ["engineering"])

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def work_item(self):
        rep = ac.build_review_report(self.c, "t1", self.cyc["id"], summary="x")
        res = ac.record_review_response(self.c, "t1", self.cyc["id"], parent_message_id=rep["message"]["id"],
            content=json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "summary": "go",
                "next_tasks": [{"capability": "engineering", "instruction": "fix tests", "requirement_ids": ["R-1"]}]}), provider_id="p")
        return res["work_items"][0]

    def test_worker_auth_heartbeat_and_tenant_isolation(self):
        self.assertEqual(h.worker_heartbeat(self.c, "t1", "worker-1", self.w1["token"])["healthy"], True)
        with self.assertRaises(h.HardeningError): h.authenticate_worker(self.c, "t1", "worker-1", "wrong")
        with self.assertRaises(h.HardeningError): h.authenticate_worker(self.c, "t2", "worker-1", self.w1["token"])
        with self.assertRaises(h.HardeningError): h.register_worker(self.c, "t1", "worker-1", ["engineering"])
        with self.assertRaises(h.HardeningError): h.register_worker(self.c, "t1", "bad worker", ["engineering"])
        with self.assertRaises(h.HardeningError): h.register_worker(self.c, "t1", "worker-3", ["shell"])
        with self.assertRaises(h.HardeningError): h.acquire_lease(self.c, "t1", self.cyc["id"], "missing", "worker-3")

    def test_fencing_monotonic_renew_complete_and_stale_rejection(self):
        wi = self.work_item()
        l1 = h.acquire_lease(self.c, "t1", self.cyc["id"], wi, "worker-1", lease_seconds=60)
        self.assertEqual(l1["fencing_token"], 1)
        ren = h.renew_lease(self.c, "t1", l1["lease_id"], l1["lease_token"], 1, "worker-1", lease_seconds=120)
        self.assertEqual(ren["fencing_token"], 1)
        with self.assertRaises(h.HardeningError):
            h.renew_lease(self.c, "t1", l1["lease_id"], l1["lease_token"], 0, "worker-1")
        with self.assertRaises(h.HardeningError):
            h.renew_lease(self.c, "t1", l1["lease_id"], l1["lease_token"], 1, "worker-2")
        # expire lease, requeue work, reassign with higher fencing token
        self.c.execute("UPDATE collaboration_leases SET expires_at='2000-01-01T00:00:00Z' WHERE id=?", (l1["lease_id"],)); self.c.commit()
        exp = h.expire_leases(self.c, "t1", self.cyc["id"]); self.assertEqual(exp["expired"], 1)
        with self.assertRaises(h.HardeningError):
            h.complete_work(self.c, "t1", l1["lease_id"], l1["lease_token"], 1, "worker-1", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")
        l2 = h.acquire_lease(self.c, "t1", self.cyc["id"], wi, "worker-2", lease_seconds=30)
        self.assertEqual(l2["fencing_token"], 2)
        with self.assertRaises(h.HardeningError):
            h.complete_work(self.c, "t1", l1["lease_id"], l1["lease_token"], 1, "worker-1", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")
        with self.assertRaises(h.HardeningError):
            h.complete_work(self.c, "t1", l2["lease_id"], l2["lease_token"], 1, "worker-2", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")
        done = h.complete_work(self.c, "t1", l2["lease_id"], l2["lease_token"], 2, "worker-2", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")
        self.assertEqual(done["status"], "completed")
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_work_items WHERE id=?", (wi,)).fetchone()[0], "completed")

    def test_worker_revocation_and_stale_budget_settlement(self):
        wi = self.work_item()
        l1 = h.acquire_lease(self.c, "t1", self.cyc["id"], wi, "worker-1", lease_seconds=60)
        res = h.reserve_budget(self.c, "t1", self.cyc["id"], 10, "bud1")
        revoked = h.revoke_worker(self.c, "t1", "worker-1")
        self.assertEqual(revoked["revoked_leases"], 1)
        with self.assertRaises(h.HardeningError):
            h.settle_budget_for_lease(self.c, "t1", res["id"], l1["lease_id"], l1["lease_token"], 1, "worker-1")
        with self.assertRaises(h.HardeningError):
            h.complete_work(self.c, "t1", l1["lease_id"], l1["lease_token"], 1, "worker-1", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")
        with self.assertRaises(h.HardeningError):
            h.acquire_lease(self.c, "t1", self.cyc["id"], wi, "worker-1")

    def test_emergency_stop_blocks_renewal_and_completion(self):
        wi = self.work_item()
        l = h.acquire_lease(self.c, "t1", self.cyc["id"], wi, "worker-1", lease_seconds=60)
        stop = h.effective_emergency_stop(self.c, "t1", self.cyc["id"], actor="owner", reason="test")
        self.assertEqual(stop["effective_cancellation"]["revoked_leases"], 1)
        with self.assertRaises(h.HardeningError):
            h.renew_lease(self.c, "t1", l["lease_id"], l["lease_token"], 1, "worker-1")
        with self.assertRaises(h.HardeningError):
            h.complete_work(self.c, "t1", l["lease_id"], l["lease_token"], 1, "worker-1", evidence_digest="sha256:abc", evidence_reference="docs/evidence/lifecycle.json")


if __name__ == "__main__": unittest.main()
