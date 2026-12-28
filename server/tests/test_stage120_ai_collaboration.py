import json, os, tempfile, unittest
from server import ai_collaboration as ac, db


class Adapter:
    def __init__(self, name, content=None, error=None):
        self.name = name; self.content = content; self.error = error; self.calls = 0
    def review(self, message):
        self.calls += 1
        if self.error: raise RuntimeError(self.error)
        return {"content": self.content, "provider_id": self.name, "model_id": "stub", "expenditure_minor": 0, "evidence_checked": True}


class CollaborationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "c.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')")
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t2','T2')"); self.c.commit()
        self.proto = ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def cycle(self, **kw):
        args = dict(reviewer_id="chatgpt:kai", executor_id="pi:exec", repository_id="jayprophit/Ergynth",
                    max_iterations=3, budget_minor=10, idempotency_key="cyc1", actor="owner")
        args.update(kw)
        return ac.create_cycle(self.c, "t1", "Continue autonomous engineering", **args)

    def review_json(self, decision="revise", tasks=None, instructions=None):
        return json.dumps({"decision": decision, "instructions": instructions or [],
                           "findings": ["tests passed"], "next_tasks": tasks if tasks is not None else [
                               {"capability": "engineering", "instruction": "Implement CI repair engine", "requirement_ids": ["R-1"]}],
                           "evidence_checked": True, "summary": "Reviewed implementation"})

    def test_protocol_idempotency_and_conflict(self):
        p2 = ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.assertTrue(p2["duplicate"]); self.assertEqual(p2["digest"], self.proto["digest"])
        with self.assertRaises(ac.CollaborationError):
            ac.register_protocol(self.c, "Improved Development Loop", "1.0", ["different"])
        self.assertEqual(len(ac.list_protocols(self.c)), 1)
        self.assertTrue(ac.ensure_improved_development_loop(self.c)["duplicate"])

    def test_cycle_idempotency_validation_and_tenant_isolation(self):
        c1 = self.cycle(); c2 = self.cycle()
        self.assertFalse(c1["duplicate"]); self.assertTrue(c2["duplicate"]); self.assertEqual(c1["id"], c2["id"])
        with self.assertRaises(ac.CollaborationError): self.cycle(idempotency_key="bad", max_iterations=0)
        with self.assertRaises(ac.CollaborationError): self.cycle(idempotency_key="bad2", budget_minor=-1)
        with self.assertRaises(ac.CollaborationError): self.cycle(idempotency_key="bad3", reviewer_id="")
        with self.assertRaises(LookupError): ac.get_cycle(self.c, "t2", c1["id"])
        self.assertEqual(ac.list_cycles(self.c, "t2"), [])

    def test_message_idempotency_parent_validation_secret_rejection_and_tenant(self):
        c = self.cycle()
        m1 = ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="chatgpt:kai", recipient_type="ai",
                               recipient_id="pi:exec", role="review_response", content="{}", idempotency_key="m1")
        m2 = ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="chatgpt:kai", recipient_type="ai",
                               recipient_id="pi:exec", role="review_response", content="{}", idempotency_key="m1")
        self.assertTrue(m2["duplicate"]); self.assertEqual(m1["id"], m2["id"])
        with self.assertRaises(ac.CollaborationError):
            ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="x", recipient_type="ai", recipient_id="y",
                              role="r", content="api_key=sk-123456789012345678901234567890123456")
        with self.assertRaises(LookupError):
            ac.append_message(self.c, "t2", c["id"], sender_type="ai", sender_id="x", recipient_type="ai", recipient_id="y", role="r", content="ok")
        with self.assertRaises(LookupError):
            ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="x", recipient_type="ai", recipient_id="y",
                              role="r", content="hi", parent_message_id="missing")
        self.assertEqual(ac.get_inbox(self.c, "t1", "pi:exec")[0]["id"], m1["id"])

    def test_budget_enforced_and_acknowledge_transitions(self):
        c = self.cycle(budget_minor=5)
        m = ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="chatgpt:kai", recipient_type="ai",
                              recipient_id="pi:exec", role="a", content="x", expenditure_minor=3, idempotency_key="b1")
        with self.assertRaises(ac.CollaborationError): ac.append_message(
            self.c, "t1", c["id"], sender_type="ai", sender_id="chatgpt:kai", recipient_type="ai",
            recipient_id="pi:exec", role="a", content="y", expenditure_minor=3, idempotency_key="b2")
        self.assertEqual(ac.get_cycle(self.c, "t1", c["id"])["spent_minor"], 3)
        ack = ac.acknowledge_message(self.c, "t1", m["id"], recipient_id="pi:exec")
        self.assertTrue(ack["acknowledged"]); self.assertEqual(ack["status"], "acknowledged")
        with self.assertRaises(ac.CollaborationError): ac.acknowledge_message(self.c, "t1", m["id"], recipient_id="wrong")
        proc = ac.mark_message_processed(self.c, "t1", m["id"], evidence_refs=["docs/e.json"], usage={"tokens": 10})
        self.assertEqual(proc["status"], "processed"); self.assertEqual(proc["evidence_refs"], ["docs/e.json"])

    def test_report_review_valid_creates_work_and_iteration(self):
        c = self.cycle()
        out = ac.build_review_report(self.c, "t1", c["id"], test_evidence={"passed": True, "tests_run": 15},
                                     ci_status={"checks": 4, "green": True}, changed_paths=["server/x.py"],
                                     summary="Stage complete")
        self.assertEqual(out["report"]["schema"], "ergynth.collaboration.report/v1")
        req_id = out["message"]["id"]
        res = ac.record_review_response(self.c, "t1", c["id"], parent_message_id=req_id,
                                        content=self.review_json(), provider_id="chatgpt", model_id="kai")
        self.assertFalse(res["duplicate"]); self.assertEqual(res["cycle_status"], "executing")
        self.assertEqual(len(res["work_items"]), 1)
        cyc = ac.get_cycle(self.c, "t1", c["id"]); self.assertEqual(cyc["iteration"], 1)
        wi = self.c.execute("SELECT * FROM collaboration_work_items WHERE id=?", (res["work_items"][0],)).fetchone()
        self.assertEqual(wi["status"], "queued"); self.assertEqual(json.loads(wi["requirement_ids_json"]), ["R-1"])
        # duplicate response via idempotency key is not applied twice
        again = ac.record_review_response(self.c, "t1", c["id"], parent_message_id=req_id,
                                          content=self.review_json(), provider_id="chatgpt", model_id="kai")
        self.assertTrue(again["duplicate"])
        self.assertEqual(ac.get_cycle(self.c, "t1", c["id"])["iteration"], 1)

    def test_adapter_fallback_and_unavailable_state(self):
        c = self.cycle()
        bad = Adapter("bad", error="provider down")
        good = Adapter("good", content=self.review_json(decision="approve", instructions=["Ship it"], tasks=[]))
        res = ac.submit_report_for_review(self.c, "t1", c["id"], [bad, good], report_kwargs={"summary": "round 1"})
        self.assertIsNotNone(res["response"]); self.assertEqual(len(res["attempts"]), 2)
        self.assertFalse(res["attempts"][0]["ok"]); self.assertTrue(res["attempts"][1]["ok"])
        self.assertEqual(ac.get_cycle(self.c, "t1", c["id"])["status"], "completed")
        # already reviewed iteration is not sent again
        dup = ac.submit_report_for_review(self.c, "t1", c["id"], [good])
        self.assertTrue(dup["duplicate"]); self.assertEqual(good.calls, 1)
        c2 = self.cycle(idempotency_key="cyc2")
        allbad = ac.submit_report_for_review(self.c, "t1", c2["id"], [bad, Adapter("bad2", error="timeout")])
        self.assertEqual(allbad["reason"], "all_reviewers_unavailable")
        self.assertEqual(ac.get_cycle(self.c, "t1", c2["id"])["status"], "review_requested")

    def test_invalid_review_quarantined_and_no_work_created(self):
        c = self.cycle()
        m = ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="chatgpt:kai", recipient_type="ai",
                              recipient_id="pi:exec", role="development_report", content="{}")
        for bad in ["not json", '{"decision":"approve"}', json.dumps({"decision": "run_shell", "instructions": []}),
                    json.dumps({"decision": "revise", "next_tasks": [{"capability": "engineering", "instruction": "x", "shell": "rm -rf /"}]}),
                    json.dumps({"decision": "revise", "next_tasks": [{"capability": "eng", "instruction": "x", "requirement_ids": "R1"}]})]:
            with self.assertRaises(ac.CollaborationError):
                ac.record_review_response(self.c, "t1", c["id"], parent_message_id=m["id"], content=bad,
                                          idempotency_key="bad-" + str(abs(hash(bad))))
        q = self.c.execute("SELECT COUNT(*) FROM collaboration_messages WHERE tenant_id='t1' AND status='quarantined'").fetchone()[0]
        self.assertEqual(q, 5)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id='t1'").fetchone()[0], 0)
        self.assertEqual(ac.get_cycle(self.c, "t1", c["id"])["status"], "review_requested")

    def test_max_iterations_bounds_work_items(self):
        c = self.cycle(max_iterations=1)
        for i in range(2):
            rep = ac.build_review_report(self.c, "t1", c["id"], summary="it %d" % i)
            ac.record_review_response(self.c, "t1", c["id"], parent_message_id=rep["message"]["id"],
                                      content=self.review_json(),
                                      idempotency_key="resp%d" % i, provider_id="p")
        cyc = ac.get_cycle(self.c, "t1", c["id"])
        self.assertEqual(cyc["status"], "failed"); self.assertEqual(cyc["current_stage"], "max_iterations")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id='t1'").fetchone()[0], 1)

    def test_checkpoint_recover_tamper_and_controls(self):
        c = self.cycle()
        ac.append_message(self.c, "t1", c["id"], sender_type="ai", sender_id="pi:exec", recipient_type="ai",
                          recipient_id="chatgpt:kai", role="report", content="{}")
        chk = ac.checkpoint_cycle(self.c, "t1", c["id"], note="after report")
        self.assertEqual(chk["seq"], 1)
        rec = ac.recover_cycle(self.c, "t1", c["id"])
        self.assertTrue(rec["recovered"]); self.assertEqual(rec["status"], "running")
        p = ac.pause_cycle(self.c, "t1", c["id"], actor="owner"); self.assertEqual(p["status"], "paused")
        self.assertEqual(ac.recover_cycle(self.c, "t1", c["id"])["status"], "paused")
        self.assertEqual(ac.resume_cycle(self.c, "t1", c["id"], actor="owner")["status"], "running")
        es = ac.emergency_stop(self.c, "t1", c["id"], actor="owner", reason="test")
        self.assertEqual(es["status"], "emergency_stopped")
        self.assertEqual(ac.recover_cycle(self.c, "t1", c["id"])["status"], "emergency_stopped")
        with self.assertRaises(ac.CollaborationError): ac.resume_cycle(self.c, "t1", c["id"])
        # tamper detection
        self.c.execute("UPDATE collaboration_checkpoints SET state_json='{}' WHERE id=?", (chk["checkpoint_id"],)); self.c.commit()
        with self.assertRaises(ac.CollaborationError): ac.recover_cycle(self.c, "t1", c["id"])
        self.assertGreaterEqual(len(ac.events(self.c, "t1", c["id"])), 5)


if __name__ == "__main__": unittest.main()
