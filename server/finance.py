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


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def create_account(conn, tenant_id: str, code: str, name: str, kind: str) -> dict:
    code = str(code or "").strip()[:20]
    name = str(name or "").strip()[:120]
    if not code or not name:
        raise LedgerError("account code and name are required")
    if kind not in KINDS:
        raise LedgerError("kind must be one of: " + ", ".join(KINDS))
    aid = "ac_" + secrets.token_hex(6)
    try:
        conn.execute("INSERT INTO accounts (id, tenant_id, code, name, kind, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                     (aid, tenant_id, code, name, kind, _now()))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        if "UNIQUE" in str(exc).upper():
            raise LedgerError("an account with code %r already exists" % code) from exc
        raise
    return {"id": aid, "code": code, "name": name, "kind": kind}


def list_accounts(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, code, name, kind FROM accounts WHERE tenant_id = ? ORDER BY code", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def _resolve_account(conn, tenant_id: str, ref: str) -> str:
    row = conn.execute("SELECT id FROM accounts WHERE tenant_id = ? AND (id = ? OR code = ?)", (tenant_id, ref, ref)).fetchone()
    if row is None:
        raise LedgerError("unknown account: " + str(ref))
    return row["id"]


def post_entry(conn, tenant_id: str, memo: str, lines: list[dict]) -> dict:
    """Post a balanced journal entry. Each line: {account, debit_cents?|credit_cents?}."""
    if not isinstance(lines, list) or len(lines) < 2:
        raise LedgerError("a journal entry needs at least two lines")
    if len(lines) > 200:
        raise LedgerError("too many lines in one entry")
    total_debit = total_credit = 0
    resolved = []
    for ln in lines:
        if not isinstance(ln, dict):
            raise LedgerError("each line must be an object")
        debit = int(ln.get("debit_cents") or 0)
        credit = int(ln.get("credit_cents") or 0)
        if debit < 0 or credit < 0:
            raise LedgerError("amounts cannot be negative")
        if (debit == 0) == (credit == 0):
            raise LedgerError("each line must have exactly one of debit_cents or credit_cents > 0")
        aid = _resolve_account(conn, tenant_id, ln.get("account") or ln.get("account_id") or "")
        total_debit += debit
        total_credit += credit
        resolved.append((aid, debit, credit))
    if total_debit != total_credit:
        raise LedgerError("entry is not balanced: debits %d != credits %d" % (total_debit, total_credit))
    entry_id = "je_" + secrets.token_hex(8)
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO journal_entries (id, tenant_id, memo, created_at) VALUES (?, ?, ?, ?)",
                     (entry_id, tenant_id, str(memo or "")[:300], _now()))
        for aid, debit, credit in resolved:
            conn.execute("INSERT INTO journal_lines (entry_id, account_id, debit_cents, credit_cents) VALUES (?, ?, ?, ?)",
                         (entry_id, aid, debit, credit))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"id": entry_id, "memo": str(memo or "")[:300], "total_cents": total_debit, "lines": len(resolved)}


def trial_balance(conn, tenant_id: str) -> dict:
    rows = conn.execute(
        "SELECT a.code, a.name, a.kind, COALESCE(SUM(l.debit_cents), 0) AS debit, COALESCE(SUM(l.credit_cents), 0) AS credit "
        "FROM accounts a LEFT JOIN journal_lines l ON l.account_id = a.id "
        "LEFT JOIN journal_entries e ON e.id = l.entry_id AND e.tenant_id = a.tenant_id "
        "WHERE a.tenant_id = ? GROUP BY a.id ORDER BY a.code", (tenant_id,)).fetchall()
    accounts = [{"code": r["code"], "name": r["name"], "kind": r["kind"],
                 "debit_cents": r["debit"], "credit_cents": r["credit"],
                 "balance_cents": r["debit"] - r["credit"]} for r in rows]
    td = sum(a["debit_cents"] for a in accounts)
    tc = sum(a["credit_cents"] for a in accounts)
    return {"accounts": accounts, "total_debit_cents": td, "total_credit_cents": tc, "balanced": td == tc}


def entries(conn, tenant_id: str, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        "SELECT e.id, e.memo, e.created_at, COALESCE(SUM(l.debit_cents), 0) AS total_cents "
        "FROM journal_entries e LEFT JOIN journal_lines l ON l.entry_id = e.id "
        "WHERE e.tenant_id = ? GROUP BY e.id ORDER BY e.created_at DESC, e.id LIMIT ?", (tenant_id, int(limit))).fetchall()
    return [dict(r) for r in rows]
