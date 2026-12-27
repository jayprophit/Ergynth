"""Standalone construction/field-services business journey qualification."""
import os
import tempfile
import unittest

from business_journey import BusinessJourney, BusinessError


class BusinessJourneyTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "ledger.json")
        self.b = BusinessJourney(self.path)

    def tearDown(self):
        self.td.cleanup()

    def _approved(self):
        self.b.receive_enquiry("ENQ-1", "Acme Build", "ops@acme.test", "Repair roof", "email")
        self.b.qualify_and_quote("ENQ-1", "Q-1", [{"description": "Roof repair", "qty": 2, "unit_price": 150.0}])
        self.b.approve_quote("Q-1", "owner", True, "approved")

    def test_complete_journey_and_persistence(self):
        enq = self.b.receive_enquiry("ENQ-0", "Acme Build", "OPS@acme.test", "Inspect roof", "phone")
        self.assertEqual(enq["customer_id"], "CUST-0001")
        # duplicate customer contact reuses customer
        enq2 = self.b.receive_enquiry("ENQ-00", "Acme Ltd", "ops@acme.test", "Second", "web")
        self.assertEqual(enq2["customer_id"], "CUST-0001")
        q = self.b.qualify_and_quote("ENQ-1-x" if False else "ENQ-00", "Q-1", [
            {"description": "Roof repair", "qty": 2, "unit_price": 150.0}], tax_rate=0.2)
        self.assertEqual(q["subtotal"], 300.0)
        self.assertEqual(q["tax"], 60.0)
        self.assertEqual(q["total"], 360.0)
        # not approved -> no delivery/schedule
        with self.assertRaises(BusinessError):
            self.b.deliver_quote("Q-1", "email", "ops@acme.test")
        with self.assertRaises(BusinessError):
            self.b.schedule_job("Q-1", "JOB-1", "2026-12-30T09:00Z", "crew-a", "van-1", "12 High St")
        self.b.approve_quote("Q-1", "owner", True, "checked")
        d = self.b.deliver_quote("Q-1", "email", "ops@acme.test")
        self.assertTrue(d["controlled_test"])
        j = self.b.schedule_job("Q-1", "JOB-1", "2026-12-30T09:00Z", "crew-a", "van-1", "12 High St")
        self.assertEqual(j["status"], "scheduled")
        with self.assertRaises(BusinessError):
            self.b.invoice_job("JOB-1", "INV-1")
        self.b.complete_job("JOB-1", "photo evidence and signed sheet")
        inv = self.b.invoice_job("JOB-1", "INV-1", due_days=14)
        self.assertEqual(inv["amount"], 360.0)
        part = self.b.record_payment("INV-1", 160.0, "bank_transfer")
        self.assertEqual(part["balance"], 200.0)
        self.assertEqual(part["status"], "part_paid")
        with self.assertRaises(BusinessError):
            self.b.record_payment("INV-1", 500.0, "card")
        paid = self.b.record_payment("INV-1", 200.0, "card")
        self.assertEqual(paid["status"], "paid")
        fb = self.b.request_feedback("JOB-1", 5, "excellent")
        self.assertEqual(fb["score"], 5)
        report = self.b.report()
        self.assertEqual(report["financial"], {"total_invoiced": 360.0, "total_paid": 360.0, "outstanding": 0.0})
        self.assertEqual(report["average_feedback"], 5.0)
        self.assertGreaterEqual(report["audit_events"], 10)
        reopened = BusinessJourney(self.path)
        self.assertEqual(reopened.report()["counts"]["payments"], 2)
        self.assertEqual(reopened.data["quotes"]["Q-1"]["status"], "delivered")
        self.assertEqual(oct(os.stat(self.path).st_mode & 0o777), "0o600")

    def test_resource_conflict_and_validation_rejections(self):
        self._approved()
        self.b.deliver_quote("Q-1", "portal", "ops@acme.test")
        self.b.schedule_job("Q-1", "JOB-1", "2026-12-30T09:00Z", "crew-a", "van-1", "Site A")
        self.b.receive_enquiry("ENQ-2", "Other", "other@test", "Job 2", "web")
        self.b.qualify_and_quote("ENQ-2", "Q-2", [{"description": "Work", "qty": 1, "unit_price": 50}])
        self.b.approve_quote("Q-2", "owner", True)
        with self.assertRaises(BusinessError):
            self.b.schedule_job("Q-2", "JOB-2", "2026-12-30T09:00Z", "crew-a", "van-2", "Site B")
        with self.assertRaises(BusinessError):
            self.b.receive_enquiry("ENQ-2", "Dup", "dup@test", "dup")
        with self.assertRaises(BusinessError):
            self.b.request_feedback("JOB-1", 9)
        with self.assertRaises(BusinessError):
            self.b.approve_quote("Q-2", "", True)


if __name__ == "__main__":
    unittest.main()
