"""Local synthetic approval boundaries: binding, expiry, delegation and transaction."""
from __future__ import annotations

import os
import tempfile
import unittest
from unittest import mock

from server import approvals as A, db


class TestApprovalBindingStrict(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.database = db.Database(os.path.join(self.temp.name, "approval.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.addCleanup(self.conn.close)
        self.conn.execute("INSERT INTO tenants(id,name) VALUES ('tn','Tenant')")
        self.conn.commit()

    def approved(self, payload=None, *, action="engineering.review", ttl_seconds=60):
        payload = {"file": "example.txt"} if payload is None else payload
        item = A.request(self.conn, "tn", action, payload, "requester", ttl_seconds=ttl_seconds)
        A.decide(self.conn, "tn", item["id"], "reviewer", True)
        return item["id"], payload

    def test_approved_expiry_is_not_eligible(self):
        aid, payload = self.approved()
        with mock.patch.object(A, "_now", return_value=A._now() + A.timedelta(seconds=61)):
            self.assertFalse(A.check(self.conn, "tn", aid, "engineering.review", payload))
            self.assertEqual(A.get(self.conn, "tn", aid)["status"], "expired")
            with self.assertRaises(A.ApprovalError):
                A.consume(self.conn, "tn", aid, "engineering.review", payload, "requester")

    def test_malformed_action_and_payload_fail_closed(self):
        aid, payload = self.approved()
        for action, body in ((None, payload), (123, payload), ("engineering.review", {"x": object()})):
            self.assertFalse(A.check(self.conn, "tn", aid, action, body))

    def test_reject_non_json_payloads_at_request(self):
        for payload in ({"v": float("nan")}, {"v": float("inf")}, {3: "integer key"},
                        {"nested": [{None: 1}]}, {"tuple": (1, 2)}):
            with self.subTest(payload=repr(payload)), self.assertRaises(A.ApprovalError):
                A.request(self.conn, "tn", "engineering.review", payload, "requester")
        self.assertEqual(self.conn.execute("SELECT count(*) FROM approvals").fetchone()[0], 0)

    def test_truthy_decision_cannot_approve(self):
        aid = A.request(self.conn, "tn", "engineering.review", {}, "requester")["id"]
        for decision in ("false", 1, None):
            with self.subTest(decision=decision), self.assertRaises(A.ApprovalError):
                A.decide(self.conn, "tn", aid, "reviewer", decision)
        self.assertEqual(A.get(self.conn, "tn", aid)["status"], "pending")

    def test_corrupt_or_placeholder_payload_is_ineligible_and_cannot_consume(self):
        for invalid in ("{}", "broken-json", '{"file":"example.txt","file":"example.txt"}', '{"file":"other.txt"}'):
            with self.subTest(invalid=invalid):
                aid, payload = self.approved()
                self.conn.execute("UPDATE approvals SET payload_json=? WHERE id=?", (invalid, aid))
                self.conn.commit()
                self.assertFalse(A.check(self.conn, "tn", aid, "engineering.review", payload))
                with self.assertRaises(A.ApprovalError):
                    A.consume(self.conn, "tn", aid, "engineering.review", payload, "requester")
                self.assertEqual(self.conn.execute("SELECT status FROM approvals WHERE id=?", (aid,)).fetchone()[0],
                                 "approved")

    def test_pending_tamper_is_rejected_at_decision(self):
        item = A.request(self.conn, "tn", "engineering.review", {"file": "first.txt"}, "requester")
        self.conn.execute("UPDATE approvals SET payload_json='{}' WHERE id=?", (item["id"],))
        self.conn.commit()
        with self.assertRaises(A.ApprovalError):
            A.decide(self.conn, "tn", item["id"], "reviewer", True)
        self.assertEqual(A.get(self.conn, "tn", item["id"])["status"], "pending")

    def test_revoked_and_expired_grants_cannot_authorise_consumption(self):
        action = "engineering.publish-preview"
        for mode in ("revoked", "expired"):
            with self.subTest(mode=mode):
                grant = A.delegate_authority(self.conn, "tn", "owner", "delegate",
                                             action_prefix="engineering.", max_risk="high", ttl_seconds=60)
                aid = A.request(self.conn, "tn", action, {}, "requester", ttl_seconds=600)["id"]
                A.decide(self.conn, "tn", aid, "delegate", True, delegation=grant["id"])
                self.assertTrue(A.check(self.conn, "tn", aid, action, {}))
                if mode == "revoked":
                    A.revoke_delegation(self.conn, "tn", grant["id"], "owner")
                else:
                    self.conn.execute("UPDATE approval_delegations SET expires_at='2000-01-01T00:00:00.000000Z' WHERE id=?",
                                      (grant["id"],))
                    self.conn.commit()
                self.assertFalse(A.check(self.conn, "tn", aid, action, {}))
                with self.assertRaises(A.ApprovalError):
                    A.consume(self.conn, "tn", aid, action, {}, "requester")

    def test_corrupted_decision_authority_fails_closed(self):
        action = "engineering.publish-preview"
        for field, value in (("risk", "low"), ("approver", None), ("approver", "requester")):
            aid, payload = self.approved(action=action)
            self.conn.execute("UPDATE approvals SET " + field + "=? WHERE id=?", (value, aid))
            self.conn.commit()
            self.assertFalse(A.check(self.conn, "tn", aid, action, payload))
            with self.assertRaises(A.ApprovalError):
                A.consume(self.conn, "tn", aid, action, payload, "requester")

    def test_expiring_read_does_not_commit_caller_transaction(self):
        aid = A.request(self.conn, "tn", "engineering.review", {}, "requester", ttl_seconds=60)["id"]
        self.conn.execute("BEGIN IMMEDIATE")
        self.conn.execute("UPDATE tenants SET name='Uncommitted' WHERE id='tn'")
        with mock.patch.object(A, "_now", return_value=A._now() + A.timedelta(seconds=61)):
            self.assertEqual(A.get(self.conn, "tn", aid)["status"], "expired")
        self.assertTrue(self.conn.in_transaction)
        self.conn.rollback()
        self.assertEqual(self.conn.execute("SELECT name FROM tenants WHERE id='tn'").fetchone()[0], "Tenant")
        self.assertEqual(self.conn.execute("SELECT status FROM approvals WHERE id=?", (aid,)).fetchone()[0], "pending")


if __name__ == "__main__":
    unittest.main()
