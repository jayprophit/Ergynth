"""Security verification for the new approval, budget, Hive identity and
circuit-breaker mechanisms (Workstream L)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, approvals as A, auth, db, finance, hive, integration as I


class TestWave2Security(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "sec.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')")
        self.c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES ('tn_a', 100000, 10)")
        self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_hive_key_rotation_preserves_old_proofs_and_hides_secrets(self):
        h = hive.identity(self.c, "tn_a")
        hid = h["hive_id"]
        p1 = hive.identity_proof(self.c, hid, "n1")
        self.assertEqual(p1["key_id"], "k1")
        self.assertTrue(hive.verify_identity_proof(self.c, hid, "n1", p1["signature"]))
        rot = hive.rotate_key(self.c, hid, "owner")
        self.assertEqual(rot["key_id"], "k2")
        self.assertNotIn("secret", rot)
        p2 = hive.identity_proof(self.c, hid, "n1")
        self.assertEqual(p2["key_id"], "k2")
        self.assertNotEqual(p1["signature"], p2["signature"])
        # old proofs verify only with their key id after rotation
        self.assertFalse(hive.verify_identity_proof(self.c, hid, "n1", p1["signature"]))
        self.assertTrue(hive.verify_identity_proof(self.c, hid, "n1", p1["signature"], key_id="k1"))
        self.assertTrue(hive.verify_identity_proof(self.c, hid, "n1", p2["signature"]))
        # secrets never returned in proof/status/rotation
        secret = self.c.execute("SELECT secret FROM hive_keys WHERE hive_id=? AND key_id='k2'", (hid,)).fetchone()[0]
        blob = json.dumps([p1, p2, rot, hive.status(self.c, hid)])
        self.assertNotIn(secret, blob)
        self.assertEqual(hive.status(self.c, hid)["key_ids"], ["k1", "k2"])

    def test_expired_approval_decision_persists_expired_status(self):
        a = A.request(self.c, "tn_a", "crm.update", {"id": 1}, "user-1", ttl_seconds=60)
        late = A._now() + A.timedelta(seconds=120)
        with mock.patch.object(A, "_now", return_value=late):
            with self.assertRaises(A.ApprovalError):
                A.decide(self.c, "tn_a", a["id"], "user-2", True)
        # committed even though decide raised
        self.assertEqual(self.c.execute("SELECT status FROM approvals WHERE id=?", (a["id"],)).fetchone()[0], "expired")

    def test_api_identity_impersonation_is_blocked(self):
        api = api_mod.Api(self.d, auth_limit=1000)
        st, p = api.handle("POST", "/api/v1/auth/register",
                           {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok, user = p["data"]["token"], p["data"]["user"]
        st, e = api.handle("POST", "/api/v1/approvals",
                           {"action": "crm.update", "payload": {"id": 1}, "requester": "someone-else"}, tok, "t")
        self.assertEqual(st, 403)
        st, created = api.handle("POST", "/api/v1/approvals",
                                 {"action": "payment.create", "payload": {"amount": 1}}, tok, "t")
        self.assertEqual(st, 201)
        aid = created["data"]["id"]
        st, e = api.handle("POST", "/api/v1/approvals/%s/decide" % aid,
                           {"approve": True, "approver": "user-2"}, tok, "t")
        self.assertEqual(st, 403)
        st, e = api.handle("POST", "/api/v1/approvals/delegations",
                           {"delegate": "user-2", "delegator": "someone-else"}, tok, "t")
        self.assertEqual(st, 403)
        # requester field on journal execution also cannot be spoofed
        conn = self.d.connect()
        user2 = "user-2"
        conn.execute("INSERT INTO users (id, tenant_id, email, password_hash, role) VALUES (?, ?, 'u2@example.com', ?, 'admin')",
                     (user2, user["tenant_id"], auth.hash_password("correct horse battery")))
        tok2 = auth.new_session(conn, user2)
        conn.commit(); conn.close()
        api.handle("POST", "/api/v1/accounts", {"code": "1000", "name": "Cash", "kind": "asset"}, tok, "t")
        api.handle("POST", "/api/v1/accounts", {"code": "4000", "name": "Rev", "kind": "income"}, tok, "t")
        payload = {"memo": "sale", "lines": [{"account": "1000", "debit_cents": 10},
                                             {"account": "4000", "credit_cents": 10}], "currency": "USD"}
        st, ap = api.handle("POST", "/api/v1/approvals",
                            {"action": "finance.journal.post", "payload": payload}, tok, "t")
        st, _ = api.handle("POST", "/api/v1/approvals/%s/decide" % ap["data"]["id"],
                           {"approve": True}, tok2, "t")
        self.assertEqual(st, 200)
        st, e = api.handle("POST", "/api/v1/journal",
                           dict(payload, approval_id=ap["data"]["id"], idempotency_key="spoof", requester="someone"), tok, "t")
        self.assertEqual(st, 403)

    def test_cross_tenant_approval_consumption_still_denied(self):
        a = A.request(self.c, "tn_a", "payment.create", {"amount": 1}, "user-1")
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        with self.assertRaises(A.ApprovalError):
            A.consume(self.c, "tn_b", a["id"], "payment.create", {"amount": 1}, "user-1", "exec")

    def test_delegation_cannot_escalate_risk_or_action(self):
        dl = A.delegate_authority(self.c, "tn_a", "owner", "delegate-1", action_prefix="crm.",
                                  max_risk="low", ttl_seconds=600)
        p = A.request(self.c, "tn_a", "payment.create", {"amount": 1}, "user-1")
        with self.assertRaises(A.ApprovalError):
            A.decide(self.c, "tn_a", p["id"], "delegate-1", True, delegation=dl["id"])
        p2 = A.request(self.c, "tn_a", "crm.update", {"id": 1}, "user-1")
        self.assertEqual(A.decide(self.c, "tn_a", p2["id"], "delegate-1", True, delegation=dl["id"])["status"], "approved")

    def test_circuit_breaker_under_concurrent_failures(self):
        b = I.CircuitBreaker(failure_threshold=5, recovery_seconds=10, clock=lambda: 0.0)
        barrier = threading.Barrier(10)
        def worker():
            barrier.wait()
            for _ in range(10):
                b.record_failure()
        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads: t.start()
        for t in threads: t.join()
        self.assertEqual(b.failures, 100)
        self.assertEqual(b.state(), "open")
        self.assertFalse(b.allow())
        b.record_success()
        self.assertEqual(b.state(), "closed")
        self.assertTrue(b.allow())


if __name__ == "__main__":
    unittest.main()
