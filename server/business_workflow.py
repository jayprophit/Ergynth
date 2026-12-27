"""WP-055 standalone autonomous business workflow.

One complete, reproducible, independently executable business journey:
business creation -> governance/departments/Hive agents -> budgeted customer
project -> genuine MAT-backed research -> Hive analysis report with
ergynth.tool/2 receipt -> independent QA verification -> quotation ->
approval-gated invoice + double-entry accounting -> delivery package ->
persistent report and lessons.

Commercial data is explicitly synthetic/controlled; no external customer,
message, contract or payment is created. All state is durable and idempotent
so interrupted runs resume without duplicate deliverables, invoices or ledger
entries.
"""
from __future__ import annotations

import hashlib
import json
import secrets
from contextlib import contextmanager
from datetime import datetime, timezone

from . import approvals, budgets, finance, hive, mat, tools


class BusinessError(ValueError):
    pass


DEPARTMENTS = (
    ("research", "Scientific and market research"),
    ("analysis", "Analysis and deliverable production"),
    ("quality", "Independent quality assurance"),
    ("finance", "Quotation, invoicing and accounting"),
)
ROLE_CAPABILITIES = {
    "researcher": ("research", "mat.read"),
    "analyst": ("analysis", "report.render"),
    "verifier": ("quality.verification",),
    "finance": ("finance.operations",),
}
INVOICE_ACTION = "business.invoice.issue"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _digest(obj) -> str:
    blob = json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


@contextmanager
def _write(conn):
    if conn.in_transaction:
        raise BusinessError("business operation requires its own transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _event(conn, business_id, project_id, tenant_id, event, actor="", detail=None):
    conn.execute("INSERT INTO business_events (business_id, project_id, tenant_id, at, event, actor, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)",
                 (business_id, project_id, tenant_id, _now(), event, actor or "",
                  json.dumps(detail or {}, sort_keys=True)))


def _business(conn, tenant_id: str, business_id: str):
    row = conn.execute("SELECT * FROM businesses WHERE id = ? AND tenant_id = ?",
                       (business_id, tenant_id)).fetchone()
    if row is None:
        raise BusinessError("business not found for tenant")
    return row


def _project(conn, tenant_id: str, business_id: str, project_id: str):
    row = conn.execute("SELECT * FROM business_projects WHERE id = ? AND business_id = ? AND tenant_id = ?",
                       (project_id, business_id, tenant_id)).fetchone()
    if row is None:
        raise BusinessError("project not found for business/tenant")
    return row


def _agent_id(conn, business_id: str, role: str) -> str:
    row = conn.execute("SELECT agent_id FROM business_agents WHERE business_id = ? AND role = ?",
                       (business_id, role)).fetchone()
    if row is None:
        raise BusinessError("business is missing required agent role: " + role)
    return row["agent_id"]


def _deliverable(conn, project_id: str, kind: str):
    return conn.execute("SELECT * FROM business_deliverables WHERE project_id = ? AND kind = ? "
                        "ORDER BY created_at DESC LIMIT 1", (project_id, kind)).fetchone()


def _insert_deliverable(conn, business_id, project_id, tenant_id, kind, content, evidence, digest):
    did = "bd_" + secrets.token_hex(8)
    conn.execute("INSERT INTO business_deliverables (id, business_id, project_id, tenant_id, kind, content, digest, evidence, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (did, business_id, project_id, tenant_id, kind, json.dumps(content, sort_keys=True), digest,
                  json.dumps(evidence, sort_keys=True), _now()))
    return did


def _ensure_accounts(conn, tenant_id: str):
    existing = {a["code"] for a in finance.list_accounts(conn, tenant_id)}
    for code, name, kind in (("1000", "Cash", "asset"), ("1100", "Accounts Receivable", "asset"),
                             ("4000", "Revenue", "income")):
        if code not in existing:
            finance.create_account(conn, tenant_id, code, name, kind)


