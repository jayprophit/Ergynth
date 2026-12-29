from pathlib import Path
import hashlib, json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_hardening as h, collaboration_controller as ctrl, collaboration_worker as cw, db, live_reviewer as lr


class FakeReviewer:
    calls = 0
    last = None
    def review(self, conn, tenant_id, **kw):
        FakeReviewer.calls += 1; FakeReviewer.last = dict(kw)
        content = json.dumps({"decision": "revise", "instructions": [], "findings": ["collect evidence"], "evidence_checked": True,
            "summary": "needs more", "next_tasks": [{"capability": "engineering", "instruction": "Add independent evidence", "requirement_ids": ["R-1"]}]})
        return {"review": {"outcome": "CHANGES_REQUIRED", "content": content, "findings": ["collect evidence"], "severity": "medium",
                           "evidence_refs": kw.get("evidence_refs", []), "requested_corrections": ["Add independent evidence"],
                           "acceptance_recommendation": "revise", "summary": "needs more"},
                "provider": "fake-provider", "model": "fake-model", "genuine_inference": True}


class ReviewConsumerTests(unittest.TestCase):
    def setUp(self):
        FakeReviewer.calls = 0
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "rc.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Automatic review consumer qualification", reviewer_id="rev", executor_id="exec",
                                   budget_minor=10, idempotency_key="rc1")
        ctrl.start(self.c, "t1", self.cyc["id"])
        self.wi = ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering",
            "instruction": "Produce evidence", "requirement_ids": ["R-1"]})
        def handler(task, ws):
            p = os.path.join(ws, "evidence.json"); data = json.dumps({"ok": True, "task": task["work_item_id"], "source_digests": {"candidate": "sha256:" + "a" * 64}, "worker_id": task["worker_id"], "fencing_token": task["fencing_token"]}).encode()
            Path(p).write_bytes(data)
            return {"evidence_reference": "evidence.json", "evidence_digest": "sha256:" + hashlib.sha256(data).hexdigest()}
        self.worker, _ = cw.CollaborationWorker.register(self.c, "t1", "w1", ["engineering"], {"engineering": handler}, budget_amount=2)

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def test_worker_completion_auto_claims_reviews_and_records_outcome(self):
        out = self.worker.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(out["executed"])
        res = lr.process_review_outbox(self.c, "t1", self.cyc["id"], FakeReviewer(), max_events=5)
        self.assertEqual(len(res), 1); self.assertEqual(res[0]["outcome"], "CHANGES_REQUIRED")
        self.assertEqual(FakeReviewer.calls, 1)
        # F001: actual evidence contents are delivered to the reviewer
        te = FakeReviewer.last["test_evidence"]
        self.assertIn("structured_evidence", te)
        self.assertEqual(te["structured_evidence"]["ok"], True)
        self.assertIn("content_text", te); self.assertIn("ok", te["content_text"])
        # F002: source digest is derived provenance, not the evidence artifact digest
        self.assertTrue(FakeReviewer.last["source_digest"].startswith("sha256:"))
        self.assertNotEqual(FakeReviewer.last["source_digest"], te["artifact_digest"])
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_outbox WHERE tenant_id='t1' AND event_type='review_requested'").fetchone()[0], "acknowledged")
        outcomes = self.c.execute("SELECT outcome FROM collaboration_review_outcomes WHERE tenant_id='t1'").fetchall()
        self.assertEqual(len(outcomes), 1)
        # corrective work item created
        queued = self.c.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id='t1' AND status='queued'").fetchone()[0]
        self.assertEqual(queued, 1)
        # duplicate call does not invoke reviewer again or create duplicate outcome
        res2 = lr.process_review_outbox(self.c, "t1", self.cyc["id"], FakeReviewer(), max_events=5)
        self.assertEqual(res2, []); self.assertEqual(FakeReviewer.calls, 1)

    def test_tampered_evidence_prevents_reviewer_call_and_dead_letters_event(self):
        out = self.worker.run_once(cycle_id=self.cyc["id"])
        ev = self.c.execute("SELECT reference FROM collaboration_evidence WHERE tenant_id='t1'").fetchone()[0]
        p = os.path.join(os.path.dirname(self.path), ev)
        Path(p).write_bytes(b"tampered")
        res = lr.process_review_outbox(self.c, "t1", self.cyc["id"], FakeReviewer(), max_events=5)
        self.assertEqual(len(res), 1); self.assertTrue(res[0]["dead"]); self.assertEqual(FakeReviewer.calls, 0)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_review_outcomes WHERE tenant_id='t1'").fetchone()[0], 0)
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_outbox WHERE tenant_id='t1' AND event_type='review_requested'").fetchone()[0], "dead")


if __name__ == "__main__": unittest.main()
