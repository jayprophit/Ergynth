"""Synthetic callback durability and exact attempt fencing; no external effects."""
from __future__ import annotations
import os
import tempfile
import threading
import unittest

from server import approvals as A, db


class TestApprovalDispatchFence(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.d = db.Database(os.path.join(self.temp.name, "ap.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.addCleanup(self.c.close)
        self.c.execute("INSERT INTO tenants(id,name) VALUES ('tn','Tenant')")
        self.c.commit()

    def approve(self):
        item = A.request(self.c, "tn", "engineering.review", {"fixture": True}, "requester")
        A.decide(self.c, "tn", item["id"], "reviewer", True)
        return item["id"]

    def external(self, conn, aid, key, cb):
        return A.execute_external(conn, "tn", aid, "engineering.review", {"fixture": True},
                                  "requester", "fixture-worker", key, cb)

    def test_caller_owned_transaction_refused_before_external_dispatch(self):
        aid = self.approve()
        calls = []
        self.c.execute("BEGIN IMMEDIATE")
        self.c.execute("UPDATE tenants SET name='Uncommitted' WHERE id='tn'")
        try:
            with self.assertRaises(A.ApprovalError):
                self.external(self.c, aid, "nested", lambda key: calls.append(key))
            self.assertTrue(self.c.in_transaction)
            self.assertEqual(calls, [])
            self.assertEqual(self.c.execute("SELECT count(*) FROM approval_executions").fetchone()[0], 0)
        finally:
            self.c.rollback()
        self.assertEqual(A.get(self.c, "tn", aid)["status"], "approved")
        self.assertEqual(self.c.execute("SELECT name FROM tenants WHERE id='tn'").fetchone()[0], "Tenant")

    def test_committed_intent_visible_to_independent_connection_before_dispatch(self):
        aid = self.approve()
        other = self.d.connect()
        self.addCleanup(other.close)
        def callback(key):
            row = other.execute("SELECT status,attempts,provider_idempotency_key FROM approval_executions").fetchone()
            self.assertEqual(tuple(row), ("running", 1, key))
            self.assertEqual(A.get(other,"tn",aid)["status"],"consumed")
            return {"synthetic": True}
        self.assertFalse(self.external(self.c,aid,"visible",callback)["duplicate"])

    def test_resume_nested_transaction_refused_without_changing_intent(self):
        aid = self.approve()
        def fail(_):
            raise RuntimeError("fixture failure")
        with self.assertRaises(A.ApprovalExecutionError) as cm:
            self.external(self.c,aid,"resume-nested",fail)
        eid=cm.exception.execution_id
        calls=[]
        self.c.execute("BEGIN IMMEDIATE")
        try:
            with self.assertRaises(A.ApprovalError):
                A.resume_execution(self.c,"tn",eid,lambda key:calls.append(key))
            self.assertTrue(self.c.in_transaction)
            self.assertEqual(calls,[])
            self.assertEqual((A.get_execution(self.c,"tn",eid)["status"],
                              A.get_execution(self.c,"tn",eid)["attempts"]),("failed_unknown",1))
        finally:self.c.rollback()

    def test_local_transactional_execution_still_supported(self):
        aid=self.approve()
        self.c.execute("BEGIN IMMEDIATE")
        try:
            result=A.execute_in_tx(self.c,"tn",aid,"engineering.review",{"fixture":True},
                                   "requester","fixture-worker","local",
                                   lambda conn,key:conn.execute("UPDATE tenants SET name='Local' WHERE id='tn'").rowcount)
            self.assertFalse(result["duplicate"])
            self.assertTrue(self.c.in_transaction)
        finally:self.c.rollback()
        self.assertEqual(A.get(self.c,"tn",aid)["status"],"approved")
        self.assertEqual(self.c.execute("SELECT name FROM tenants WHERE id='tn'").fetchone()[0],"Tenant")

    def test_callback_owned_transaction_cannot_be_committed_by_finalizer(self):
        aid=self.approve()
        other=self.d.connect();self.addCleanup(other.close)
        def callback(_):
            self.c.execute("BEGIN IMMEDIATE")
            self.c.execute("UPDATE tenants SET name='Callback-owned' WHERE id='tn'")
            return {"synthetic":True}
        try:
            with self.assertRaises(A.ApprovalExecutionError) as cm:
                self.external(self.c,aid,"callback-transaction",callback)
            self.assertTrue(self.c.in_transaction)
            self.assertEqual(A.get_execution(other,"tn",cm.exception.execution_id)["status"],"running")
            self.assertEqual(A.get(other,"tn",aid)["status"],"consumed")
        finally:self.c.rollback()
        self.assertEqual(other.execute("SELECT name FROM tenants WHERE id='tn'").fetchone()[0],"Tenant")

    def test_tampered_provider_key_cannot_dispatch_retry(self):
        aid=self.approve()
        def fail(_):raise RuntimeError("fixture failure")
        with self.assertRaises(A.ApprovalExecutionError) as cm:
            self.external(self.c,aid,"tampered-key",fail)
        eid=cm.exception.execution_id
        self.c.execute("UPDATE approval_executions SET provider_idempotency_key='unbound' WHERE id=?",(eid,))
        self.c.commit()
        calls=[]
        with self.assertRaises(A.ApprovalError):
            A.resume_execution(self.c,"tn",eid,lambda key:calls.append(key))
        with self.assertRaises(A.ApprovalError):
            self.external(self.c,aid,"tampered-key",lambda key:calls.append(key))
        self.assertEqual(calls,[])
        self.assertEqual((A.get_execution(self.c,"tn",eid)["status"],
                          A.get_execution(self.c,"tn",eid)["attempts"]),("failed_unknown",1))

    def test_stale_callback_does_not_overwrite_reissued_attempt(self):
        for mode in ("initial", "resume", "reexecute"):
            for stale_failure in (False, True):
                with self.subTest(mode=mode,stale_failure=stale_failure):
                    aid=self.approve(); idem="race-%s-%d"%(mode,stale_failure)
                    if mode != "initial":
                        def fail(_):raise RuntimeError("fixture first failure")
                        with self.assertRaises(A.ApprovalExecutionError) as cm:
                            self.external(self.c,aid,idem,fail)
                        eid=cm.exception.execution_id
                    else:eid=None
                    entered_a=threading.Event();entered_b=threading.Event()
                    release_a=threading.Event();release_b=threading.Event()
                    outcomes={};errors={}
                    def callback_a(key):
                        entered_a.set()
                        if not release_a.wait(5):raise RuntimeError("fixture timed out")
                        if stale_failure:raise RuntimeError("stale fixture error")
                        return {"value":"stale"}
                    def callback_b(key):
                        entered_b.set()
                        if not release_b.wait(5):raise RuntimeError("fixture timed out")
                        return {"value":"replacement"}
                    def run(label,callback,eid_arg):
                        conn=self.d.connect()
                        try:
                            outcomes[label]=(A.resume_execution(conn,"tn",eid_arg,callback) if eid_arg
                                             else self.external(conn,aid,idem,callback))
                        except Exception as exc:errors[label]=exc
                        finally:conn.close()
                    ta=threading.Thread(target=run,args=("a",callback_a,eid if mode=="resume" else None))
                    tb=None;ta.start()
                    try:
                        self.assertTrue(entered_a.wait(3))
                        row=self.c.execute("SELECT * FROM approval_executions WHERE idempotency_key=?",(idem,)).fetchone()
                        eid=row["id"]; attempts=row["attempts"]
                        self.c.execute("UPDATE approval_executions SET updated_at='2000-01-01T00:00:00.000000Z' WHERE id=?",(eid,));self.c.commit()
                        self.assertIn(eid,A.reconcile_executions(self.c,older_than_seconds=1,tenant_id="tn")["execution_ids"])
                        tb=threading.Thread(target=run,args=("b",callback_b,eid));tb.start()
                        self.assertTrue(entered_b.wait(3))
                        release_a.set();ta.join(3);self.assertFalse(ta.is_alive())
                        self.assertIsInstance(errors.get("a"),A.ApprovalExecutionError)
                        self.assertNotIn("a",outcomes)
                        row=A.get_execution(self.c,"tn",eid)
                        self.assertEqual((row["status"],row["attempts"]),("running",attempts+1))
                    finally:
                        release_a.set();release_b.set();ta.join(5)
                        if tb is not None:tb.join(5)
                    self.assertNotIn("b",errors)
                    self.assertEqual(A.get_execution(self.c,"tn",eid)["result"],{"value":"replacement"})


if __name__=="__main__":unittest.main()
