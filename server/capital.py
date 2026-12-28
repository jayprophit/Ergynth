"""Deterministic simulated capital allocation and reinvestment engine.

All amounts are integer minor units (pence/cents); all trading is simulated.
No real financial positions, transfers, withdrawals or custody are performed.
"""
from __future__ import annotations

import json, secrets, time

from . import finance_consolidation as _finance_consolidation

SCOPES = ("business", "individual")
ALLOCATION_BUCKETS = ("business_expansion", "long_term_investment", "trading", "reserves",
                      "research_development", "owner_distribution", "retained_cash", "debt_reduction",
                      "marketing", "recruitment", "equipment", "infrastructure")
REINVEST_BUCKETS = ("business_reinvestment", "retained_investment", "additional_reserves",
                    "research_development", "owner_distribution", "debt_reduction", "marketing")


class CapitalError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _account_kind(name: str) -> str:
    if name.startswith("cash") or name.startswith("bucket:") or name.startswith("position:"):
        return "asset"
    if name.startswith("liability:"):
        return "liability"
    if name.startswith("income:"):
        return "income"
    if name.startswith("expense:"):
        return "expense"
    if name.startswith("equity:"):
        return "equity"
    raise CapitalError("unknown capital account: " + name)


def _check_scope(scope):
    if scope not in SCOPES:
        raise CapitalError("scope must be business or individual")


def _validate_bps(mapping, allowed, *, require_full=False):
    if not isinstance(mapping, dict) or not mapping:
        raise CapitalError("allocation mapping must be a non-empty object")
    clean = {}
    for k, v in mapping.items():
        if not isinstance(k, str) or k not in allowed:
            raise CapitalError("unsupported capital bucket: " + str(k)[:80])
        if type(v) is not int or v < 0 or v > 10000:
            raise CapitalError("allocation percentages must be integer basis points 0..10000")
        clean[k] = v
    total = sum(clean.values())
    if total > 10000 or (require_full and total != 10000):
        raise CapitalError("allocation basis points must sum to " + ("10000" if require_full else "at most 10000"))
    return clean


def distribute_minor(amount_minor: int, bps_map: dict) -> dict:
    """Exact integer allocation using largest-remainder; sum never exceeds amount."""
    if type(amount_minor) is not int or amount_minor < 0:
        raise CapitalError("amount must be non-negative integer minor units")
    total_bps = sum(bps_map.values())
    if total_bps > 10000:
        raise CapitalError("basis points exceed 10000")
    floors, remainders = {}, {}
    for k in sorted(bps_map):
        num = amount_minor * int(bps_map[k])
        floors[k] = num // 10000
        remainders[k] = num % 10000
    remaining = (amount_minor * total_bps) // 10000 - sum(floors.values())
    for k in sorted(remainders, key=lambda x: (-remainders[x], x))[:remaining]:
        floors[k] += 1
    return {k: floors[k] for k in sorted(floors)}


def _ensure_account(conn, tenant_id, scope, name, currency="GBP"):
    kind = _account_kind(name)
    row = conn.execute("SELECT * FROM capital_accounts WHERE tenant_id=? AND scope=? AND name=?", (tenant_id, scope, name)).fetchone()
    if row is None:
        conn.execute("INSERT INTO capital_accounts (tenant_id,scope,name,kind,currency,balance_minor) VALUES (?,?,?,?,?,0)",
                     (tenant_id, scope, name, kind, currency))
    return conn.execute("SELECT * FROM capital_accounts WHERE tenant_id=? AND scope=? AND name=?", (tenant_id, scope, name)).fetchone()


