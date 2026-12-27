"""Finance engine: double-entry ledger (POL-P12). Standard library only.

Real, deterministic business logic — no AI needed:
* chart of accounts per tenant (code, name, kind asset|liability|equity|income|expense);
* journal entries with lines; amounts are integer **cents** (no floats);
* an entry is accepted only if it has ≥ 2 lines, every line touches exactly
  one side (debit xor credit) and total debits == total credits;
* trial balance and per-account balances are computed from the lines.
All writes run in one transaction and are tenant-scoped.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

KINDS = ("asset", "liability", "equity", "income", "expense")


class LedgerError(ValueError):
    pass


CURRENCIES = ("USD", "EUR", "GBP")


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cents(value, field: str) -> int:
    """Strict integer-cents parsing (POL-F091): ints or digit strings only.

    Floats (1.5), booleans, negatives and arbitrary strings are rejected —
    money is never silently coerced."""
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise LedgerError(field + " must be integer cents")
    if isinstance(value, int):
        n = value
    elif isinstance(value, str) and value.strip().isdigit():
        n = int(value.strip())
    else:
        raise LedgerError(field + " must be integer cents (no decimals or floats)")
    if n < 0 or n > 10 ** 13:
        raise LedgerError(field + " must be between 0 and 10^13 cents")
    return n


def _currency(value) -> str:
    cur = str(value or "USD").strip().upper()
    if cur not in CURRENCIES:
        raise LedgerError("currency must be one of: " + ", ".join(CURRENCIES))
    return cur


def create_account(conn, tenant_id: str, code: str, name: str, kind: str, currency: str = "USD",
                   company_id: str | None = None) -> dict:
    code = str(code or "").strip()[:20]
    name = str(name or "").strip()[:120]
    if not code or not name:
        raise LedgerError("account code and name are required")
    if kind not in KINDS:
        raise LedgerError("kind must be one of: " + ", ".join(KINDS))
    cur = _currency(currency)
    aid = "ac_" + secrets.token_hex(6)
    try:
        conn.execute("INSERT INTO accounts (id, tenant_id, code, name, kind, created_at, currency, company_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (aid, tenant_id, code, name, kind, _now(), cur, company_id))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if "UNIQUE" in str(exc).upper():
            raise LedgerError("an account with code %r already exists" % code) from exc
        raise
    return {"id": aid, "code": code, "name": name, "kind": kind}


def list_accounts(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, code, name, kind, currency, company_id FROM accounts WHERE tenant_id = ? ORDER BY code", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def _resolve_account(conn, tenant_id: str, ref: str):
    row = conn.execute("SELECT id, currency FROM accounts WHERE tenant_id = ? AND (id = ? OR code = ?)",
                       (tenant_id, ref, ref)).fetchone()
    if row is None:
        raise LedgerError("unknown account: " + str(ref))
    return row["id"], row["currency"]


def _prepare_entry(conn, tenant_id: str, memo: str, lines, idempotency_key, currency):
    cur = _currency(currency)
    if idempotency_key:
        key = str(idempotency_key)[:200]
        row = conn.execute("SELECT id FROM journal_entries WHERE tenant_id = ? AND idempotency_key = ?",
                           (tenant_id, key)).fetchone()
        if row is not None:
            return None, {"id": row["id"], "duplicate": True}
    if not isinstance(lines, list) or len(lines) < 2:
        raise LedgerError("a journal entry needs at least two lines")
    if len(lines) > 200:
        raise LedgerError("too many lines in one entry")
    total_debit = total_credit = 0
    resolved = []
    for ln in lines:
        if not isinstance(ln, dict):
            raise LedgerError("each line must be an object")
        debit = _cents(ln.get("debit_cents"), "debit_cents")
        credit = _cents(ln.get("credit_cents"), "credit_cents")
        if (debit == 0) == (credit == 0):
            raise LedgerError("each line must have exactly one of debit_cents or credit_cents > 0")
        aid, acct_cur = _resolve_account(conn, tenant_id, ln.get("account") or ln.get("account_id") or "")
        if acct_cur != cur:                                # POL-F101 currency separation
            raise LedgerError("account currency %s does not match entry currency %s" % (acct_cur, cur))
        total_debit += debit
        total_credit += credit
        resolved.append((aid, debit, credit))
    if total_debit != total_credit:
        raise LedgerError("entry is not balanced: debits %d != credits %d" % (total_debit, total_credit))
    return (cur, resolved, total_debit), None


def _insert_entry_in_tx(conn, tenant_id: str, memo: str, lines, idempotency_key, currency) -> dict:
    """Insert a validated balanced entry inside the caller's write transaction."""
    prepared, duplicate = _prepare_entry(conn, tenant_id, memo, lines, idempotency_key, currency)
    if duplicate is not None:
        return duplicate
    cur, resolved, total_debit = prepared
    entry_id = "je_" + secrets.token_hex(8)
    conn.execute("INSERT INTO journal_entries (id, tenant_id, memo, created_at, idempotency_key, currency) VALUES (?, ?, ?, ?, ?, ?)",
                 (entry_id, tenant_id, str(memo or "")[:300], _now(), (str(idempotency_key)[:200] if idempotency_key else None), cur))
    for aid, debit, credit in resolved:
        conn.execute("INSERT INTO journal_lines (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, ?)",
                     (entry_id, aid, debit, credit))
    return {"id": entry_id, "memo": str(memo or "")[:300], "total_cents": total_debit, "lines": len(resolved)}


