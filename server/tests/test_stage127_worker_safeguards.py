from pathlib import Path
import hashlib, json, os, tempfile, time, unittest
from server import ai_collaboration as ac, collaboration_hardening as h, collaboration_controller as ctrl, collaboration_worker as cw, db


class WorkerSafeguardTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "s.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Worker safeguard qualification", reviewer_id="rev", executor_id="exec",
                                   budget_minor=10, idempotency_key="sg1")
        ctrl.start(self.c, "t1", self.cyc["id"])
        self.wi = ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering",
            "instruction": "Produce verified evidence artifact", "requirement_ids": ["R-1"]})

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def good_handler(self, task, ws):
        p = os.path.join(ws, "artifact.json"); data = json.dumps({"ok": True, "task": task["work_item_id"]}).encode()
        with open(p, "wb") as f: f.write(data)
        return {"evidence_digest": "sha256:" + hashlib.sha256(data).hexdigest(), "evidence_reference": "artifact.json"}

    def test_digest_is_recomputed_persisted_and_mismatch_rejected_with_budget_refund(self):
        w, _ = cw.CollaborationWorker.register(self.c, "t1", "w-good", ["engineering"], {"engineering": self.good_handler},
                                                budget_amount=3, max_attempts=3)
        out = w.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(out["executed"])
        ev_rows = self.c.execute("SELECT reference,digest FROM collaboration_evidence WHERE tenant_id='t1'").fetchall()
        self.assertEqual(len(ev_rows), 1)
        persisted = os.path.join(os.path.dirname(self.path), ev_rows[0]["reference"])
        self.assertTrue(os.path.isfile(persisted))
        self.assertEqual("sha256:" + hashlib.sha256(Path(persisted).read_bytes()).hexdigest(), ev_rows[0]["digest"])
        # Duplicate completion cannot occur
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE tenant_id='t1'").fetchone()[0], 1)
        # Mismatched digest handler is rejected and its reservation is released.
        c2 = ac.create_cycle(self.c, "t1", "Forged digest test", reviewer_id="rev", executor_id="exec", budget_minor=10, idempotency_key="sg2")
        ctrl.start(self.c, "t1", c2["id"])
        ac._create_work_item(self.c, "t1", c2["id"], "", {"capability": "engineering", "instruction": "forge", "requirement_ids": []})
        def forged(task, ws):
            path = os.path.join(ws, "f.json"); Path(path).write_text("real-data")
            return {"evidence_digest": "sha256:" + "0" * 64, "evidence_reference": "f.json"}
        w2, _ = cw.CollaborationWorker.register(self.c, "t1", "w-forge", ["engineering"], {"engineering": forged},
                                                 budget_amount=3, max_attempts=3)
        bad = w2.run_once(cycle_id=c2["id"])
        self.assertFalse(bad["executed"]); self.assertIn("does not match", bad["error"])
        self.assertEqual(ac.get_cycle(self.c, "t1", c2["id"])["spent_minor"], 0)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE tenant_id='t1' AND cycle_id=?", (c2["id"],)).fetchone()[0], 0)

    def test_periodic_heartbeat_renews_lease_and_bounded_failures_block_work(self):
        events = []
        def slow(task, ws):
            time.sleep(0.25)
            p = os.path.join(ws, "a.json"); Path(p).write_text("done")
            return {"evidence_reference": "a.json"}
        w, _ = cw.CollaborationWorker.register(self.c, "t1", "w-slow", ["engineering"], {"engineering": slow},
                                                lease_seconds=5, heartbeat_interval=0.05)
        out = w.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(out["executed"])
        renewals = self.c.execute("SELECT COUNT(*) FROM collaboration_events WHERE tenant_id='t1' AND event='work_lease_renewed'").fetchone()[0]
        self.assertGreaterEqual(renewals, 1)
        # bounded failures block work instead of endless requeue
        c2 = ac.create_cycle(self.c, "t1", "Bounded retry", reviewer_id="rev", executor_id="exec", idempotency_key="sg3")
        ctrl.start(self.c, "t1", c2["id"])
        wi = ac._create_work_item(self.c, "t1", c2["id"], "", {"capability": "engineering", "instruction": "fail", "requirement_ids": []})
        def fail(task, ws): raise RuntimeError("deterministic failure")
        wf, _ = cw.CollaborationWorker.register(self.c, "t1", "w-fail", ["engineering"], {"engineering": fail}, max_attempts=2)
        self.assertFalse(wf.run_once(cycle_id=c2["id"])["executed"])
        self.assertFalse(wf.run_once(cycle_id=c2["id"])["executed"])
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_work_items WHERE id=?", (wi,)).fetchone()[0], "blocked")
        self.assertFalse(wf.run_once(cycle_id=c2["id"])["executed"])


if __name__ == "__main__": unittest.main()
