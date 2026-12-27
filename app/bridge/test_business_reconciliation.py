import json, os, tempfile, unittest
from business_journey import BusinessJourney

class BusinessReconciliationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "ledger.json")
        self.b = BusinessJourney(self.path)
        self.b.receive_enquiry("E1","Acme","a@test","Work","web")
        self.b.qualify_and_quote("E1","Q1",[{"description":"Work","qty":1,"unit_price":100.0}])
        self.b.approve_quote("Q1","owner",True)
        self.b.deliver_quote("Q1","portal","a@test")
        self.b.schedule_job("Q1","J1","2027-01-01T09:00Z","crew","van","site")
        self.b.complete_job("J1","signed")
        self.b.invoice_job("J1","I1")
        self.b.record_payment("I1",120.0,"card")
    def tearDown(self): self.td.cleanup()
    def test_clean_ledger_reconciles(self):
        r = self.b.reconcile(); self.assertTrue(r["ok"], r); self.assertEqual(r["totals"]["invoiced"],120.0)
        self.assertEqual(r["counts"]["payments"],1)
    def test_duplicate_sale_and_paid_mismatch_detected(self):
        self.b.data["accounting"].append(dict(self.b.data["accounting"][0]))
        self.b.data["invoices"]["I1"]["paid"] = 100.0
        self.b._save()
        r = BusinessJourney(self.path).reconcile(); self.assertFalse(r["ok"])
        kinds = {i["type"] for i in r["issues"]}
        self.assertIn("duplicate_sale_entry", kinds); self.assertIn("invoice_paid_mismatch", kinds)
if __name__ == "__main__": unittest.main()