def create_business(conn, tenant_id: str, name: str, purpose: str, *, actor: str = "") -> dict:
    name = str(name or "").strip()
    purpose = str(purpose or "").strip()
    if not name or len(name) > 120:
        raise BusinessError("business name required (max 120 chars)")
    if not purpose or len(purpose) > 1000:
        raise BusinessError("business purpose required (max 1000 chars)")
    ident = hive.identity(conn, tenant_id)
    _ensure_accounts(conn, tenant_id)
    bid = "bz_" + secrets.token_hex(8)
    depts, agents = [], []
    now = _now()
    with _write(conn):
        conn.execute("INSERT INTO businesses (id, tenant_id, name, purpose, hive_id, status, created_by, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, 'active', ?, ?, ?)",
                     (bid, tenant_id, name, purpose, ident["hive_id"], actor, now, now))
        _event(conn, bid, None, tenant_id, "business_created", actor, {"name": name})
        for dept, desc in DEPARTMENTS:
            did = "bdpt_" + secrets.token_hex(6)
            conn.execute("INSERT INTO business_departments (id, business_id, tenant_id, name, purpose, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?)", (did, bid, tenant_id, dept, desc, _now()))
            depts.append({"id": did, "name": dept, "purpose": desc})
    for role, caps in ROLE_CAPABILITIES.items():
        ag = hive.register_agent(conn, ident["hive_id"], "%s:%s" % (bid[3:15], role), role, list(caps),
                                 model="deterministic")
        with _write(conn):
            conn.execute("INSERT INTO business_agents (business_id, tenant_id, agent_id, department, role, capabilities, created_at) "
                         "VALUES (?, ?, ?, ?, ?, ?, ?)",
                         (bid, tenant_id, ag["agent_id"], role, role, json.dumps(list(caps)), _now()))
        agents.append({"agent_id": ag["agent_id"], "role": role, "capabilities": list(caps)})
    return {"business_id": bid, "tenant_id": tenant_id, "name": name, "purpose": purpose,
            "hive_id": ident["hive_id"], "departments": depts, "agents": agents, "status": "active"}