def _post_journal(conn, tenant_id, scope, entries, *, reference, idempotency_key, memo="", currency="GBP", allow_zero=False):
    _finance_consolidation.assert_legacy_writable(conn, tenant_id)
    if not isinstance(entries, list) or not entries:
        raise CapitalError("journal entries required")
    if sum(int(e["amount_minor"]) for e in entries) != 0:
        raise CapitalError("journal entries must sum to zero")
    if any(type(e["amount_minor"]) is not int for e in entries):
        raise CapitalError("journal amounts must be integer minor units")
    existing = conn.execute("SELECT id FROM capital_journals WHERE tenant_id=? AND scope=? AND idempotency_key=?",
                            (tenant_id, scope, idempotency_key)).fetchone()
    if existing is not None:
        raise CapitalError("duplicate journal idempotency key")
    jid = "cj_" + secrets.token_hex(8)
    conn.execute("INSERT INTO capital_journals (id,tenant_id,scope,reference,idempotency_key,memo,created_at) VALUES (?,?,?,?,?,?,?)",
                 (jid, tenant_id, scope, reference, idempotency_key, memo[:500], _now()))
    for e in entries:
        name = e["account"]; amt = int(e["amount_minor"])
        _ensure_account(conn, tenant_id, scope, name, currency)
        conn.execute("INSERT INTO capital_entries (id,journal_id,account,amount_minor) VALUES (?,?,?,?)",
                     ("ce_" + secrets.token_hex(8), jid, name, amt))
        conn.execute("UPDATE capital_accounts SET balance_minor = balance_minor + ? WHERE tenant_id=? AND scope=? AND name=?",
                     (amt, tenant_id, scope, name))
        row = conn.execute("SELECT kind,balance_minor FROM capital_accounts WHERE tenant_id=? AND scope=? AND name=?",
                           (tenant_id, scope, name)).fetchone()
        if row["kind"] == "asset" and int(row["balance_minor"]) < 0:
            raise CapitalError("negative asset balance prevented: " + name)
    return jid


def _audit(conn, tenant_id, scope, event, detail, idempotency_key=None):
    conn.execute("INSERT INTO capital_audit (id,tenant_id,scope,event,detail_json,idempotency_key,created_at) VALUES (?,?,?,?,?,?,?)",
                 ("ca_" + secrets.token_hex(8), tenant_id, scope, event, json.dumps(detail, sort_keys=True), idempotency_key, _now()))


def set_policy(conn, tenant_id, scope, *, allocation: dict, reinvestment: dict, currency: str = "GBP", enabled: bool = True) -> dict:
    _finance_consolidation.assert_legacy_writable(conn, tenant_id)
    _check_scope(scope)
    if not isinstance(currency, str) or not currency or len(currency) > 8:
        raise CapitalError("invalid currency")
    alloc = _validate_bps(allocation, ALLOCATION_BUCKETS, require_full=False)
    reinv = _validate_bps(reinvestment, REINVEST_BUCKETS, require_full=False)
    if not isinstance(enabled, bool) or not enabled:
        raise CapitalError("capital policy must be explicitly enabled")
    now = _now()
    try:
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT INTO capital_policies (tenant_id,scope,currency,allocation_json,reinvestment_json,enabled,updated_at) VALUES (?,?,?,?,?,1,?) "
                     "ON CONFLICT(tenant_id,scope) DO UPDATE SET currency=excluded.currency, allocation_json=excluded.allocation_json, reinvestment_json=excluded.reinvestment_json, enabled=1, updated_at=excluded.updated_at",
                     (tenant_id, scope, currency, json.dumps(alloc, sort_keys=True), json.dumps(reinv, sort_keys=True), now))
        _audit(conn, tenant_id, scope, "policy_set", {"allocation": alloc, "reinvestment": reinv, "currency": currency})
        conn.commit()
    except CapitalError:
        try: conn.rollback()
        except Exception: pass
        raise
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise CapitalError("policy persistence failed: " + type(exc).__name__) from exc
    return {"tenant_id": tenant_id, "scope": scope, "currency": currency, "allocation": alloc,
            "reinvestment": reinv, "enabled": True, "updated_at": now}


