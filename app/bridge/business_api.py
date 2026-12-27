"""Production bridge integration for the Ergynth business journey.

Uses the existing BusinessJourney as the single authoritative business store
(customers, enquiries, quotes, jobs, invoices, ledger entries, audit).  This
module adds the production bridge boundary: allowlisted actions, explicit
confirmation for consequential operations, one process-level write lock,
persistent storage path and the existing bridge token/origin/idempotency/audit
controls provided by server.py.  Financial operations remain sandbox/controlled
records; no external payment or message is sent from here.
"""
from __future__ import annotations

import os
import threading

from business_journey import BusinessError, BusinessJourney

_LOCK = threading.RLock()
CONFIRM_ACTIONS = {"approve_quote", "deliver_quote", "invoice_job", "record_payment"}

# action -> (method name, accepted keyword arguments)
ACTIONS = {
    "receive_enquiry": ("receive_enquiry", ("enquiry_id", "customer_name", "contact", "description", "channel")),
    "qualify_and_quote": ("qualify_and_quote", ("enquiry_id", "quote_id", "line_items", "tax_rate", "valid_days")),
    "approve_quote": ("approve_quote", ("quote_id", "approver", "approved", "note")),
    "deliver_quote": ("deliver_quote", ("quote_id", "channel", "recipient")),
    "schedule_job": ("schedule_job", ("quote_id", "job_id", "start", "crew", "equipment", "location")),
    "complete_job": ("complete_job", ("job_id", "evidence_notes")),
    "invoice_job": ("invoice_job", ("job_id", "invoice_id", "due_days")),
    "record_payment": ("record_payment", ("invoice_id", "amount", "method")),
    "request_feedback": ("request_feedback", ("job_id", "score", "comment")),
    "report": ("report", ()),
}


def store_path() -> str:
    return os.environ.get(
        "BRIDGE_BUSINESS_STORE",
        os.path.join(os.path.dirname(__file__), "records", "business_journey.json"),
    )


def _result(ok, output, data=None, **extra):
    out = {"ok": bool(ok), "configured": True, "output": str(output)}
    if data is not None:
        out["data"] = data
    out.update(extra)
    return out


def action(body: dict) -> dict:
    """Execute one allowlisted business action against the authoritative store."""
    if not isinstance(body, dict):
        return _result(False, "Business action body must be an object.")
    name = str(body.get("action", "")).strip()
    entry = ACTIONS.get(name)
    if not entry:
        return _result(False, "Unknown business action. Allowed: " + ", ".join(sorted(ACTIONS)) + ".")
    if name in CONFIRM_ACTIONS and body.get("confirm") is not True:
        return _result(False, "Business action '" + name + "' requires explicit confirm: true.",
                       gate="businessConfirm")
    method_name, allowed = entry
    kwargs = {k: body[k] for k in allowed if k in body}
    with _LOCK:
        try:
            journey = BusinessJourney(store_path())
            method = getattr(journey, method_name)
            value = method(**kwargs) if kwargs else method()
        except BusinessError as exc:
            return _result(False, str(exc), error="business_validation")
        except (TypeError, ValueError, KeyError) as exc:
            return _result(False, "Invalid business action parameters: " + str(exc)[:160], error="invalid_parameters")
        except OSError as exc:
            return _result(False, "Business store I/O error: " + str(exc)[:160], error="storage_io")
    if name == "report":
        return _result(True, "Business report generated.", value)
    return _result(True, "Business action '" + name + "' completed.", value)


def report(body: dict | None = None) -> dict:
    return action({"action": "report"})
