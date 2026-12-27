"""Ergynth bridge production integration tests for the business journey."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

import business_api as biz
import server
from test_http import FakeHandler


class BusinessIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.td.name, "business_journey.json")
        self.idem = os.path.join(self.td.name, "idempotency.json")
        self.audit_log = os.path.join(self.td.name, "bridge-audit.log")
        self.env = mock.patch.dict(os.environ, {"BRIDGE_BUSINESS_STORE": self.store})
        self.env.start()
        self.patches = [
            mock.patch.object(server, "IDEM_FILE", self.idem),
            mock.patch.object(server, "AUDIT", self.audit_log),
            mock.patch.object(server, "TOKEN", ""),
        ]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        self.env.stop()
        self.td.cleanup()

    def post(self, body, path="/api/business/action", headers=None):
        h = FakeHandler(method="POST", path=path,
                        body=json.dumps(body).encode(),
                        headers=headers or {"Origin": "http://localhost"})
        h.do_POST()
        return h.status, h.payload()

    def test_full_business_journey_through_bridge_routes(self):
        status, p = self.post({"action": "receive_enquiry", "enquiry_id": "ENQ-1",
            "customer_name": "Acme Build", "contact": "ops@acme.test",
            "description": "Repair roof", "channel": "email", "idempotency_key": "enq-1"})
        self.assertEqual((status, p["ok"]), (200, True))
        status, p = self.post({"action": "qualify_and_quote", "enquiry_id": "ENQ-1", "quote_id": "Q-1",
            "line_items": [{"description": "Roof repair", "qty": 2, "unit_price": 150.0}]})
        self.assertEqual((status, p["ok"], p["data"]["total"]), (200, True, 360.0))
        status, p = self.post({"action": "approve_quote", "quote_id": "Q-1", "approver": "owner"})
        self.assertEqual((status, p["ok"], p.get("gate")), (200, False, "businessConfirm"))
        status, p = self.post({"action": "approve_quote", "quote_id": "Q-1", "approver": "owner",
                               "confirm": True, "idempotency_key": "approve-Q-1"})
        self.assertEqual((status, p["ok"], p["data"]["status"]), (200, True, "approved"))
        # exact retry is suppressed by the existing bridge idempotency store
        status, p2 = self.post({"action": "approve_quote", "quote_id": "Q-1", "approver": "owner",
                                "confirm": True, "idempotency_key": "approve-Q-1"})
        self.assertTrue(p2["ok"])
        self.assertTrue(p2.get("duplicate"))
        status, p = self.post({"action": "deliver_quote", "quote_id": "Q-1", "channel": "email",
                               "recipient": "ops@acme.test", "confirm": True})
        self.assertEqual((status, p["ok"], p["data"]["controlled_test"]), (200, True, True))
        status, p = self.post({"action": "schedule_job", "quote_id": "Q-1", "job_id": "JOB-1",
            "start": "2026-12-30T09:00Z", "crew": "crew-a", "equipment": "van-1", "location": "12 High St"})
        self.assertEqual((status, p["ok"], p["data"]["status"]), (200, True, "scheduled"))
        status, p = self.post({"action": "complete_job", "job_id": "JOB-1", "evidence_notes": "signed sheet"})
        self.assertEqual((status, p["ok"], p["data"]["status"]), (200, True, "completed"))
        status, p = self.post({"action": "invoice_job", "job_id": "JOB-1", "invoice_id": "INV-1",
                               "confirm": True})
        self.assertEqual((status, p["ok"], p["data"]["amount"]), (200, True, 360.0))
        status, p = self.post({"action": "record_payment", "invoice_id": "INV-1", "amount": 360.0,
                               "method": "bank_transfer", "confirm": True})
        self.assertEqual((status, p["ok"], p["data"]["status"]), (200, True, "paid"))
        status, p = self.post({"action": "request_feedback", "job_id": "JOB-1", "score": 5, "comment": "good"})
        self.assertTrue(p["ok"])
        status, p = self.post({"action": "report"}, path="/api/business/report")
        self.assertEqual((status, p["ok"]), (200, True))
        self.assertEqual(p["data"]["financial"], {"total_invoiced": 360.0, "total_paid": 360.0, "outstanding": 0.0})
        self.assertEqual(p["data"]["counts"]["payments"], 1)
        self.assertEqual(p["data"]["average_feedback"], 5.0)
        self.assertTrue(os.path.exists(self.store))
        self.assertEqual(oct(os.stat(self.store).st_mode & 0o777), "0o600")
        self.assertTrue(os.path.exists(self.audit_log))

    def test_failed_operation_is_not_cached_and_duplicate_id_is_rejected(self):
        body = {"action": "deliver_quote", "quote_id": "missing", "channel": "email",
                "recipient": "x@y.test", "confirm": True, "idempotency_key": "bad-1"}
        _, p = self.post(body)
        self.assertFalse(p["ok"])
        self.assertFalse(os.path.exists(self.idem) and "bad-1" in open(self.idem).read())
        base = {"action": "receive_enquiry", "enquiry_id": "ENQ-D", "customer_name": "A",
                "contact": "a@test", "description": "x", "channel": "web"}
        _, p1 = self.post(base)
        self.assertTrue(p1["ok"])
        _, p2 = self.post(base)
        self.assertFalse(p2["ok"])
        self.assertEqual(p2["error"], "business_validation")

    def test_security_origin_and_token_are_enforced(self):
        body = {"action": "report"}
        status, p = self.post(body, headers={"Origin": "https://evil.example"})
        self.assertEqual(status, 403)
        self.assertFalse(p["ok"])
        old = server.TOKEN
        server.TOKEN = "bridge-test-token"
        try:
            status, p = self.post(body, headers={"Origin": "http://localhost"})
            self.assertEqual(status, 401)
            status, p = self.post(body, headers={"Origin": "http://localhost",
                                                 "X-Bridge-Token": "bridge-test-token"})
            self.assertEqual((status, p["ok"]), (200, True))
        finally:
            server.TOKEN = old

    def test_concurrent_actions_are_serialized_and_persist_valid_state(self):
        def create(i):
            return biz.action({"action": "receive_enquiry", "enquiry_id": f"ENQ-C{i}",
                               "customer_name": f"C{i}", "contact": f"c{i}@test",
                               "description": "job", "channel": "api"})
        with ThreadPoolExecutor(max_workers=8) as ex:
            results = list(ex.map(create, range(16)))
        self.assertTrue(all(r["ok"] for r in results))
        dup = biz.action({"action": "receive_enquiry", "enquiry_id": "ENQ-C0",
                          "customer_name": "C0", "contact": "c0@test",
                          "description": "job", "channel": "api"})
        self.assertFalse(dup["ok"])
        with open(self.store, encoding="utf-8") as fh:
            saved = json.load(fh)
        self.assertEqual(len(saved["enquiries"]), 16)
        self.assertEqual(len(saved["customers"]), 16)
        # capability forwarding uses the same allowlisted route
        out = server.capability({"target": "business", "payload": {"action": "report"}})
        self.assertTrue(out["ok"])
        self.assertEqual(out["data"]["counts"]["enquiries"], 16)


if __name__ == "__main__":
    unittest.main()