def post_entry(conn, tenant_id: str, memo: str, lines: list[dict], idempotency_key: str | None = None,
               currency: str = "USD") -> dict:
    """Post a balanced journal entry (idempotent when a key is given — POL-F094)."""
    try:
        conn.execute("BEGIN IMMEDIATE")
        out = _insert_entry_in_tx(conn, tenant_id, memo, lines, idempotency_key, currency)
        conn.commit()
        return out
    except Exception:
        conn.rollback()
        raise


FINANCE_JOURNAL_ACTION = "finance.journal.post"


def post_approved_entry(conn, tenant_id: str, approval_id: str, requester: str, executor: str,
                        payload: dict, idempotency_key: str) -> dict:
    """Post a journal entry under a single-use approval bound to the exact
    payload. Consumption, the ledger write and the execution intent commit in
    one transaction (fails closed: a rejected entry leaves the approval usable)."""
    from . import approvals
    if not isinstance(payload, dict):
        raise LedgerError("approved journal payload must be an object")
    memo = payload.get("memo", "")
    lines = payload.get("lines")
    currency = payload.get("currency", "USD")
    conn.execute("BEGIN IMMEDIATE")
    try:
        def _do(c, _provider_key):
            return _insert_entry_in_tx(c, tenant_id, memo, lines, _provider_key, currency)
        out = approvals.execute_in_tx(
            conn, tenant_id, approval_id, FINANCE_JOURNAL_ACTION, payload, requester, executor,
            idempotency_key, _do)
        conn.commit()
        return out
    except Exception:
        conn.rollback()
        raise


def trial_balance(conn, tenant_id: str) -> dict:
    rows = conn.execute(
        "SELECT a.code, a.name, a.kind, a.currency, COALESCE(SUM(l.debit_cents), 0) AS debit, COALESCE(SUM(l.credit_cents), 0) AS credit "
        "FROM accounts a LEFT JOIN journal_lines l ON l.account_id = a.id "
        "AND l.entry_id IN (SELECT e.id FROM journal_entries e WHERE e.tenant_id = a.tenant_id) "   # POL-F093
        "WHERE a.tenant_id = ? GROUP BY a.id ORDER BY a.code", (tenant_id,)).fetchall()
    accounts = [{"code": r["code"], "name": r["name"], "kind": r["kind"], "currency": r["currency"],
                 "debit_cents": r["debit"], "credit_cents": r["credit"],
                 "balance_cents": r["debit"] - r["credit"]} for r in rows]
    # POL-F108: totals are reported per currency and never summed across currencies
    totals = {}
    for a in accounts:
        t = totals.setdefault(a["currency"], {"debit_cents": 0, "credit_cents": 0})
        t["debit_cents"] += a["debit_cents"]; t["credit_cents"] += a["credit_cents"]
    for t in totals.values():
        t["balanced"] = t["debit_cents"] == t["credit_cents"]
    if len(totals) == 1:
        c = next(iter(totals)); td, tc = totals[c]["debit_cents"], totals[c]["credit_cents"]
    elif not totals:
        td = tc = 0
    else:
        td = tc = None
    return {"accounts": accounts, "currency": list(totals), "totals_by_currency": totals,
            "total_debit_cents": td, "total_credit_cents": tc,
            "balanced": all(t["balanced"] for t in totals.values())}


def entries(conn, tenant_id: str, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        "SELECT e.id, e.memo, e.created_at, COALESCE(SUM(l.debit_cents), 0) AS total_cents "
        "FROM journal_entries e LEFT JOIN journal_lines l ON l.entry_id = e.id "
        "WHERE e.tenant_id = ? GROUP BY e.id ORDER BY e.created_at DESC, e.id LIMIT ?", (tenant_id, int(limit))).fetchall()
    return [dict(r) for r in rows]