def list_businesses(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM businesses WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def create_project(conn, tenant_id: str, business_id: str, customer_name: str, brief: str, *,
                   amount_cents: int = 25000, currency: str = "USD", idempotency_key: str,
                   actor: str = "", estimated_tokens: int = 1000) -> dict:
    biz = _business(conn, tenant_id, business_id)
    customer_name = str(customer_name or "").strip()
    brief = str(brief or "").strip()
    if not customer_name or len(customer_name) > 120:
        raise BusinessError("synthetic customer name required (max 120 chars)")
    if len(brief) < 20 or len(brief) > 4000:
        raise BusinessError("project brief must be 20-4000 chars")
    if not isinstance(amount_cents, int) or isinstance(amount_cents, bool) or not (0 < amount_cents <= 10 ** 10):
        raise BusinessError("amount_cents must be a positive integer (cents)")
    currency = finance._currency(currency)
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise BusinessError("idempotency_key required")
    if not isinstance(estimated_tokens, int) or isinstance(estimated_tokens, bool) or estimated_tokens < 0:
        raise BusinessError("estimated_tokens must be non-negative integer")
    existing = conn.execute("SELECT * FROM business_projects WHERE business_id = ? AND idempotency_key = ?",
                            (business_id, idempotency_key)).fetchone()
    if existing is not None:
        if existing["brief"] != brief or existing["customer_name"] != customer_name or existing["amount_cents"] != amount_cents:
            raise BusinessError("idempotency key already bound to a different project")
        return {"project_id": existing["id"], "duplicate": True, "stage": existing["stage"],
                "status": existing["status"], "budget_reservation_id": existing["budget_reservation_id"]}
    project_id = "bp_" + secrets.token_hex(8)
    reservation_id = None
    if estimated_tokens:
        reservation_id = budgets.reserve(conn, tenant_id, estimated_tokens, 0.0, owner=actor or None,
                                         task_id=project_id)
        if reservation_id is None:
            raise BusinessError("budget enforcement denied the business project")
    now = _now()
    try:
        with _write(conn):
            conn.execute(
                "INSERT INTO business_projects (id, business_id, tenant_id, customer_name, brief, amount_cents, currency, "
                "status, stage, synthetic, idempotency_key, budget_reservation_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, 'brief_received', 'brief_received', 1, ?, ?, ?, ?)",
                (project_id, business_id, tenant_id, customer_name, brief, amount_cents, currency,
                 idempotency_key, reservation_id, now, now))
            _event(conn, business_id, project_id, tenant_id, "project_created", actor,
                   {"customer": customer_name, "amount_cents": amount_cents, "synthetic": True})
    except Exception:
        if reservation_id:
            budgets.cancel(conn, reservation_id, "business_project_create_failed")
        raise
    return {"project_id": project_id, "duplicate": False, "stage": "brief_received",
            "status": "brief_received", "budget_reservation_id": reservation_id,
            "business_id": biz["id"], "hive_id": biz["hive_id"]}


def run_research(conn, tenant_id: str, business_id: str, project_id: str, *, actor: str = "") -> dict:
    biz = _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = _deliverable(conn, project_id, "research")
    if existing is not None:
        return {"deliverable_id": existing["id"], "duplicate": True, "digest": existing["digest"],
                "content": json.loads(existing["content"])}
    adapter = mat.default_adapter()
    words = [w for w in __import__("re").findall(r"[A-Za-z0-9]{5,}", proj["brief"])]
    matched = []
    seen = set()
    for word in words:
        for rec in adapter.search(word, record_class="CHEMICAL_ELEMENT", limit=3):
            if rec["mat_id"] not in seen:
                seen.add(rec["mat_id"]); matched.append(rec)
        if len(matched) >= 3:
            break
    records = []
    for rec in matched[:3]:
        props = adapter.properties(rec["mat_id"])
        records.append({"mat_id": rec["mat_id"], "record_name": rec["record_name"],
                        "symbol": rec["symbol"], "properties": props["entries"][:12],
                        "evidence_receipt": adapter.evidence_receipt(rec["mat_id"])})
    content = {"brief": proj["brief"], "customer_name": proj["customer_name"],
               "matched_records": records,
               "method": "MAT read-only canonical snapshot search (no fabricated values)",
               "synthetic": True,
               "limitations": ("No matching canonical MAT record was found; no scientific claim is made."
                               if not records else
                               "Only canonical MAT values are reported; missing properties remain absent.")}
    digest = _digest(content)
    evidence = {"mat_repository": mat.MAT_REPO, "mat_revision": mat.MAT_REVISION,
                "record_count": len(records),
                "record_receipts": [r["evidence_receipt"] for r in records]}
    research_agent = _agent_id(conn, business_id, "researcher")
    task = hive.dispatch_task(conn, biz["hive_id"], "research",
                              {"business_id": business_id, "project_id": project_id, "brief": proj["brief"]},
                              owner_agent_id=research_agent, requester="business:" + business_id)
    claim = hive.claim_task(conn, biz["hive_id"], task["task_id"], research_agent)
    hive.complete_task(conn, biz["hive_id"], task["task_id"], claim["lease_token"], content, digest)
    evidence["task_id"] = task["task_id"]
    with _write(conn):
        did = _insert_deliverable(conn, business_id, project_id, tenant_id, "research", content, evidence, digest)
        conn.execute("UPDATE business_projects SET research_deliverable_id = ?, stage = 'research_complete', "
                     "status = 'research_complete', updated_at = ? WHERE id = ?",
                     (did, _now(), project_id))
        _event(conn, business_id, project_id, tenant_id, "research_completed", actor,
               {"deliverable_id": did, "records": [r["mat_id"] for r in records]})
    try:
        hive.remember(conn, biz["hive_id"], "research", "project:" + project_id,
                      {"digest": digest, "records": [r["mat_id"] for r in records]},
                      confidence=0.8, source_agent=research_agent)
    except hive.HiveError:
        pass
    return {"deliverable_id": did, "duplicate": False, "digest": digest, "content": content,
            "evidence": evidence, "task_id": task["task_id"]}


def produce_deliverable(conn, tenant_id: str, business_id: str, project_id: str, *, actor: str = "") -> dict:
    biz = _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = _deliverable(conn, project_id, "analysis")
    if existing is not None:
        return {"deliverable_id": existing["id"], "duplicate": True, "digest": existing["digest"]}
    research = _deliverable(conn, project_id, "research")
    if research is None:
        raise BusinessError("research must complete before analysis")
    research_data = json.loads(research["content"])
    lines = []
    for rec in research_data.get("matched_records", []):
        lines.append("%s (%s): %d documented MAT properties; evidence %s" % (
            rec["record_name"], rec.get("symbol") or "", len(rec.get("properties", [])),
            rec["evidence_receipt"]["record_digest"][:24]))
        for p in rec.get("properties", [])[:3]:
            unit = (" " + p["unit"]) if p.get("unit") else ""
            lines.append("  - %s = %s%s%s" % (p["path"], p.get("value"), unit,
                                               (" (source %s)" % p["source_id"]) if p.get("source_id") else ""))
    if not lines:
        lines = ["No canonical MAT record matched this brief; recommendations are withheld pending sources."]
    args = {"title": "Research report for %s" % proj["customer_name"],
            "lines": lines[:80]}
    analyst = _agent_id(conn, business_id, "analyst")
    task = hive.dispatch_task(conn, biz["hive_id"], "report.render",
                              {"business_id": business_id, "project_id": project_id, "title": args["title"], "lines": args["lines"]},
                              owner_agent_id=analyst, requester="business:" + business_id)
    claim = hive.claim_task(conn, biz["hive_id"], task["task_id"], analyst)
    context = {"hive_id": biz["hive_id"], "task_id": task["task_id"], "agent_id": analyst}
    reg = tools.default_registry()
    res = reg.invoke("report.render", args, granted={"report.render"}, tenant_id=tenant_id, context=context)
    result = {"output": res["output"], "receipt": res["receipt"], "evidence_digest": res["evidence_digest"]}
    hive.complete_task(conn, biz["hive_id"], task["task_id"], claim["lease_token"], result, res["evidence_digest"])
    content = {"report": res["output"], "research_digest": research["digest"],
               "engine": "ergynth.tool/2 report.render (deterministic)", "simulated_ai": False,
               "synthetic": True}
    digest = _digest(content)
    evidence = {"task_id": task["task_id"], "context": context, "args": args,
                "receipt": res["receipt"], "evidence_digest": res["evidence_digest"],
                "research_deliverable_id": research["id"]}
    with _write(conn):
        did = _insert_deliverable(conn, business_id, project_id, tenant_id, "analysis", content, evidence, digest)
        conn.execute("UPDATE business_projects SET analysis_deliverable_id = ?, stage = 'analysis_complete', "
                     "status = 'analysis_complete', updated_at = ? WHERE id = ?", (did, _now(), project_id))
        _event(conn, business_id, project_id, tenant_id, "analysis_completed", actor,
               {"deliverable_id": did, "evidence_digest": res["evidence_digest"]})
    return {"deliverable_id": did, "duplicate": False, "digest": digest,
            "evidence_digest": res["evidence_digest"], "task_id": task["task_id"]}


def verify_deliverable(conn, tenant_id: str, business_id: str, project_id: str, *, actor: str = "") -> dict:
    biz = _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = _deliverable(conn, project_id, "quality_report")
    if existing is not None:
        return {"deliverable_id": existing["id"], "duplicate": True, "verified": True}
    analysis = _deliverable(conn, project_id, "analysis")
    if analysis is None:
        raise BusinessError("analysis deliverable must exist before verification")
    evidence = json.loads(analysis["evidence"])
    verifier = _agent_id(conn, business_id, "verifier")
    context = evidence["context"]
    args = evidence["args"]

    def recompute(result_obj):
        ok = tools.verify_receipt(result_obj, tenant_id=tenant_id, capability="report.render",
                                  tool_name="report.render", args=args, context=context)
        if not ok:
            raise ValueError("analysis receipt verification failed")
        return result_obj["evidence_digest"]

    verified = hive.verify_task(conn, biz["hive_id"], evidence["task_id"], verifier,
                                expected_evidence_digest=evidence["evidence_digest"], recompute=recompute)
    qa_content = {"verified": True, "analysis_deliverable_id": analysis["id"],
                  "analysis_digest": analysis["digest"], "verified_by": verifier,
                  "verification": verified, "checks": ["receipt_integrity", "context_binding", "digest_match"],
                  "synthetic": True}
    qa_digest = _digest(qa_content)
    qa_task = hive.dispatch_task(conn, biz["hive_id"], "quality.verification",
                                 {"business_id": business_id, "project_id": project_id, "analysis_digest": analysis["digest"]},
                                 owner_agent_id=verifier, requester="business:" + business_id)
    qa_claim = hive.claim_task(conn, biz["hive_id"], qa_task["task_id"], verifier)
    hive.complete_task(conn, biz["hive_id"], qa_task["task_id"], qa_claim["lease_token"], qa_content, qa_digest)
    with _write(conn):
        did = _insert_deliverable(conn, business_id, project_id, tenant_id, "quality_report", qa_content,
                                  {"qa_task_id": qa_task["task_id"], "verified_analysis_task": evidence["task_id"]},
                                  qa_digest)
        conn.execute("UPDATE business_projects SET verification_id = ?, stage = 'verified', status = 'verified', "
                     "updated_at = ? WHERE id = ?", (did, _now(), project_id))
        _event(conn, business_id, project_id, tenant_id, "quality_verified", actor,
               {"deliverable_id": did, "verifier": verifier, "analysis_task_id": evidence["task_id"]})
    return {"deliverable_id": did, "duplicate": False, "verified": True, "verifier": verifier,
            "qa_digest": qa_digest, "independent_of_producer": True}


def create_quotation(conn, tenant_id: str, business_id: str, project_id: str, *, actor: str = "") -> dict:
    _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = _deliverable(conn, project_id, "quotation")
    if existing is not None:
        return {"deliverable_id": existing["id"], "duplicate": True, "content": json.loads(existing["content"])}
    if _deliverable(conn, project_id, "quality_report") is None:
        raise BusinessError("quality verification must complete before quotation")
    content = {"customer_name": proj["customer_name"], "brief_summary": proj["brief"][:300],
               "amount_cents": proj["amount_cents"], "currency": proj["currency"],
               "scope": "Research and analytical reporting deliverable",
               "synthetic": True, "external_commitment": False}
    digest = _digest(content)
    with _write(conn):
        did = _insert_deliverable(conn, business_id, project_id, tenant_id, "quotation", content,
                                  {"synthetic": True}, digest)
        conn.execute("UPDATE business_projects SET quote_id = ?, stage = 'quote_prepared', status = 'quote_prepared', "
                     "updated_at = ? WHERE id = ?", (did, _now(), project_id))
        _event(conn, business_id, project_id, tenant_id, "quotation_prepared", actor,
               {"deliverable_id": did, "amount_cents": proj["amount_cents"]})
    return {"deliverable_id": did, "duplicate": False, "content": content}


def _invoice_payload(proj) -> dict:
    return {"business_id": proj["business_id"], "project_id": proj["id"],
            "customer_name": proj["customer_name"], "amount_cents": proj["amount_cents"],
            "currency": proj["currency"], "synthetic": True}


def request_invoice_approval(conn, tenant_id: str, business_id: str, project_id: str, *,
                             requester: str) -> dict:
    _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    if _deliverable(conn, project_id, "quotation") is None:
        raise BusinessError("quotation must exist before invoice approval")
    if proj["invoice_id"]:
        raise BusinessError("invoice already issued")
    payload = _invoice_payload(proj)
    ap = approvals.request(conn, tenant_id, INVOICE_ACTION, payload, requester,
                           reason="WP-055 synthetic invoice issuance")
    with _write(conn):
        conn.execute("UPDATE business_projects SET stage = 'invoice_approval_pending', status = 'invoice_approval_pending', "
                     "updated_at = ? WHERE id = ?", (_now(), project_id))
        _event(conn, business_id, project_id, tenant_id, "invoice_approval_requested", requester,
               {"approval_id": ap["id"], "amount_cents": proj["amount_cents"]})
    return {"approval_id": ap["id"], "action": INVOICE_ACTION, "payload": payload,
            "risk": ap["risk"], "status": "pending"}


def issue_invoice(conn, tenant_id: str, business_id: str, project_id: str, *, approval_id: str,
                  requester: str, executor: str, idempotency_key: str | None = None) -> dict:
    biz = _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = conn.execute("SELECT * FROM business_invoices WHERE project_id = ?", (project_id,)).fetchone()
    if existing is not None:
        return {"duplicate": True, "invoice": dict(existing)}
    if not proj["quote_id"]:
        raise BusinessError("quotation must exist before invoice")
    payload = _invoice_payload(proj)
    idem = idempotency_key or ("business-invoice:" + project_id)
    invoice_number = "INV-" + project_id[3:11].upper()
    conn.execute("BEGIN IMMEDIATE")
    try:
        def _do(c, provider_key):
            entry = finance._insert_entry_in_tx(
                c, tenant_id, "Invoice %s for %s (synthetic)" % (invoice_number, proj["customer_name"]),
                [{"account": "1100", "debit_cents": proj["amount_cents"]},
                 {"account": "4000", "credit_cents": proj["amount_cents"]}],
                "business-invoice:" + project_id, proj["currency"])
            iid = "bi_" + secrets.token_hex(8)
            now = _now()
            c.execute(
                "INSERT INTO business_invoices (id, business_id, project_id, tenant_id, invoice_number, customer_name, "
                "amount_cents, currency, status, journal_entry_id, approval_id, idempotency_key, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'issued', ?, ?, ?, ?, ?)",
                (iid, business_id, project_id, tenant_id, invoice_number, proj["customer_name"],
                 proj["amount_cents"], proj["currency"], entry["id"], approval_id, idem, now, now))
            c.execute("UPDATE business_projects SET invoice_id = ?, amount_approved = 1, stage = 'invoiced', "
                      "status = 'invoiced', updated_at = ? WHERE id = ?", (iid, now, project_id))
            _event(c, business_id, project_id, tenant_id, "invoice_issued", executor,
                   {"invoice_id": iid, "invoice_number": invoice_number, "journal_entry_id": entry["id"],
                    "amount_cents": proj["amount_cents"]})
            return {"invoice_id": iid, "invoice_number": invoice_number,
                    "amount_cents": proj["amount_cents"], "currency": proj["currency"],
                    "journal_entry_id": entry["id"], "synthetic": True}
        out = approvals.execute_in_tx(conn, tenant_id, approval_id, INVOICE_ACTION, payload,
                                      requester, executor, idem, _do)
        conn.commit()
        return out
    except Exception:
        conn.rollback()
        raise


def prepare_delivery(conn, tenant_id: str, business_id: str, project_id: str, *, actor: str = "") -> dict:
    _business(conn, tenant_id, business_id)
    proj = _project(conn, tenant_id, business_id, project_id)
    existing = _deliverable(conn, project_id, "delivery_package")
    if existing is not None:
        return {"deliverable_id": existing["id"], "duplicate": True, "content": json.loads(existing["content"])}
    invoice = conn.execute("SELECT * FROM business_invoices WHERE project_id = ? AND tenant_id = ?",
                           (project_id, tenant_id)).fetchone()
    if invoice is None:
        raise BusinessError("approved invoice must exist before delivery package")
    research = _deliverable(conn, project_id, "research")
    analysis = _deliverable(conn, project_id, "analysis")
    quality = _deliverable(conn, project_id, "quality_report")
    quote = _deliverable(conn, project_id, "quotation")
    if not all((research, analysis, quality, quote)):
        raise BusinessError("research, analysis, quality report and quotation are required")
    package = {"business_id": business_id, "project_id": project_id,
               "customer_name": proj["customer_name"], "synthetic": True,
               "deliverables": [{"kind": "research", "id": research["id"], "digest": research["digest"]},
                                {"kind": "analysis", "id": analysis["id"], "digest": analysis["digest"]},
                                {"kind": "quality_report", "id": quality["id"], "digest": quality["digest"]},
                                {"kind": "quotation", "id": quote["id"], "digest": quote["digest"]}],
               "invoice": {"id": invoice["id"], "invoice_number": invoice["invoice_number"],
                           "amount_cents": invoice["amount_cents"], "currency": invoice["currency"],
                           "status": invoice["status"], "journal_entry_id": invoice["journal_entry_id"]},
               "external_delivery_performed": False,
               "note": "Controlled synthetic qualification package; no external message or contract sent."}
    digest = _digest(package)
    lesson = ("Validated MAT-backed research, independently verified analysis and approval-gated "
              "accounting completed before synthetic delivery packaging.")
    with _write(conn):
        did = _insert_deliverable(conn, business_id, project_id, tenant_id, "delivery_package", package,
                                  {"synthetic": True, "invoice_id": invoice["id"]}, digest)
        conn.execute("UPDATE business_projects SET delivery_id = ?, stage = 'delivered', status = 'delivered', "
                     "updated_at = ? WHERE id = ?", (did, _now(), project_id))
        conn.execute("INSERT INTO business_lessons (id, business_id, project_id, tenant_id, lesson, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?)", ("bl_" + secrets.token_hex(8), business_id, project_id,
                                                   tenant_id, lesson, _now()))
        _event(conn, business_id, project_id, tenant_id, "delivery_package_prepared", actor,
               {"deliverable_id": did, "invoice_id": invoice["id"]})
    if proj["budget_reservation_id"]:
        budgets.settle(conn, proj["budget_reservation_id"], 0, 0.0)
    try:
        hive.remember(conn, _business(conn, tenant_id, business_id)["hive_id"], "lesson",
                      "business:%s:%s" % (business_id, project_id), {"lesson": lesson, "digest": digest},
                      confidence=0.9, source_agent=_agent_id(conn, business_id, "verifier"))
    except hive.HiveError:
        pass
    return {"deliverable_id": did, "duplicate": False, "digest": digest, "content": package,
            "lesson": lesson}


def report(conn, tenant_id: str, business_id: str) -> dict:
    biz = _business(conn, tenant_id, business_id)
    departments = [dict(r) for r in conn.execute(
        "SELECT id, name, purpose FROM business_departments WHERE business_id = ? ORDER BY name", (business_id,)).fetchall()]
    agents = []
    for r in conn.execute("SELECT agent_id, department, role, capabilities FROM business_agents WHERE business_id = ? ORDER BY role",
                          (business_id,)).fetchall():
        d = dict(r); d["capabilities"] = json.loads(d["capabilities"]); agents.append(d)
    projects = []
    for p in conn.execute("SELECT * FROM business_projects WHERE business_id = ? ORDER BY created_at", (business_id,)).fetchall():
        d = dict(p)
        d["deliverables"] = [{"id": x["id"], "kind": x["kind"], "digest": x["digest"]}
                             for x in conn.execute("SELECT id, kind, digest FROM business_deliverables WHERE project_id = ? ORDER BY created_at",
                                                   (p["id"],)).fetchall()]
        inv = conn.execute("SELECT id, invoice_number, amount_cents, currency, status, journal_entry_id "
                           "FROM business_invoices WHERE project_id = ?", (p["id"],)).fetchone()
        d["invoice"] = dict(inv) if inv else None
        projects.append(d)
    lessons = [dict(r) for r in conn.execute("SELECT lesson, created_at FROM business_lessons WHERE business_id = ? ORDER BY created_at",
                                             (business_id,)).fetchall()]
    events = [dict(r) for r in conn.execute("SELECT at, event, project_id, actor, detail FROM business_events "
                                            "WHERE business_id = ? ORDER BY id", (business_id,)).fetchall()]
    invoiced = sum(p["invoice"]["amount_cents"] for p in projects if p["invoice"])
    return {"business": dict(biz), "departments": departments, "agents": agents, "projects": projects,
            "lessons": lessons, "events": events,
            "totals": {"projects": len(projects), "invoiced_cents": invoiced,
                       "delivered_projects": sum(1 for p in projects if p["status"] == "delivered"),
                       "synthetic": True, "currency_note": "Per-project currencies; not summed across currencies"},
            "external_commitments": False}