def get_policy(conn, tenant_id, scope):
    _check_scope(scope)
    row = conn.execute("SELECT * FROM capital_policies WHERE tenant_id=? AND scope=?", (tenant_id, scope)).fetchone()
    if row is None:
        raise CapitalError("no capital policy configured")
    return {"tenant_id": tenant_id, "scope": scope, "currency": row["currency"],
            "allocation": json.loads(row["allocation_json"]), "reinvestment": json.loads(row["reinvestment_json"]),
            "enabled": bool(row["enabled"]), "updated_at": row["updated_at"]}


def record_earnings(conn, tenant_id, scope, *, revenue_minor: int, expenses_minor: int = 0,
                    tax_minor: int = 0, protected_reserves_minor: int = 0,
                    protected_operating_minor: int = 0, idempotency_key: str, memo: str = "") -> dict:
    _check_scope(scope)
    for name, val in (("revenue_minor", revenue_minor), ("expenses_minor", expenses_minor), ("tax_minor", tax_minor),
                      ("protected_reserves_minor", protected_reserves_minor), ("protected_operating_minor", protected_operating_minor)):
        if type(val) is not int or val < 0:
            raise CapitalError(name + " must be non-negative integer minor units")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise CapitalError("idempotency_key required")
    policy = get_policy(conn, tenant_id, scope)
    deductions = expenses_minor + tax_minor + protected_reserves_minor + protected_operating_minor
    if revenue_minor < deductions:
        raise CapitalError("insufficient funds: revenue does not cover expenses and protected amounts")
    available = revenue_minor - deductions
    allocations = distribute_minor(available, policy["allocation"])
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT detail_json FROM capital_audit WHERE tenant_id=? AND scope=? AND idempotency_key=? AND event='earnings_recorded'",
                                (tenant_id, scope, idempotency_key)).fetchone()
        if existing is not None:
            conn.rollback(); return json.loads(existing["detail_json"])
        entries = [
            {"account": "cash", "amount_minor": revenue_minor},
            {"account": "income:revenue", "amount_minor": -revenue_minor},
        ]
        if expenses_minor:
            entries += [{"account": "expense:operating_expenses", "amount_minor": expenses_minor},
                        {"account": "cash", "amount_minor": -expenses_minor}]
        if tax_minor:
            entries += [{"account": "expense:tax_provision", "amount_minor": tax_minor},
                        {"account": "liability:tax_reserve", "amount_minor": -tax_minor}]
        if protected_reserves_minor:
            entries += [{"account": "expense:protected_reserves", "amount_minor": protected_reserves_minor},
                        {"account": "liability:protected_reserves", "amount_minor": -protected_reserves_minor}]
        if protected_operating_minor:
            entries += [{"account": "expense:protected_operating", "amount_minor": protected_operating_minor},
                        {"account": "cash", "amount_minor": -protected_operating_minor}]
        _post_journal(conn, tenant_id, scope, entries, reference="earnings:" + idempotency_key,
                      idempotency_key=idempotency_key + ":earnings", memo=memo or "Business earnings and protected provisions", currency=policy["currency"])
        alloc_entries = []
        for bucket in sorted(allocations):
            amt = allocations[bucket]
            if amt:
                alloc_entries += [{"account": "bucket:" + bucket, "amount_minor": amt},
                                  {"account": "cash", "amount_minor": -amt}]
        if alloc_entries:
            _post_journal(conn, tenant_id, scope, alloc_entries, reference="allocation:" + idempotency_key,
                          idempotency_key=idempotency_key + ":allocation", memo="Owner-allocated available surplus", currency=policy["currency"])
        result = {"schema": "ergynth.capital.earnings/v1", "tenant_id": tenant_id, "scope": scope,
                  "idempotency_key": idempotency_key, "currency": policy["currency"],
                  "revenue_minor": revenue_minor, "expenses_minor": expenses_minor, "tax_minor": tax_minor,
                  "protected_reserves_minor": protected_reserves_minor,
                  "protected_operating_minor": protected_operating_minor,
                  "available_surplus_minor": available, "allocations_minor": allocations,
                  "allocated_total_minor": sum(allocations.values()),
                  "unallocated_surplus_minor": available - sum(allocations.values()),
                  "reinvestment": False, "simulated": True}
        _audit(conn, tenant_id, scope, "earnings_recorded", result, idempotency_key=idempotency_key)
        conn.commit()
        return result
    except CapitalError:
        try: conn.rollback()
        except Exception: pass
        raise
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise CapitalError("earnings transaction failed: " + type(exc).__name__) from exc


