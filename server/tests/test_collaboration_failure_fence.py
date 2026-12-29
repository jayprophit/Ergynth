"""Offline failures must not corrupt newer leases or terminal work."""
import os
import tempfile
import unittest
from pathlib import Path

from server import ai_collaboration as ac, collaboration_controller as ctrl
from server import collaboration_hardening as hard, collaboration_worker as cw, db


class FailureFenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.db=db.Database(os.path.join(self.tmp.name,"failure.db")); self.db.migrate()
        self.conn=self.db.connect()
        self.conn.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.conn.commit()
        ac.register_protocol(self.conn,"Improved Development Loop","1.0",ac.STAGES)
        self.cycle=ac.create_cycle(self.conn,"t1","Offline failure-fencing",reviewer_id="reviewer",
                                   executor_id="executor",budget_minor=10,idempotency_key="failure-fence")["id"]
        ctrl.start(self.conn,"t1",self.cycle)
        self.work=ac._create_work_item(self.conn,"t1",self.cycle,"",{"capability":"engineering",
                                      "instruction":"Synthetic evidence","requirement_ids":[]})
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def state(self):
        return dict(self.conn.execute("SELECT * FROM collaboration_work_items WHERE id=?",(self.work,)).fetchone())

    def test_expired_old_failure_cannot_block_reassigned_work(self):
        hard.register_worker(self.conn,"t1","new-worker",["engineering"])
        newer={}
        def stale_handler(task, workspace):
            self.conn.execute("UPDATE collaboration_leases SET expires_at='2000-01-01T00:00:00Z' WHERE work_item_id=? AND status='active'",(self.work,))
            self.conn.commit()
            hard.expire_leases(self.conn,"t1",self.cycle)
            newer.update(hard.acquire_lease(self.conn,"t1",self.cycle,self.work,"new-worker"))
            raise RuntimeError("old worker failed after reassignment")
        worker,_=cw.CollaborationWorker.register(self.conn,"t1","old-worker",["engineering"],{"engineering":stale_handler},max_attempts=1)
        out=worker.run_once(cycle_id=self.cycle)
        self.assertFalse(out["executed"])
        self.assertEqual(out["failure_cleanup"],{"changed":False,"status":"stale_lease"})
        self.assertEqual(self.state()["status"],"in_progress")
        self.assertEqual(self.state()["assigned_agent_id"],"new-worker")
        self.assertEqual(newer["fencing_token"],2)
        self.assertEqual(hard.validate_lease(self.conn,"t1",newer["lease_id"],newer["lease_token"],2,worker_id="new-worker")["work_item_id"],self.work)

    def test_emergency_cancelled_work_cannot_be_blocked_by_late_failure(self):
        def cancelled(task, workspace):
            hard.effective_emergency_stop(self.conn,"t1",self.cycle,actor="owner",reason="test")
            raise RuntimeError("old worker failed after cancel")
        worker,_=cw.CollaborationWorker.register(self.conn,"t1","worker",["engineering"],{"engineering":cancelled},max_attempts=1)
        out=worker.run_once(cycle_id=self.cycle)
        self.assertFalse(out["executed"])
        self.assertEqual(out["failure_cleanup"],{"changed":False,"status":"stale_lease"})
        self.assertEqual(self.state()["status"],"cancelled")
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["status"],"emergency_stopped")

    def test_wrong_fence_or_work_or_reservation_cannot_mutate_current_lease(self):
        hard.register_worker(self.conn,"t1","worker",["engineering"])
        dispatch=ctrl.dispatch_work(self.conn,"t1",self.cycle,"worker",budget_amount=3)
        lease=dispatch["lease"]; reservation=dispatch["budget_reservation"]
        stale=hard.fail_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],0,"worker",
                             work_item_id=self.work,max_attempts=1,reservation_id=reservation["id"])
        self.assertFalse(stale["changed"])
        wrong=hard.fail_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",
                             work_item_id="other",max_attempts=1,reservation_id=reservation["id"])
        self.assertFalse(wrong["changed"])
        with self.assertRaises(hard.HardeningError):
            hard.fail_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",
                           work_item_id=self.work,max_attempts=1,reservation_id="foreign")
        self.assertEqual(self.state()["status"],"in_progress")
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],3)
        good=hard.fail_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",
                             work_item_id=self.work,max_attempts=1,reservation_id=reservation["id"])
        self.assertTrue(good["changed"])
        self.assertEqual(self.state()["status"],"blocked")
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],0)
        again=hard.fail_work(self.conn,"t1",lease["lease_id"],lease["lease_token"],1,"worker",
                             work_item_id=self.work,max_attempts=1,reservation_id=reservation["id"])
        self.assertFalse(again["changed"])
        self.assertEqual(ac.get_cycle(self.conn,"t1",self.cycle)["spent_minor"],0)

    def test_current_failure_requeues_then_blocks_at_retry_limit(self):
        def fail(task,workspace):
            raise RuntimeError("synthetic failure")
        worker,_=cw.CollaborationWorker.register(self.conn,"t1","worker",["engineering"],{"engineering":fail},max_attempts=2)
        self.assertFalse(worker.run_once(cycle_id=self.cycle)["executed"])
        self.assertEqual(self.state()["status"],"queued")
        self.assertFalse(worker.run_once(cycle_id=self.cycle)["executed"])
        self.assertEqual(self.state()["status"],"blocked")
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_leases WHERE work_item_id=? AND status='active'",(self.work,)).fetchone()[0],0)

if __name__ == "__main__":
    unittest.main()
