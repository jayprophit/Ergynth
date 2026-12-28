import hashlib, json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_hardening as h, collaboration_controller as ctrl, collaboration_worker as cw, db


class WorkerLoopTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "wl.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Execute bounded evidence task", reviewer_id="rev", executor_id="exec",
                                   budget_minor=20, idempotency_key="wl1")
        ctrl.start(self.c, "t1", self.cyc["id"])
        self.handler_calls = []
        def handler(task, workspace):
            self.handler_calls.append(dict(task))
            # Real bounded execution: produce source artifact, validate it, capture evidence.
            source = "def answer():\n    return 42\n"
            with open(os.path.join(workspace, "bounded_module.py"), "w") as f:
                f.write(source)
            ns = {}
            exec(compile(source, "bounded_module.py", "exec"), ns)
            assert ns["answer"]() == 42
            evidence = {"task_id": task["work_item_id"], "test": "answer==42", "passed": True,
                        "source_digest": "sha256:" + hashlib.sha256(source.encode()).hexdigest(),
                        "worker_id": task["worker_id"], "fencing_token": task["fencing_token"]}
            rel = "evidence/result.json"; os.makedirs(os.path.join(workspace, "evidence"), exist_ok=True)
            payload = json.dumps(evidence, sort_keys=True)
            with open(os.path.join(workspace, rel), "w") as f: f.write(payload)
            return {"evidence_digest": "sha256:" + hashlib.sha256(payload.encode()).hexdigest(),
                    "evidence_reference": rel, "output": evidence}
        self.worker, self.token = cw.CollaborationWorker.register(
            self.c, "t1", "worker-loop", ["engineering"], {"engineering": handler}, lease_seconds=30, budget_amount=4)

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def seed_work(self):
        return ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering",
            "instruction": "Create bounded module, verify answer()==42, emit evidence", "requirement_ids": ["R-1"]})

    def test_worker_authenticates_leases_executes_tests_evidence_and_completes(self):
        wi = self.seed_work()
        out = self.worker.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(out["executed"]); self.assertEqual(out["status"], "completed")
        self.assertEqual(out["fencing_token"], 1)
        self.assertEqual(self.handler_calls[0]["work_item_id"], wi)
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_work_items WHERE id=?", (wi,)).fetchone()[0], "completed")
        ev = self.c.execute("SELECT kind,reference,digest FROM collaboration_evidence WHERE tenant_id='t1' AND cycle_id=?", (self.cyc["id"],)).fetchall()
        self.assertEqual(len(ev), 1); self.assertEqual(ev[0]["kind"], "worker_result")
        self.assertTrue(ev[0]["digest"].startswith("sha256:"))
        outbox = ctrl.pending_outbox(self.c, "t1", self.cyc["id"])
        self.assertTrue(any(e["event_type"] == "review_requested" for e in outbox))
        # no duplicate execution for completed work
        again = self.worker.run_once(cycle_id=self.cyc["id"])
        self.assertFalse(again["executed"]); self.assertEqual(again["reason"], "no_eligible_work")
        self.assertEqual(len(self.handler_calls), 1)

    def test_wrong_token_rejected_and_handler_failure_releases_lease(self):
        self.seed_work()
        with self.assertRaises(h.HardeningError):
            cw.CollaborationWorker(self.c, "t1", "worker-loop", "wrong", ["engineering"], {"engineering": lambda t, w: {}})
        def failing(task, workspace):
            raise RuntimeError("bounded failure")
        w, _ = cw.CollaborationWorker.register(self.c, "t1", "worker-fail", ["engineering"], {"engineering": failing})
        out = w.run_once(cycle_id=self.cyc["id"])
        self.assertFalse(out["executed"]); self.assertEqual(out["status"], "failed")
        self.assertEqual(self.c.execute("SELECT status FROM collaboration_work_items WHERE tenant_id='t1' AND capability='engineering'").fetchone()[0], "queued")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE tenant_id='t1'").fetchone()[0], 0)
        # successful worker can then take the requeued work with higher fencing token
        wi = self.c.execute("SELECT id FROM collaboration_work_items WHERE tenant_id='t1'").fetchone()[0]
        # complete the requeued item via worker; fencing token must increase
        ok = self.worker.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(ok["executed"]); self.assertEqual(ok["fencing_token"], 2)

    def test_capability_restriction_and_emergency_stop_blocks_execution(self):
        ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "finance", "instruction": "not mine", "requirement_ids": []})
        ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering", "instruction": "mine", "requirement_ids": []})
        out = self.worker.run_once(cycle_id=self.cyc["id"])
        self.assertTrue(out["executed"])
        self.assertEqual(self.handler_calls[0]["capability"], "engineering")
        # emergency stop cancels remaining work and prevents leases
        rem = self.c.execute("SELECT id FROM collaboration_work_items WHERE tenant_id='t1' AND status='queued'").fetchone()
        stop = h.effective_emergency_stop(self.c, "t1", self.cyc["id"], actor="owner", reason="test")
        self.assertEqual(stop["effective_cancellation"]["cancelled_work"], 1)
        self.assertFalse(self.worker.run_once(cycle_id=self.cyc["id"])["executed"])


if __name__ == "__main__": unittest.main()
