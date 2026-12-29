"""Real SQLite fault-injection qualification for atomic worker completion."""
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest

from server import ai_collaboration as ac, collaboration_controller as ctrl
from server import collaboration_hardening as hard, collaboration_worker as cw, db, api as api_mod


class CompletionAtomicTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self.tmp.name,"completion.db")); self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.conn.commit()
        ac.register_protocol(self.conn,"Improved Development Loop","1.0",ac.STAGES)
        self.cycle = ac.create_cycle(self.conn,"t1","Offline atomic completion",reviewer_id="reviewer",
                                    executor_id="executor",budget_minor=10,idempotency_key="atomic")["id"]
        ctrl.start(self.conn,"t1",self.cycle)
        self.work = ac._create_work_item(self.conn,"t1",self.cycle,"",{"capability":"engineering",
                                   "instruction":"Synthetic evidence","requirement_ids":[]})
        self.conn.commit()
        hard.register_worker(self.conn,"t1","worker",["engineering"])

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def dispatch(self, amount=3):
        return ctrl.dispatch_work(self.conn,"t1",self.cycle,"worker",budget_amount=amount)

    def complete(self, dispatched):
        l=dispatched["lease"]
        return ctrl.record_worker_completion(self.conn,"t1",l["lease_id"],l["lease_token"],l["fencing_token"],
                                             "worker","sha256:"+"a"*64,"docs/evidence/synthetic.json")

    def snapshot(self, d):
        # A separate connection observes only durable state.
        c=self.database.connect()
        try:
            return dict(work=c.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],
                        lease=c.execute("SELECT status FROM collaboration_leases WHERE id=?",(d["lease"]["lease_id"],)).fetchone()[0],
                        reserve=c.execute("SELECT status FROM collaboration_budget_reservations WHERE id=?",(d["budget_reservation"]["id"],)).fetchone()[0],
                        evidence=c.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE cycle_id=? AND kind='worker_result'",(self.cycle,)).fetchone()[0],
                        review=c.execute("SELECT COUNT(*) FROM collaboration_outbox WHERE cycle_id=? AND event_type='review_requested'",(self.cycle,)).fetchone()[0],
                        spent=c.execute("SELECT spent_minor FROM collaboration_cycles WHERE id=?",(self.cycle,)).fetchone()[0])
        finally:c.close()

    def test_evidence_insert_failure_rolls_back_every_completion_mutation(self):
        d=self.dispatch()
        before=self.snapshot(d)
        self.conn.execute("CREATE TRIGGER fail_evidence BEFORE INSERT ON collaboration_evidence WHEN NEW.kind='worker_result' BEGIN SELECT RAISE(ABORT,'synthetic evidence failure'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError): self.complete(d)
        self.assertEqual(self.snapshot(d),before)
        self.assertFalse(self.conn.in_transaction)
        self.conn.execute("DROP TRIGGER fail_evidence"); self.conn.commit()
        self.complete(d)
        self.assertEqual(self.snapshot(d),dict(work="completed",lease="released",reserve="settled",evidence=1,review=1,spent=3))

    def test_outbox_insert_failure_rolls_back_evidence_and_completion(self):
        d=self.dispatch()
        before=self.snapshot(d)
        self.conn.execute("CREATE TRIGGER fail_review BEFORE INSERT ON collaboration_outbox WHEN NEW.event_type='review_requested' BEGIN SELECT RAISE(ABORT,'synthetic outbox failure'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError): self.complete(d)
        self.assertEqual(self.snapshot(d),before)

    def test_success_settles_exact_reservation_and_duplicate_is_rejected(self):
        d=self.dispatch()
        done=self.complete(d)
        self.assertEqual(done["completion"]["work_item_id"],self.work)
        self.assertEqual(self.snapshot(d),dict(work="completed",lease="released",reserve="settled",evidence=1,review=1,spent=3))
        with self.assertRaises(hard.HardeningError):self.complete(d)
        self.assertEqual(self.snapshot(d),dict(work="completed",lease="released",reserve="settled",evidence=1,review=1,spent=3))

    def test_duplicate_outbox_key_cannot_substitute_another_evidence(self):
        d=self.dispatch()
        ctrl.enqueue_outbox(self.conn,"t1",self.cycle,"review_requested",{"evidence_id":"unrelated"},
                            "review_requested:"+self.work)
        before=self.snapshot(d)
        with self.assertRaises(ctrl.ControllerError): self.complete(d)
        self.assertEqual(self.snapshot(d),before)

    def test_settlement_fault_rolls_back_status_evidence_review_and_budget(self):
        d=self.dispatch()
        before=self.snapshot(d)
        self.conn.execute("CREATE TRIGGER fail_settlement BEFORE UPDATE OF status ON collaboration_budget_reservations WHEN NEW.status='settled' BEGIN SELECT RAISE(ABORT,'synthetic settlement failure'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError): self.complete(d)
        self.assertEqual(self.snapshot(d),before)
        self.assertFalse(self.conn.in_transaction)

    def test_dispatch_fault_and_budget_denial_leave_no_lease_or_reservation(self):
        self.conn.execute("CREATE TRIGGER fail_dispatch BEFORE INSERT ON collaboration_outbox WHEN NEW.event_type='work_dispatched' BEGIN SELECT RAISE(ABORT,'synthetic dispatch failure'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError): self.dispatch()
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"queued")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_leases").fetchone()[0],0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_budget_reservations").fetchone()[0],0)
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],0)
        self.conn.execute("DROP TRIGGER fail_dispatch"); self.conn.commit()
        with self.assertRaises(hard.HardeningError): self.dispatch(11)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_leases").fetchone()[0],0)
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"queued")

    def test_retry_reservation_is_new_generation_and_no_public_settlement_bypass(self):
        first=self.dispatch()
        l=first["lease"]
        r=first["budget_reservation"]
        self.assertEqual(r["idempotency_key"],"dispatch:"+l["lease_id"])
        with self.assertRaises(hard.HardeningError):hard.settle_budget(self.conn,"t1",r["id"])
        with self.assertRaises(hard.HardeningError):hard.reserve_budget(self.conn,"t1",self.cycle,1,"dispatch:forged")
        with self.assertRaises(hard.HardeningError):hard.complete_work(self.conn,"t1",l["lease_id"],l["lease_token"],l["fencing_token"],"worker","sha256:"+"a"*64)
        hard.fail_work(self.conn,"t1",l["lease_id"],l["lease_token"],l["fencing_token"],"worker",
                       work_item_id=self.work,max_attempts=3,reservation_id=r["id"])
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],0)
        second=self.dispatch(4)
        self.assertNotEqual(second["budget_reservation"]["id"],r["id"])
        self.assertEqual(second["lease"]["fencing_token"],2)
        before=self.snapshot(second)
        with self.assertRaises(hard.HardeningError):self.complete(first)
        self.assertEqual(self.snapshot(second),before)
        self.complete(second)
        self.assertEqual(self.snapshot(second),dict(work="completed",lease="released",reserve="settled",evidence=1,review=1,spent=4))

    def test_missing_or_tampered_dispatch_reservation_and_wrong_cycle_fail_closed(self):
        d=self.dispatch()
        l=d["lease"]; r=d["budget_reservation"]
        before=self.snapshot(d)
        with self.assertRaises(hard.HardeningError):
            ctrl.record_worker_completion(self.conn,"t1",l["lease_id"],l["lease_token"],l["fencing_token"],"worker",
                                          "sha256:"+"a"*64,"docs/evidence/synthetic.json",expected_cycle_id="other")
        self.assertEqual(self.snapshot(d),before)
        self.conn.execute("UPDATE collaboration_budget_reservations SET idempotency_key='other' WHERE id=?",(r["id"],)); self.conn.commit()
        with self.assertRaises(hard.HardeningError):self.complete(d)
        self.assertEqual(self.snapshot(d),before)

    def test_worker_real_entrypoint_evidence_failure_returns_no_false_completion(self):
        def handle(task,workspace):
            Path(workspace,"evidence.json").write_text(json.dumps(task))
            return {"evidence_reference":"evidence.json"}
        worker,_=cw.CollaborationWorker.register(self.conn,"t1","worker-two",["engineering"],{"engineering":handle},budget_amount=3)
        self.conn.execute("CREATE TRIGGER fail_evidence_worker BEFORE INSERT ON collaboration_evidence WHEN NEW.kind='worker_result' BEGIN SELECT RAISE(ABORT,'synthetic evidence failure'); END")
        self.conn.commit()
        out=worker.run_once(cycle_id=self.cycle)
        self.assertFalse(out["executed"])
        self.assertEqual(out["failure_cleanup"]["status"],"queued")
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"queued")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE kind='worker_result'").fetchone()[0],0)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_outbox WHERE event_type='review_requested'").fetchone()[0],0)
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],0)
        self.conn.execute("DROP TRIGGER fail_evidence_worker"); self.conn.commit()
        self.assertTrue(worker.run_once(cycle_id=self.cycle)["executed"])
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],3)

    def test_low_level_completion_cannot_commit_without_evidence_and_uses_same_transaction(self):
        lease=hard.acquire_lease(self.conn,"t1",self.cycle,self.work,"worker")
        with self.assertRaises(hard.HardeningError):
            hard.complete_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",evidence_digest="sha256:"+"a"*64)
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"in_progress")
        self.conn.execute("CREATE TRIGGER fail_low_level_evidence BEFORE INSERT ON collaboration_evidence WHEN NEW.kind='worker_result' BEGIN SELECT RAISE(ABORT,'synthetic low-level failure'); END")
        self.conn.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            hard.complete_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",evidence_digest="sha256:"+"a"*64,evidence_reference="docs/evidence/direct.json")
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"in_progress")
        self.conn.execute("DROP TRIGGER fail_low_level_evidence"); self.conn.commit()
        result=hard.complete_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",evidence_digest="sha256:"+"a"*64,evidence_reference="docs/evidence/direct.json")
        self.assertEqual(result["status"],"completed")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE kind='worker_result'").fetchone()[0],1)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_outbox WHERE event_type='review_requested'").fetchone()[0],1)

    def test_two_sqlite_connections_can_publish_completion_only_once(self):
        d=self.dispatch()
        lease=d["lease"];barrier=threading.Barrier(2);results=[]
        def complete():
            conn=self.database.connect()
            try:
                barrier.wait(timeout=5)
                try:
                    ctrl.record_worker_completion(conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",
                                                  "sha256:"+"a"*64,"docs/evidence/concurrent.json")
                    results.append("completed")
                except hard.HardeningError:
                    results.append("rejected")
            finally:conn.close()
        threads=[threading.Thread(target=complete) for _ in range(2)]
        for thread in threads:thread.start()
        for thread in threads:thread.join(timeout=10)
        self.assertFalse(any(t.is_alive() for t in threads))
        self.assertEqual(sorted(results),["completed","rejected"])
        self.assertEqual(self.snapshot(d),dict(work="completed",lease="released",reserve="settled",evidence=1,review=1,spent=3))

    def test_nested_completion_refuses_caller_transaction_without_committing_it(self):
        d=self.dispatch()
        before=self.snapshot(d)
        self.conn.execute("UPDATE collaboration_work_items SET instruction='unrelated caller edit' WHERE id=?",(self.work,))
        with self.assertRaises(ctrl.ControllerError):self.complete(d)
        self.assertTrue(self.conn.in_transaction)
        self.assertEqual(self.snapshot(d),before)
        other=self.database.connect()
        try:self.assertEqual(other.execute("SELECT instruction FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone()[0],"Synthetic evidence")
        finally:other.close()
        self.conn.rollback()
        self.complete(d)
        self.assertEqual(self.snapshot(d)["work"],"completed")

    def test_wrong_work_assignment_fails_without_partial_completion(self):
        d=self.dispatch()
        self.conn.execute("UPDATE collaboration_work_items SET assigned_agent_id='other' WHERE id=?",(self.work,));self.conn.commit()
        before=self.snapshot(d)
        with self.assertRaises(hard.HardeningError):self.complete(d)
        self.assertEqual(self.snapshot(d),before)

class CompletionApiTests(unittest.TestCase):
    def test_legacy_api_requires_evidence_and_cycle_binding_then_commits_atomically(self):
        with tempfile.TemporaryDirectory() as tmp:
            database=db.Database(os.path.join(tmp,"api.db"));database.migrate()
            api=api_mod.Api(database,auth_limit=1000)
            status,p=api.handle("POST","/api/v1/auth/register",{"email":"atomic@example.test","password":"correct horse battery","tenant_name":"Atomic"},None,"test")
            self.assertEqual(status,201,p)
            token=p["data"]["token"]
            def call(method,path,body=None):
                return api.handle(method,"/api/v1"+path,body,token,"test")
            status,p=call("POST","/ai-collaboration/cycles",{"objective":"Atomic completion API","reviewer_id":"reviewer","executor_id":"executor","budget_minor":10,"idempotency_key":"api-atomic"})
            self.assertEqual(status,201,p);cid=p["data"]["id"]
            prefix="/ai-collaboration/cycles/"+cid
            self.assertEqual(call("POST",prefix+"/controller-start",{})[0],200)
            self.assertEqual(call("POST","/ai-collaboration/workers",{"worker_id":"worker-api","capabilities":["engineering"]})[0],201)
            status,p=call("POST",prefix+"/report",{"summary":"ready"});self.assertEqual(status,201,p)
            decision=json.dumps({"decision":"revise","instructions":[],"findings":[],"evidence_checked":True,"summary":"go",
                                 "next_tasks":[{"capability":"engineering","instruction":"synthetic","requirement_ids":[]}]})
            status,p=call("POST",prefix+"/review",{"parent_message_id":p["data"]["message"]["id"],"content":decision,"provider_id":"fixture"})
            self.assertEqual(status,201,p)
            status,p=call("POST",prefix+"/dispatch",{"worker_id":"worker-api","budget_amount":3})
            self.assertEqual(status,200,p);lease=p["data"]["lease"];reservation=p["data"]["budget_reservation"]
            body={"lease_id":lease["lease_id"],"lease_token":lease["lease_token"],"fencing_token":lease["fencing_token"],
                  "worker_id":"worker-api","evidence_digest":"sha256:"+"a"*64}
            self.assertNotEqual(call("POST",prefix+"/lease-complete",body)[0],200)
            self.assertNotEqual(call("POST","/ai-collaboration/cycles/other/complete",{**body,"evidence_reference":"docs/evidence/api.json"})[0],200)
            status,p=call("POST",prefix+"/lease-complete",{**body,"evidence_reference":"docs/evidence/api.json"})
            self.assertEqual(status,200,p);self.assertEqual(p["data"]["status"],"completed")
            conn=database.connect()
            try:
                self.assertEqual(conn.execute("SELECT status FROM collaboration_budget_reservations WHERE id=?",(reservation["id"],)).fetchone()[0],"settled")
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE cycle_id=? AND kind='worker_result'",(cid,)).fetchone()[0],1)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM collaboration_outbox WHERE cycle_id=? AND event_type='review_requested'",(cid,)).fetchone()[0],1)
            finally:conn.close()


if __name__=="__main__":unittest.main()
