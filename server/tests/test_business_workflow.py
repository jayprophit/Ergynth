"""WP-055 first autonomous business journey qualification (synthetic, standalone)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, approvals, auth, business_workflow as B, db, finance


class TestBusinessWorkflow(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "biz.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','Acme')")
        self.c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES ('tn_a', 100000, 10)")
        self.c.commit()
        self.biz = B.create_business(self.c, "tn_a", "Atlas Research Studio", "Research and digital reporting", actor="owner-1")
        self.bid = self.biz["business_id"]

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _project(self, key="brief-1", brief="Assess aluminium for lightweight sustainable packaging", amount=25000):
        return B.create_project(self.c, "tn_a", self.bid, "Synthetic Customer Ltd", brief,
                                amount_cents=amount, idempotency_key=key, actor="owner-1")

    def _through_quote(self):
        p = self._project()
        pid = p["project_id"]
        r = B.run_research(self.c, "tn_a", self.bid, pid, actor="owner-1")
        a = B.produce_deliverable(self.c, "tn_a", self.bid, pid, actor="owner-1")
        v = B.verify_deliverable(self.c, "tn_a", self.bid, pid, actor="owner-1")
        q = B.create_quotation(self.c, "tn_a", self.bid, pid, actor="owner-1")
        return pid, r, a, v, q

    def test_complete_synthetic_business_journey(self):
        self.assertEqual(len(self.biz["departments"]), 4)
        self.assertEqual({a["role"] for a in self.biz["agents"]}, {"researcher", "analyst", "verifier", "finance"})
        pid, research, analysis, verify, quote = self._through_quote()
        # research used genuine canonical MAT data (Aluminium record) and kept provenance
        self.assertIn("MAT:0013", [r["mat_id"] for r in research["content"]["matched_records"]])
        self.assertTrue(research["evidence"]["record_receipts"][0]["record_digest"].startswith("sha256:"))
        self.assertTrue(analysis["evidence_digest"].startswith("sha256:"))
        self.assertTrue(verify["verified"] and verify["independent_of_producer"])
        self.assertEqual(quote["content"]["amount_cents"], 25000)
        self.assertTrue(quote["content"]["synthetic"])
        # invoice approval required; requester cannot self-approve high-risk invoice
        ap = B.request_invoice_approval(self.c, "tn_a", self.bid, pid, requester="user-1")
        self.assertEqual(ap["risk"], "high")
        with self.assertRaises(approvals.ApprovalError):
            approvals.decide(self.c, "tn_a", ap["approval_id"], "user-1", True)
        approvals.decide(self.c, "tn_a", ap["approval_id"], "user-2", True)
        inv = B.issue_invoice(self.c, "tn_a", self.bid, pid, approval_id=ap["approval_id"],
                              requester="user-1", executor="user-1")
        self.assertFalse(inv["duplicate"])
        self.assertTrue(inv["result"]["invoice_id"].startswith("bi_"))
        self.assertTrue(inv["result"]["journal_entry_id"].startswith("je_"))
        self.assertEqual(approvals.get(self.c, "tn_a", ap["approval_id"])["status"], "consumed")
        # internal accounting entries recorded (AR debit, Revenue credit)
        tb = finance.trial_balance(self.c, "tn_a")
        balances = {a["code"]: a["balance_cents"] for a in tb["accounts"]}
        self.assertEqual(balances["1100"], 25000)
        self.assertEqual(balances["4000"], -25000)
        # duplicate invoice is idempotent and does not consume another approval / double-post
        dup = B.issue_invoice(self.c, "tn_a", self.bid, pid, approval_id=ap["approval_id"],
                              requester="user-1", executor="user-1")
        self.assertTrue(dup["duplicate"])
        self.assertEqual(len(finance.entries(self.c, "tn_a")), 1)
        delivery = B.prepare_delivery(self.c, "tn_a", self.bid, pid, actor="user-1")
        self.assertEqual(delivery["content"]["invoice"]["invoice_number"], inv["result"]["invoice_number"])
        self.assertFalse(delivery["content"]["external_delivery_performed"])
        rep = B.report(self.c, "tn_a", self.bid)
        self.assertEqual(rep["totals"]["projects"], 1)
        self.assertEqual(rep["totals"]["delivered_projects"], 1)
        self.assertEqual(rep["totals"]["invoiced_cents"], 25000)
        self.assertTrue(rep["lessons"])
        self.assertFalse(rep["external_commitments"])
        self.assertTrue(any(e["event"] == "delivery_package_prepared" for e in rep["events"]))

    def test_idempotency_recovery_and_zero_budget_enforcement(self):
        p1 = self._project(key="recover-1")
        pid = p1["project_id"]
        # duplicate project creation returns same project
        p2 = self._project(key="recover-1")
        self.assertTrue(p2["duplicate"]); self.assertEqual(p2["project_id"], pid)
        # interrupted after research can resume without duplicate research/tasks
        r1 = B.run_research(self.c, "tn_a", self.bid, pid)
        r2 = B.run_research(self.c, "tn_a", self.bid, pid)
        self.assertFalse(r1["duplicate"]); self.assertTrue(r2["duplicate"])
        self.assertEqual(r1["deliverable_id"], r2["deliverable_id"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM business_deliverables WHERE project_id=? AND kind='research'",
                                        (pid,)).fetchone()[0], 1)
        # zero budget refuses new business project (after refunding first hold)
        B.budgets.cancel(self.c, p1["budget_reservation_id"], "test cleanup")
        self.c.execute("UPDATE tenant_budgets SET token_limit=0 WHERE tenant_id='tn_a'"); self.c.commit()
        with self.assertRaises(B.BusinessError) as cm:
            self._project(key="no-budget")
        self.assertIn("budget", str(cm.exception).lower())

    def test_unapproved_or_wrong_payload_invoice_is_refused(self):
        pid, _, _, _, _ = self._through_quote()
        ap = B.request_invoice_approval(self.c, "tn_a", self.bid, pid, requester="user-1")
        # pending approval cannot issue invoice
        with self.assertRaises(approvals.ApprovalError):
            B.issue_invoice(self.c, "tn_a", self.bid, pid, approval_id=ap["approval_id"],
                            requester="user-1", executor="user-1")
        self.assertEqual(len(finance.entries(self.c, "tn_a")), 0)
        approvals.decide(self.c, "tn_a", ap["approval_id"], "user-2", True)
        # wrong requester binding fails and does not consume approval
        with self.assertRaises(approvals.ApprovalError):
            B.issue_invoice(self.c, "tn_a", self.bid, pid, approval_id=ap["approval_id"],
                            requester="someone-else", executor="user-1")
        self.assertEqual(approvals.get(self.c, "tn_a", ap["approval_id"])["status"], "approved")
        # altered stored project amount makes payload differ from approved binding -> refused
        self.c.execute("UPDATE business_projects SET amount_cents=999999 WHERE id=?", (pid,)); self.c.commit()
        with self.assertRaises(approvals.ApprovalError):
            B.issue_invoice(self.c, "tn_a", self.bid, pid, approval_id=ap["approval_id"],
                            requester="user-1", executor="user-1")
        self.assertEqual(len(finance.entries(self.c, "tn_a")), 0)


class TestBusinessWorkflowAPI(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "bizapi.db"))
        self.d.migrate()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.token = p["data"]["token"]; self.user = p["data"]["user"]
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES (?, 100000, 10)",
                       (self.user["tenant_id"],))
        self.c.execute("INSERT INTO users (id, tenant_id, email, password_hash, role) VALUES ('user-2', ?, 'u2@example.com', ?, 'admin')",
                       (self.user["tenant_id"], auth.hash_password("correct horse battery")))
        self.token2 = auth.new_session(self.c, "user-2")
        self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_http_autonomous_business_journey(self):
        call = lambda method, path, body=None, tok=None: self.api.handle(method, "/api/v1" + path, body, tok or self.token, "t")
        st, biz = call("POST", "/business", {"name": "API Research Co", "purpose": "Synthetic research reports"})
        self.assertEqual(st, 201, biz); bid = biz["data"]["business_id"]
        st, proj = call("POST", f"/business/{bid}/projects",
                        {"customer_name": "Synthetic Client", "brief": "Assess aluminium for sustainable packaging",
                         "amount_cents": 30000, "idempotency_key": "api-brief-1"})
        self.assertEqual(st, 201, proj); pid = proj["data"]["project_id"]
        for step in ("research", "analysis", "verification", "quote"):
            st, out = call("POST", f"/business/{bid}/projects/{pid}/step", {"step": step})
            self.assertEqual(st, 200, (step, out))
        st, ap = call("POST", f"/business/{bid}/projects/{pid}/step", {"step": "request_invoice_approval"})
        self.assertEqual(st, 201, ap); aid = ap["data"]["approval_id"]
        st, dec = call("POST", f"/approvals/{aid}/decide", {"approve": True}, self.token2)
        self.assertEqual(st, 200, dec)
        st, inv = call("POST", f"/business/{bid}/projects/{pid}/step",
                       {"step": "invoice", "approval_id": aid, "idempotency_key": "api-inv"})
        self.assertEqual(st, 201, inv)
        self.assertTrue(inv["data"]["result"]["invoice_number"].startswith("INV-"))
        st, dl = call("POST", f"/business/{bid}/projects/{pid}/step", {"step": "delivery"})
        self.assertEqual(st, 200, dl)
        st, rep = call("GET", f"/business/{bid}")
        self.assertEqual(st, 200)
        self.assertEqual(rep["data"]["projects"][0]["status"], "delivered")
        self.assertTrue(rep["data"]["totals"]["synthetic"])


if __name__ == "__main__":
    unittest.main()