def simulate_trade(conn, tenant_id, scope, *, asset: str, principal_minor: int, gross_gain_minor: int,
                   fees_minor: int, idempotency_key: str, memo: str = "") -> dict:
    _check_scope(scope)
    if not isinstance(asset, str) or not asset.strip() or len(asset) > 80:
        raise CapitalError("asset identifier required")
    for name, val in (("principal_minor", principal_minor), ("fees_minor", fees_minor)):
        if type(val) is not int or val < 0:
            raise CapitalError(name + " must be non-negative integer minor units")
    if type(gross_gain_minor) is not int:
        raise CapitalError("gross_gain_minor must be integer minor units")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise CapitalError("idempotency_key required")
    policy = get_policy(conn, tenant_id, scope)
    net = gross_gain_minor - fees_minor
    if net < 0 and principal_minor + net < 0:
        raise CapitalError("loss exceeds allocated principal")
    try:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute("SELECT * FROM capital_trades WHERE tenant_id=? AND scope=? AND idempotency_key=?",
                                (tenant_id, scope, idempotency_key)).fetchone()
        if existing is not None:
            conn.rollback()
            return {"schema": "ergynth.capital.trade-simulation/v1", "tenant_id": tenant_id, "scope": scope,
                    "trade_id": existing["id"], "asset": existing["asset"], "principal_minor": existing["principal_minor"],
                    "gross_gain_minor": existing["gross_gain_minor"], "fees_minor": existing["fees_minor"],
                    "net_minor": existing["net_minor"], "distributions_minor": json.loads(existing["distributions_json"]),
                    "principal_preserved_minor": existing["principal_minor"], "loss_distributed": False,
                    "simulated": True, "duplicate": True}
        trading = conn.execute("SELECT balance_minor FROM capital_accounts WHERE tenant_id=? AND scope=? AND name='bucket:trading'",
                               (tenant_id, scope)).fetchone()
        available = int(trading["balance_minor"]) if trading else 0
        if available < principal_minor:
            raise CapitalError("insufficient trading bucket capital")
        trade_id = "ct_" + secrets.token_hex(8)
        pos = "position:" + asset
        # Open position: move principal within assets; no P&L yet.
        _post_journal(conn, tenant_id, scope,
                      [{"account": pos, "amount_minor": principal_minor},
                       {"account": "bucket:trading", "amount_minor": -principal_minor}],
                      reference="trade-open:" + idempotency_key, idempotency_key=idempotency_key + ":open",
                      memo=memo or "Simulated trade open", currency=policy["currency"])
        settle_entries = []
        if net > 0:
            settle_entries = [{"account": "bucket:trading", "amount_minor": principal_minor + net},
                              {"account": pos, "amount_minor": -principal_minor},
                              {"account": "income:realised_gains", "amount_minor": -net}]
        elif net < 0:
            settle_entries = [{"account": "bucket:trading", "amount_minor": principal_minor + net},
                              {"account": "expense:realised_losses", "amount_minor": -net},
                              {"account": pos, "amount_minor": -principal_minor}]
        else:
            settle_entries = [{"account": "bucket:trading", "amount_minor": principal_minor},
                              {"account": pos, "amount_minor": -principal_minor}]
        _post_journal(conn, tenant_id, scope, settle_entries, reference="trade-settle:" + idempotency_key,
                      idempotency_key=idempotency_key + ":settle", memo="Simulated trade settlement", currency=policy["currency"])
        distributions = {}
        if net > 0:
            distributions = distribute_minor(net, policy["reinvestment"])
            dist_entries = []
            for bucket in sorted(distributions):
                amt = distributions[bucket]
                if amt:
                    dist_entries += [{"account": "bucket:" + bucket, "amount_minor": amt},
                                     {"account": "bucket:trading", "amount_minor": -amt}]
            if dist_entries:
                _post_journal(conn, tenant_id, scope, dist_entries, reference="reinvest:" + idempotency_key,
                              idempotency_key=idempotency_key + ":reinvest", memo="Realised profit reinvestment allocation",
                              currency=policy["currency"])
        conn.execute("INSERT INTO capital_trades (id,tenant_id,scope,asset,principal_minor,gross_gain_minor,fees_minor,net_minor,distributions_json,idempotency_key,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (trade_id, tenant_id, scope, asset, principal_minor, gross_gain_minor, fees_minor, net,
                      json.dumps(distributions, sort_keys=True), idempotency_key, _now()))
        result = {"schema": "ergynth.capital.trade-simulation/v1", "tenant_id": tenant_id, "scope": scope,
                  "trade_id": trade_id, "asset": asset, "principal_minor": principal_minor,
                  "gross_gain_minor": gross_gain_minor, "fees_minor": fees_minor, "net_minor": net,
                  "distributions_minor": distributions, "principal_preserved_minor": principal_minor,
                  "loss_distributed": False, "simulated": True, "duplicate": False}
        _audit(conn, tenant_id, scope, "trade_simulated", result, idempotency_key=idempotency_key)
        conn.commit()
        return result
    except CapitalError:
        try: conn.rollback()
        except Exception: pass
        raise
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        raise CapitalError("trade simulation failed: " + type(exc).__name__) from exc


