"""Standalone Ergynth field-services business journey (stdlib only).

Executes a complete controlled construction/field-services journey:
enquiry -> customer -> qualification/quotation -> approval -> delivery ->
resource scheduling -> job completion -> invoice/accounting -> payment ->
feedback -> performance report.  External communications are recorded as
controlled deliveries; no network or third-party action is performed here.
"""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

SCHEMA = "ergynth.business-journey/v1"


class BusinessError(ValueError):
    pass


class BusinessJourney:
    def __init__(self, store_path):
        self.path = Path(store_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"schema": SCHEMA, "customers": {}, "enquiries": {}, "quotes": {},
                         "jobs": {}, "invoices": {}, "payments": [], "feedback": [],
                         "deliveries": [], "accounting": [], "audit": []}
        self._seq = 0

    def _save(self):
        self.data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        tmp = self.path.with_name(self.path.name + ".tmp")
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            os.write(fd, (json.dumps(self.data, indent=1, sort_keys=True) + "\n").encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, self.path)

    def _audit(self, action, ref, detail=None):
        self._seq += 1
        self.data["audit"].append({"seq": self._seq, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                                   "action": action, "ref": ref, "detail": detail or {}})

    @staticmethod
    def _id(prefix, stamp):
        return f"{prefix}-{stamp}"

    def receive_enquiry(self, enquiry_id, customer_name, contact, description, channel="web"):
        if not enquiry_id or enquiry_id in self.data["enquiries"]:
            raise BusinessError("duplicate or missing enquiry id")
        if not customer_name or not contact or not description:
            raise BusinessError("customer_name, contact and description are required")
        if channel not in ("web", "email", "phone", "portal", "api"):
            raise BusinessError("unsupported enquiry channel")
        customer = next((c for c in self.data["customers"].values() if c["contact"].lower() == contact.lower()), None)
        if customer is None:
            cid = "CUST-" + str(len(self.data["customers"]) + 1).zfill(4)
            customer = {"id": cid, "name": customer_name, "contact": contact,
                        "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
            self.data["customers"][cid] = customer
        enq = {"id": enquiry_id, "customer_id": customer["id"], "description": description,
               "channel": channel, "status": "received"}
        self.data["enquiries"][enquiry_id] = enq
        self._audit("enquiry_received", enquiry_id, {"customer_id": customer["id"], "channel": channel})
        self._save()
        return enq

    def qualify_and_quote(self, enquiry_id, quote_id, line_items, tax_rate=0.2, valid_days=30):
        enq = self.data["enquiries"].get(enquiry_id)
        if not enq:
            raise BusinessError("unknown enquiry")
        if quote_id in self.data["quotes"]:
            raise BusinessError("duplicate quote id")
        if not isinstance(line_items, list) or not line_items:
            raise BusinessError("line_items required")
        subtotal = 0.0
        items = []
        for item in line_items:
            desc = str(item.get("description", "")).strip()
            qty = item.get("qty")
            price = item.get("unit_price")
            if not desc or not isinstance(qty, (int, float)) or isinstance(qty, bool) or qty <= 0 \
                    or not isinstance(price, (int, float)) or isinstance(price, bool) or price < 0:
                raise BusinessError("invalid line item")
            total = round(float(qty) * float(price), 2)
            subtotal += total
            items.append({"description": desc, "qty": qty, "unit_price": float(price), "total": total})
        subtotal = round(subtotal, 2)
        tax = round(subtotal * float(tax_rate), 2)
        quote = {"id": quote_id, "enquiry_id": enquiry_id, "customer_id": enq["customer_id"],
                 "items": items, "subtotal": subtotal, "tax": tax, "total": round(subtotal + tax, 2),
                 "valid_days": int(valid_days), "status": "awaiting_approval"}
        self.data["quotes"][quote_id] = quote
        enq["status"] = "quoted"
        self._audit("quote_prepared", quote_id, {"total": quote["total"]})
        self._save()
        return quote

    def approve_quote(self, quote_id, approver, approved=True, note=""):
        q = self.data["quotes"].get(quote_id)
        if not q:
            raise BusinessError("unknown quote")
        if q["status"] != "awaiting_approval":
            raise BusinessError("quote is not awaiting approval")
        if not approver:
            raise BusinessError("approver required")
        q["approval"] = {"approver": approver, "approved": bool(approved), "note": note,
                         "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        q["status"] = "approved" if approved else "rejected"
        self._audit("quote_approved" if approved else "quote_rejected", quote_id, {"approver": approver})
        self._save()
        return q

    def deliver_quote(self, quote_id, channel, recipient):
        q = self.data["quotes"].get(quote_id)
        if not q:
            raise BusinessError("unknown quote")
        if q["status"] != "approved":
            raise BusinessError("quote must be approved before delivery")
        if not recipient:
            raise BusinessError("recipient required")
        if channel not in ("email", "portal", "post", "sms", "in-person"):
            raise BusinessError("unsupported delivery channel")
        delivery = {"quote_id": quote_id, "channel": channel, "recipient": recipient,
                    "controlled_test": True, "delivered_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self.data["deliveries"].append(delivery)
        q["status"] = "delivered"
        self._audit("quote_delivered", quote_id, {"channel": channel})
        self._save()
        return delivery

    def schedule_job(self, quote_id, job_id, start, crew, equipment, location):
        q = self.data["quotes"].get(quote_id)
        if not q or q["status"] not in ("approved", "delivered"):
            raise BusinessError("approved/delivered quote required before scheduling")
        if job_id in self.data["jobs"]:
            raise BusinessError("duplicate job id")
        if not start or not crew or not equipment or not location:
            raise BusinessError("start, crew, equipment and location required")
        for existing in self.data["jobs"].values():
            if existing["status"] != "cancelled" and existing["start"] == start and (
                    existing["crew"] == crew or existing["equipment"] == equipment):
                raise BusinessError("resource conflict: crew or equipment already scheduled")
        job = {"id": job_id, "quote_id": quote_id, "customer_id": q["customer_id"], "start": start,
               "crew": crew, "equipment": equipment, "location": location, "status": "scheduled"}
        self.data["jobs"][job_id] = job
        self._audit("job_scheduled", job_id, {"start": start, "crew": crew})
        self._save()
        return job

    def complete_job(self, job_id, evidence_notes):
        j = self.data["jobs"].get(job_id)
        if not j or j["status"] != "scheduled":
            raise BusinessError("scheduled job required")
        if not evidence_notes:
            raise BusinessError("completion evidence required")
        j["status"] = "completed"
        j["completion_evidence"] = evidence_notes
        j["completed_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self._audit("job_completed", job_id)
        self._save()
        return j

    def invoice_job(self, job_id, invoice_id, due_days=14):
        j = self.data["jobs"].get(job_id)
        if not j or j["status"] != "completed":
            raise BusinessError("completed job required before invoicing")
        if invoice_id in self.data["invoices"]:
            raise BusinessError("duplicate invoice id")
        q = self.data["quotes"][j["quote_id"]]
        inv = {"id": invoice_id, "job_id": job_id, "customer_id": j["customer_id"],
               "amount": q["total"], "paid": 0.0, "balance": q["total"], "status": "issued",
               "due_days": int(due_days), "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self.data["invoices"][invoice_id] = inv
        self.data["accounting"].append({"invoice_id": invoice_id, "type": "sale", "amount": q["total"],
                                        "at": inv["issued_at"]})
        self._audit("invoice_issued", invoice_id, {"amount": q["total"]})
        self._save()
        return inv

    def record_payment(self, invoice_id, amount, method="bank_transfer"):
        inv = self.data["invoices"].get(invoice_id)
        if not inv:
            raise BusinessError("unknown invoice")
        if not isinstance(amount, (int, float)) or isinstance(amount, bool) or amount <= 0:
            raise BusinessError("positive payment amount required")
        if amount > inv["balance"] + 1e-9:
            raise BusinessError("payment exceeds outstanding balance")
        if method not in ("bank_transfer", "card", "cash", "direct_debit"):
            raise BusinessError("unsupported payment method")
        inv["paid"] = round(inv["paid"] + float(amount), 2)
        inv["balance"] = round(inv["amount"] - inv["paid"], 2)
        inv["status"] = "paid" if inv["balance"] <= 0 else "part_paid"
        pay = {"invoice_id": invoice_id, "amount": float(amount), "method": method,
               "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self.data["payments"].append(pay)
        self._audit("payment_recorded", invoice_id, {"amount": float(amount), "method": method})
        self._save()
        return inv

    def request_feedback(self, job_id, score, comment=""):
        j = self.data["jobs"].get(job_id)
        if not j or j["status"] != "completed":
            raise BusinessError("completed job required for feedback")
        if not isinstance(score, int) or isinstance(score, bool) or not (1 <= score <= 5):
            raise BusinessError("feedback score must be 1..5")
        fb = {"job_id": job_id, "customer_id": j["customer_id"], "score": score,
              "comment": comment, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        self.data["feedback"].append(fb)
        self._audit("feedback_recorded", job_id, {"score": score})
        self._save()
        return fb

    def reconcile(self):
        """Verify authoritative ledger consistency without mutating state."""
        issues = []
        invoices = self.data["invoices"]
        accounting = [a for a in self.data["accounting"] if a.get("type") == "sale"]
        payments = self.data["payments"]
        acct_total = round(sum(float(a.get("amount", 0)) for a in accounting), 2)
        inv_total = round(sum(float(i.get("amount", 0)) for i in invoices.values()), 2)
        if abs(acct_total - inv_total) > 0.005:
            issues.append({"type": "ledger_invoice_mismatch", "accounting": acct_total, "invoices": inv_total})
        seen_invoices = {}
        for a in accounting:
            ref = a.get("invoice_id")
            if ref in seen_invoices:
                issues.append({"type": "duplicate_sale_entry", "invoice_id": ref})
            seen_invoices[ref] = seen_invoices.get(ref, 0) + 1
        paid_by_invoice = {}
        for pay in payments:
            ref = pay.get("invoice_id")
            paid_by_invoice[ref] = round(paid_by_invoice.get(ref, 0.0) + float(pay.get("amount", 0)), 2)
        for inv_id, inv in invoices.items():
            paid = paid_by_invoice.get(inv_id, 0.0)
            if abs(paid - float(inv.get("paid", 0))) > 0.005:
                issues.append({"type": "invoice_paid_mismatch", "invoice_id": inv_id,
                               "invoice_paid": inv.get("paid"), "payment_sum": paid})
            expected_balance = round(float(inv.get("amount", 0)) - paid, 2)
            if abs(expected_balance - float(inv.get("balance", 0))) > 0.005:
                issues.append({"type": "invoice_balance_mismatch", "invoice_id": inv_id,
                               "balance": inv.get("balance"), "expected": expected_balance})
            if paid > float(inv.get("amount", 0)) + 1e-9:
                issues.append({"type": "overpayment", "invoice_id": inv_id,
                               "paid": paid, "amount": inv.get("amount")})
        return {"ok": not issues, "issues": issues,
                "totals": {"invoiced": inv_total, "accounting_sales": acct_total,
                           "payments": round(sum(float(p.get("amount", 0)) for p in payments), 2)},
                "counts": {"invoices": len(invoices), "accounting_entries": len(accounting),
                           "payments": len(payments)},
                "audit_events": len(self.data["audit"])}

    def report(self):
        total_invoiced = round(sum(i["amount"] for i in self.data["invoices"].values()), 2)
        total_paid = round(sum(p["amount"] for p in self.data["payments"]), 2)
        outstanding = round(total_invoiced - total_paid, 2)
        avg_fb = None
        if self.data["feedback"]:
            avg_fb = round(sum(f["score"] for f in self.data["feedback"]) / len(self.data["feedback"]), 2)
        recommendations = []
        if outstanding > 0:
            recommendations.append("Follow up outstanding invoices")
        if avg_fb is not None and avg_fb < 4:
            recommendations.append("Review service quality with crew")
        if not recommendations:
            recommendations.append("Maintain current delivery quality and cash collection")
        return {"counts": {"customers": len(self.data["customers"]), "enquiries": len(self.data["enquiries"]),
                           "quotes": len(self.data["quotes"]), "jobs": len(self.data["jobs"]),
                           "invoices": len(self.data["invoices"]), "payments": len(self.data["payments"]),
                           "feedback": len(self.data["feedback"])},
                "financial": {"total_invoiced": total_invoiced, "total_paid": total_paid,
                              "outstanding": outstanding},
                "average_feedback": avg_fb, "recommendations": recommendations,
                "audit_events": len(self.data["audit"])}
