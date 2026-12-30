"""Exact selected work/lease/capability regression qualification (offline)."""
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from server import ai_collaboration as ac, collaboration_controller as ctrl
from server import collaboration_hardening as hard, collaboration_worker as cw, db


class DispatchBindingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "binding.db")
        self.c = db.Database(self.path)
        self.c.migrate()
        self.conn = self.c.connect()
        self.conn.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')")
        self.conn.commit()
        ac.register_protocol(self.conn, "Improved Development Loop", "1.0", ac.STAGES)
        self.cycle = ac.create_cycle(self.conn, "t1", "Offline dispatch binding",
                                     reviewer_id="reviewer", executor_id="executor",
                                     idempotency_key="dispatch-binding")["id"]
        ctrl.start(self.conn, "t1", self.cycle)
        self.old = self.seed("research", "older research", "2020-01-01T00:00:00Z")
        self.new = self.seed("engineering", "selected engineering", "2020-01-02T00:00:00Z")
        self.seen = []

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def seed(self, cap, instruction, created):
        wid = ac._create_work_item(self.conn, "t1", self.cycle, "",
                                   {"capability":cap, "instruction":instruction, "requirement_ids":[instruction]})
        self.conn.execute("UPDATE collaboration_work_items SET created_at=? WHERE id=?", (created,wid))
        self.conn.commit()
        return wid

    def handler(self, task, workspace):
        self.seen.append(task)
        Path(workspace, "evidence.json").write_text(json.dumps(task))
        return {"evidence_reference":"evidence.json"}

    def state(self, wid):
        return self.conn.execute("SELECT status FROM collaboration_work_items WHERE id=?", (wid,)).fetchone()[0]

    def test_worker_executes_and_completes_only_its_selected_work_item(self):
        worker, _ = cw.CollaborationWorker.register(self.conn,"t1","engineer",["engineering"],{"engineering":self.handler})
        out = worker.run_once(cycle_id=self.cycle)
        self.assertTrue(out["executed"])
        self.assertEqual(self.seen[0]["work_item_id"], self.new)
        self.assertEqual(self.seen[0]["instruction"], "selected engineering")
        self.assertEqual(out["work_item_id"], self.new)
        self.assertEqual(out["completion"]["completion"]["work_item_id"], self.new)
        self.assertEqual(self.state(self.old), "queued")
        self.assertEqual(self.state(self.new), "completed")
        lease = self.conn.execute("SELECT work_item_id FROM collaboration_leases WHERE id=?", (out["lease_id"],)).fetchone()
        self.assertEqual(lease[0], self.new)
        proof = json.loads(Path(self.tmp.name, out["evidence_reference"]).read_text())
        self.assertEqual(proof["work_item_id"], lease[0])
        review = next(x for x in ctrl.pending_outbox(self.conn,"t1",self.cycle) if x["event_type"]=="review_requested")
        self.assertEqual(review["payload"]["work_item_id"], self.new)

    def test_controller_defaults_to_registered_capability_and_low_level_denies_other(self):
        hard.register_worker(self.conn,"t1","engineer",["engineering"])
        with self.assertRaises(hard.HardeningError):
            hard.acquire_lease(self.conn,"t1",self.cycle,self.old,"engineer")
        self.assertEqual(self.state(self.old),"queued")
        result = ctrl.dispatch_work(self.conn,"t1",self.cycle,"engineer")
        self.assertTrue(result["dispatched"])
        self.assertEqual(result["work_item_id"],self.new)

    def test_two_real_sqlite_connections_cannot_claim_same_work(self):
        hard.register_worker(self.conn,"t1","first",["engineering"])
        hard.register_worker(self.conn,"t1","second",["engineering"])
        barrier=threading.Barrier(2)
        results=[]
        def claim(name):
            connection=self.c.connect()
            try:
                barrier.wait(timeout=5)
                try:
                    results.append(("claimed",hard.acquire_lease(connection,"t1",self.cycle,self.new,name)))
                except hard.HardeningError:
                    results.append(("rejected",name))
            finally:
                connection.close()
        threads=[threading.Thread(target=claim,args=(name,)) for name in ("first","second")]
        for thread in threads: thread.start()
        for thread in threads: thread.join(timeout=10)
        self.assertFalse(any(thread.is_alive() for thread in threads))
        self.assertEqual(sorted(result[0] for result in results),["claimed","rejected"])
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM collaboration_leases WHERE work_item_id=? AND status='active'",(self.new,)).fetchone()[0],1)
        self.assertEqual(self.state(self.new),"in_progress")

    def test_constructor_cannot_claim_capability_not_registered(self):
        reg=hard.register_worker(self.conn,"t1","researcher",["research"])
        with self.assertRaises(cw.WorkerError):
            cw.CollaborationWorker(self.conn,"t1","researcher",reg["token"],["engineering"],{"engineering":self.handler})

    def test_selected_item_acquired_by_another_worker_never_falls_back(self):
        fallback=self.seed("engineering","another engineering","2020-01-03T00:00:00Z")
        worker,_=cw.CollaborationWorker.register(self.conn,"t1","engineer",["engineering"],{"engineering":self.handler})
        hard.register_worker(self.conn,"t1","competitor",["engineering"])
        original=ctrl.dispatch_work

        def interleave(conn, tenant, cycle, worker_id, **kwargs):
            hard.acquire_lease(conn,tenant,cycle,self.new,"competitor")
            return original(conn,tenant,cycle,worker_id,**kwargs)

        with patch.object(ctrl,"dispatch_work",side_effect=interleave):
            out=worker.run_once(cycle_id=self.cycle)
        self.assertFalse(out["executed"])
        self.assertEqual(self.seen,[])
        self.assertEqual(self.state(self.old),"queued")
        self.assertEqual(self.state(self.new),"in_progress")
        self.assertEqual(self.state(fallback),"queued")


if __name__ == "__main__":
    unittest.main()