def summary(conn, tenant_id, scope) -> dict:
    _check_scope(scope)
    rows = conn.execute("SELECT name,kind,balance_minor FROM capital_accounts WHERE tenant_id=? AND scope=? ORDER BY name",
                        (tenant_id, scope)).fetchall()
    balances = {r["name"]: int(r["balance_minor"]) for r in rows}
    assets = sum(int(r["balance_minor"]) for r in rows if r["kind"] == "asset")
    liabilities = -sum(int(r["balance_minor"]) for r in rows if r["kind"] == "liability")
    income = -sum(int(r["balance_minor"]) for r in rows if r["kind"] == "income")
    expenses = sum(int(r["balance_minor"]) for r in rows if r["kind"] == "expense")
    equity_signed = sum(int(r["balance_minor"]) for r in rows if r["kind"] == "equity")
    trial_balance = sum(balances.values())
    buckets = {k.split(":", 1)[1]: v for k, v in balances.items() if k.startswith("bucket:")}
    policy = None
    try: policy = get_policy(conn, tenant_id, scope)
    except CapitalError: pass
    return {"schema": "ergynth.capital.summary/v1", "tenant_id": tenant_id, "scope": scope,
            "balances_minor": balances, "buckets_minor": buckets,
            "balance_sheet": {"assets_minor": assets, "liabilities_minor": liabilities,
                              "equity_minor": assets - liabilities},
            "profit_and_loss": {"income_minor": income, "expenses_minor": expenses,
                                "net_income_minor": income - expenses},
            "trial_balance_sum_minor": trial_balance, "balanced": trial_balance == 0,
            "policy": policy, "simulated": True}


def list_trades(conn, tenant_id, scope, limit=100):
    _check_scope(scope)
    rows = conn.execute("SELECT * FROM capital_trades WHERE tenant_id=? AND scope=? ORDER BY created_at DESC LIMIT ?",
                        (tenant_id, scope, min(int(limit), 500))).fetchall()
    return [{"id": r["id"], "asset": r["asset"], "principal_minor": r["principal_minor"],
             "gross_gain_minor": r["gross_gain_minor"], "fees_minor": r["fees_minor"], "net_minor": r["net_minor"],
             "distributions_minor": json.loads(r["distributions_json"]), "created_at": r["created_at"]} for r in rows]
