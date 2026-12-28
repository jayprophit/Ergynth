"""Stage 109A: consolidate the two Ergynth finance subsystems.

Canonical ledger: ``finance_ledger`` (migration 032, ``fin_*`` tables).
Legacy subsystem: ``capital`` (migration 031, ``capital_*`` tables) written by a
concurrent session. This module:

- adopts legacy capital journals/balances into the canonical double-entry ledger
  idempotently, preserving every legacy row untouched;
- verifies translated balances against the legacy balances and records a digest;
- makes legacy writes read-only once a tenant is adopted (new financial writes must
  use ``finance_ledger``), while leaving un-adopted tenants untouched.
"""
from __future__ import annotations

import hashlib
import json
import time

from .finance_ledger import FinanceError, _ensure_account_in_tx, _post_entry_in_tx, account_balance, trial_balance

ADOPTION_KIND = "legacy_capital_adoption"
SCOPE_TO_OWNER = {"business": "business", "individual": "personal"}
SCOPE_OWNER_ID = {"business": "legacy:business", "individual": "legacy:individual"}

_ACCOUNT_TYPE_BY_PREFIX = (
    ("cash", "asset"),
    ("bucket:", "asset"),
    ("position:", "asset"),
    ("liability:", "liability"),
    ("income:", "income"),
    ("expense:", "expense"),
    ("equity:", "equity"),
)


class ConsolidationError(FinanceError):
    pass


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def legacy_account_type(name: str) -> str:
    for prefix, account_type in _ACCOUNT_TYPE_BY_PREFIX:
        if name == prefix or name.startswith(prefix):
            return account_type
    raise ConsolidationError("unknown legacy capital account: " + str(name), "invalid_legacy_account")


def _tx(conn):
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


def _state_row(conn, tenant_id):
    return conn.execute("SELECT * FROM finance_consolidation_state WHERE tenant_id=?", (tenant_id,)).fetchone()


def is_adopted(conn, tenant_id) -> bool:
    return _state_row(conn, tenant_id) is not None


def assert_legacy_writable(conn, tenant_id):
    """Legacy capital subsystems become read-only after their tenant is adopted."""
    if _state_row(conn, tenant_id) is not None:
        raise ConsolidationError(
            "legacy capital ledger is read-only after consolidation; use finance_ledger", "legacy_read_only")


def _canonical_balance(conn, tenant_id, owner_type, owner_id, account_type, currency, purpose):
    row = conn.execute(
        "SELECT id FROM fin_accounts WHERE tenant_id=? AND owner_type=? AND owner_id=? AND account_type=? "
        "AND currency=? AND purpose=? AND restricted=0",
        (tenant_id, owner_type, owner_id, account_type, currency, purpose)).fetchone()
    if row is None:
        return None
    return account_balance(conn, row["id"], tenant_id)


def verify_consolidation(conn, tenant_id) -> dict:
    state = _state_row(conn, tenant_id)
    if state is None:
        return {"tenant_id": tenant_id, "adopted": False, "digest_valid": False, "balances_match": False}
    recomputed = _ledger_digest(conn, tenant_id)
    mismatches = []
    legacy_rows = conn.execute("SELECT * FROM capital_accounts WHERE tenant_id=? ORDER BY scope,name", (tenant_id,)).fetchall()
    for row in legacy_rows:
        scope = row["scope"]
        owner_type = SCOPE_TO_OWNER.get(scope)
        if owner_type is None:
            mismatches.append({"reason": "unknown_scope", "scope": scope, "name": row["name"]})
            continue
        account_type = legacy_account_type(row["name"])
        canonical = _canonical_balance(conn, tenant_id, owner_type, SCOPE_OWNER_ID[scope], account_type,
                                       row["currency"], row["name"])
        legacy = int(row["balance_minor"])
        expected = legacy if account_type in ("asset", "expense") else -legacy
        if (canonical or 0) != expected:
            mismatches.append({"scope": scope, "name": row["name"], "legacy_minor": legacy,
                               "canonical_natural_minor": canonical or 0, "expected_minor": expected})
    return {"tenant_id": tenant_id, "adopted": True, "digest_valid": recomputed == state["ledger_digest"],
            "balances_match": not mismatches, "mismatches": mismatches, "ledger_digest": recomputed}


