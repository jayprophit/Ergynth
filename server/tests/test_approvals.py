"""Approval centre: risk, separation of duties, expiry, revocation, payload binding."""
from __future__ import annotations
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import approvals as A, db


class TestApprovals(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "ap.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); self.c.commit()
    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_risk_classification(self):
        self.assertEqual(A.classify("payment.create"), "high")
        self.assertEqual(A.classify("crm.update"), "low")
        a = A.request(self.c, "tn_a", "payment.create", {"amount": 10}, "user-1")
        self.assertEqual((a["risk"], a["status"]), ("high", "pending"))

    def test_separation_of_duties_and_payload_binding(self):
        payload = {"amount": 250, "to": "supplier-1"}
        a = A.request(self.c, "tn_a", "payment.create", payload, "user-1")
        with self.assertRaises(A.ApprovalError):      # high risk: requester cannot self-approve
            A.decide(self.c, "tn_a", a["id"], "user-1", True)
        out = A.decide(self.c, "tn_a", a["id"], "user-2", True)
        self.assertEqual(out["status"], "approved")
        self.assertTrue(A.check(self.c, "tn_a", a["id"], "payment.create", payload))
        self.assertFalse(A.check(self.c, "tn_a", a["id"], "payment.create", {"amount": 9999}))  # altered payload
        self.assertFalse(A.check(self.c, "tn_a", a["id"], "delete.account", payload))            # other action
        self.assertFalse(A.check(self.c, "tn_b", a["id"], "payment.create", payload))            # other tenant
        with self.assertRaises(A.ApprovalError):      # terminal decisions cannot be flipped
            A.decide(self.c, "tn_a", a["id"], "user-3", False)
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["approver"], "user-2")

    def test_low_risk_and_rejection_and_delegation(self):
        a = A.request(self.c, "tn_a", "crm.update", {"id": 5}, "user-1")
        r = A.decide(self.c, "tn_a", a["id"], "user-1", True, delegation="standing-owner-authorisation")
        self.assertEqual(r["status"], "approved")
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["delegation"], "standing-owner-authorisation")
        b = A.request(self.c, "tn_a", "payment.create", {"amount": 1}, "user-1")
        self.assertEqual(A.decide(self.c, "tn_a", b["id"], "user-2", False, reason="over budget")["status"], "rejected")
        self.assertFalse(A.check(self.c, "tn_a", b["id"], "payment.create", {"amount": 1}))

    def test_expiry_and_revocation(self):
        a = A.request(self.c, "tn_a", "publish.post", {"post": 1}, "user-1")
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        self.assertTrue(A.check(self.c, "tn_a", a["id"], "publish.post", {"post": 1}))
        A.revoke(self.c, "tn_a", a["id"], "user-2", reason="mistake")
        self.assertFalse(A.check(self.c, "tn_a", a["id"], "publish.post", {"post": 1}))
        with self.assertRaises(A.ApprovalError): A.revoke(self.c, "tn_a", a["id"], "user-2")
        b = A.request(self.c, "tn_a", "crm.update", {"id": 1}, "user-1", ttl_seconds=60)
        late = A._now() + A.timedelta(seconds=120)
        with mock.patch.object(A, "_now", return_value=late):
            self.assertEqual(A.get(self.c, "tn_a", b["id"])["status"], "expired")
            with self.assertRaises(A.ApprovalError): A.decide(self.c, "tn_a", b["id"], "user-2", True)

    def test_pending_queue_is_tenant_scoped(self):
        A.request(self.c, "tn_a", "crm.update", {"id": 1}, "user-1")
        A.request(self.c, "tn_b", "crm.update", {"id": 2}, "user-9")
        self.assertEqual(len(A.list_pending(self.c, "tn_a")), 1)
        self.assertEqual(A.list_pending(self.c, "tn_b")[0]["requester"], "user-9")

    def test_invalid_inputs(self):
        for args in (("", {}, "u"), ("x" * 121, {}, "u"), ("crm.update", {}, "")):
            with self.assertRaises(A.ApprovalError): A.request(self.c, "tn_a", *args)
        with self.assertRaises(A.ApprovalError): A.request(self.c, "tn_a", "crm.update", {}, "u", ttl_seconds=10)
        with self.assertRaises(A.ApprovalError): A.decide(self.c, "tn_a", "ap_missing", "u2", True)


if __name__ == "__main__":
    unittest.main()