def _ledger_digest(conn, tenant_id) -> str:
    rows = conn.execute(
        "SELECT e.idempotency_key, e.owner_type, e.owner_id, a.account_type, a.purpose, a.currency, "
        "p.direction, p.amount_minor FROM fin_journal_entries e "
        "JOIN fin_postings p ON p.entry_id = e.id JOIN fin_accounts a ON a.id = p.account_id "
        "WHERE e.tenant_id=? AND e.kind=? ORDER BY e.idempotency_key, a.purpose, a.account_type, p.direction, p.amount_minor",
        (tenant_id, ADOPTION_KIND)).fetchall()
    payload = [[r["idempotency_key"], r["owner_type"], r["owner_id"], r["account_type"], r["purpose"],
                r["currency"], r["direction"], int(r["amount_minor"])] for r in rows]
    return "sha256:" + hashlib.sha256(json.dumps(payload, separators=(",", ":")).encode()).hexdigest()


def adopt_legacy_capital(conn, tenant_id, *, now=None) -> dict:
    """Translate legacy capital journals into the canonical double-entry ledger.

    Idempotent: already-translated journals keep their original idempotency key and are
    not reposted. Legacy rows are never modified. Raises on any balance mismatch.
    """
    if not isinstance(tenant_id, str) or not tenant_id:
        raise ConsolidationError("tenant_id required", "invalid_request")
    state = _state_row(conn, tenant_id)
    if state is not None:
        verification = verify_consolidation(conn, tenant_id)
        return {"tenant_id": tenant_id, "already_adopted": True,
                "translated_journals": int(state["translated_journals"]),
                "ledger_digest": state["ledger_digest"], "verification": verification}
    journals = conn.execute("SELECT * FROM capital_journals WHERE tenant_id=? ORDER BY created_at, id",
                            (tenant_id,)).fetchall()
    trades = conn.execute("SELECT COUNT(*) FROM capital_trades WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
    policies = conn.execute("SELECT COUNT(*) FROM capital_policies WHERE tenant_id=?", (tenant_id,)).fetchone()[0]
    adopted_at = now or _now()
    account_map = {}
    translated = 0
    _tx(conn)
    try:
        for journal in journals:
            scope = journal["scope"]
            owner_type = SCOPE_TO_OWNER.get(scope)
            if owner_type is None:
                raise ConsolidationError("unknown legacy scope: " + str(scope), "invalid_legacy_scope")
            owner_id = SCOPE_OWNER_ID[scope]
            entries = conn.execute("SELECT account, amount_minor FROM capital_entries WHERE journal_id=? ORDER BY id",
                                   (journal["id"],)).fetchall()
            lines = []
            currency = None
            for entry in entries:
                amount = int(entry["amount_minor"])
                if amount == 0:
                    continue
                account_type = legacy_account_type(entry["account"])
                legacy_row = conn.execute(
                    "SELECT currency FROM capital_accounts WHERE tenant_id=? AND scope=? AND name=?",
                    (tenant_id, scope, entry["account"])).fetchone()
                account_currency = legacy_row["currency"] if legacy_row is not None else "GBP"
                acc = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, account_type,
                                            account_currency, entry["account"])
                currency = acc["currency"]
                lines.append({"account_id": acc["id"],
                              "direction": "debit" if amount > 0 else "credit",
                              "amount_minor": abs(amount)})
                account_map.setdefault(scope + "|" + entry["account"], {"account_type": account_type,
                                                                          "purpose": entry["account"]})
            if not lines:
                continue
            _post_entry_in_tx(conn, tenant_id, owner_type=owner_type, owner_id=owner_id,
                              idempotency_key="legacy-capital:" + journal["id"],
                              description=("legacy capital %s %s" % (journal["reference"], journal["memo"]))[:500],
                              lines=lines, kind=ADOPTION_KIND, now=journal["created_at"])
            translated += 1
        digest = _ledger_digest(conn, tenant_id)
        conn.execute("INSERT INTO finance_consolidation_state (tenant_id,status,legacy_journals,translated_journals,"
                     "legacy_trades,legacy_policies,account_map_json,ledger_digest,adopted_at,note) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?)",
                     (tenant_id, "adopted", len(journals), translated, int(trades), int(policies),
                      json.dumps(account_map, sort_keys=True), digest, adopted_at,
                      "canonical ledger is finance_ledger (032); capital_* rows preserved read-only"))
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    verification = verify_consolidation(conn, tenant_id)
    if not (verification["digest_valid"] and verification["balances_match"]):
        raise ConsolidationError("consolidation verification failed: " + json.dumps(verification["mismatches"])[:500],
                                 "consolidation_mismatch")
    return {"tenant_id": tenant_id, "already_adopted": False, "translated_journals": translated,
            "legacy_journals": len(journals), "legacy_trades": int(trades), "legacy_policies": int(policies),
            "ledger_digest": digest, "verification": verification,
            "canonical_trial_balance": trial_balance(conn, tenant_id)}
