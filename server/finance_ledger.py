"""Stage 109: tenant-scoped double-entry finance ledger, capital allocation and simulated trading.

Foundations for Aetherius Finance inside Ergynth:
- precise integer minor-unit money (no binary floating point for balances);
- chart of accounts separated by owner (business / personal / customer / merchant);
- append-only journal entries balanced per currency, with compensating reversals;
- idempotent posting and trade submission, tenant isolation, ownership scope checks;
- conservative available-surplus and policy allocation (versioned policies, zero live
  allocation by default, protected restricted accounts never counted as investable);
- fully simulated paper trading with fees, slippage, average-cost realised P&L and
  independent deterministic risk limits (kill switch, position/exposure/order/daily loss);
- reinvestment of realised profit only, at most once per trade (unique constraint).

Everything here is simulation/accounting software. It never places real orders,
transfers real funds or grants withdrawal authority.
"""
from __future__ import annotations

import contextlib
import json
import secrets
import sqlite3
from decimal import Decimal, ROUND_HALF_UP

OWNER_TYPES = ("business", "personal", "customer", "merchant")
ACCOUNT_TYPES = ("asset", "liability", "equity", "income", "expense")
DEBIT_NORMAL = ("asset", "expense")
MINOR_SCALE = 100          # 2 decimal minor units for the default currency set
MICROS = 1_000_000
REINVEST_BUCKETS = ("business_expansion", "new_business", "equipment", "inventory", "workforce",
                    "marketing", "research_development", "infrastructure", "debt_reduction",
                    "reserves", "long_term_investment", "trading_capital", "owner_distribution",
                    "personal_wealth")
POLICY_MODES = ("simulation", "manual", "research", "advisory", "backtest", "paper", "shadow",
                "approval", "policy_automation", "emergency_stop")


class FinanceError(ValueError):
    def __init__(self, message, code="finance_error"):
        super().__init__(message)
        self.code = code


def _now():
    import time
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _dec(value):
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise FinanceError("boolean is not an amount", "invalid_amount")
    return Decimal(str(value))


def money_to_minor(value, decimals: int = 2) -> int:
    d = _dec(value)
    q = Decimal(1).scaleb(-decimals)
    return int((d * (Decimal(10) ** decimals)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def minor_to_money(minor: int, decimals: int = 2) -> str:
    if isinstance(minor, bool) or not isinstance(minor, int):
        raise FinanceError("minor units must be an integer", "invalid_amount")
    q = Decimal(minor) / (Decimal(10) ** decimals)
    return str(q.quantize(Decimal(1).scaleb(-decimals)))


def _int_positive(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise FinanceError(name + " must be a positive integer", "invalid_amount")
    return value


@contextlib.contextmanager
def _tx(conn):
    """Serialised write transaction; commits any pending work first."""
    if conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise


# ---------------------------------------------------------------- accounts

def _account_row(conn, account_id, tenant_id=None):
    row = conn.execute("SELECT * FROM fin_accounts WHERE id=?", (account_id,)).fetchone()
    if row is None or (tenant_id is not None and row["tenant_id"] != tenant_id):
        raise FinanceError("unknown account: " + str(account_id), "unknown_account")
    return dict(row)


def _account_dict(row):
    return {k: row[k] for k in ("id", "tenant_id", "owner_type", "owner_id", "account_type",
                                "currency", "purpose", "restricted", "mode")}


def create_account(conn, tenant_id, owner_type, owner_id, account_type, currency, *,
                   purpose="available", restricted=False, mode="simulation", now=None):
    if not tenant_id or not owner_id:
        raise FinanceError("tenant_id and owner_id required", "invalid_account")
    if owner_type not in OWNER_TYPES:
        raise FinanceError("invalid owner_type", "invalid_account")
    if account_type not in ACCOUNT_TYPES:
        raise FinanceError("invalid account_type", "invalid_account")
    if not isinstance(currency, str) or not (3 <= len(currency) <= 8):
        raise FinanceError("invalid currency", "invalid_account")
    if mode not in ("simulation", "live"):
        raise FinanceError("invalid mode", "invalid_account")
    if mode == "live":
        raise FinanceError("live financial accounts are not authorised in this stage", "live_not_authorised")
    restricted_int = 1 if restricted else 0
    row = conn.execute(
        "SELECT * FROM fin_accounts WHERE tenant_id=? AND owner_type=? AND owner_id=? AND account_type=? "
        "AND purpose=? AND currency=? AND restricted=?",
        (tenant_id, owner_type, owner_id, account_type, purpose, currency, restricted_int)).fetchone()
    if row is not None:
        return _account_dict(dict(row))
    account_id = "fina_" + secrets.token_hex(8)
    conn.execute("INSERT INTO fin_accounts (id,tenant_id,owner_type,owner_id,account_type,currency,purpose,restricted,mode,created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (account_id, tenant_id, owner_type, owner_id, account_type, currency, purpose,
                  restricted_int, mode, now or _now()))
    conn.commit()
    return _account_dict(_account_row(conn, account_id))


def account_balance(conn, account_id, tenant_id=None) -> int:
    """Signed balance in natural convention: assets/expenses debit-positive, others credit-positive."""
    row = _account_row(conn, account_id, tenant_id)
    sums = conn.execute(
        "SELECT COALESCE(SUM(CASE WHEN direction='debit' THEN amount_minor ELSE 0 END),0) AS d, "
        "COALESCE(SUM(CASE WHEN direction='credit' THEN amount_minor ELSE 0 END),0) AS c "
        "FROM fin_postings WHERE account_id=?", (account_id,)).fetchone()
    d, c = int(sums["d"]), int(sums["c"])
    return d - c if row["account_type"] in DEBIT_NORMAL else c - d


def cash_balances(conn, tenant_id, owner_type, owner_id, currency):
    """Split cash-like asset accounts into available and protected (restricted/reserve/tax/payroll)."""
    rows = conn.execute(
        "SELECT * FROM fin_accounts WHERE tenant_id=? AND owner_type=? AND owner_id=? AND currency=? "
        "AND account_type='asset' AND purpose IN ('cash','available','reserve','tax','payroll') "
        "ORDER BY id", (tenant_id, owner_type, owner_id, currency)).fetchall()
    available = protected = 0
    for r in rows:
        bal = account_balance(conn, r["id"], tenant_id)
        if r["restricted"] or r["purpose"] in ("reserve", "tax", "payroll"):
            protected += bal
        else:
            available += bal
    return {"available_minor": available, "protected_minor": protected}


# ---------------------------------------------------------------- journal

def _normalise_lines(lines):
    out = []
    for line in lines or []:
        if not isinstance(line, dict):
            raise FinanceError("line must be object", "invalid_line")
        direction = line.get("direction")
        if direction not in ("debit", "credit"):
            raise FinanceError("direction must be debit or credit", "invalid_line")
        amount = _int_positive(line.get("amount_minor"), "amount_minor")
        account_id = line.get("account_id")
        if not isinstance(account_id, str) or not account_id:
            raise FinanceError("account_id required", "invalid_line")
        out.append((account_id, direction, amount))
    if len(out) < 2:
        raise FinanceError("at least two lines required", "unbalanced_entry")
    return sorted(out)


def _post_entry_in_tx(conn, tenant_id, *, owner_type, owner_id, idempotency_key, description,
                      lines, kind="journal", extra_owners=None, now=None):
    norm = _normalise_lines(lines)
    accounts = {}
    for account_id, _, _ in norm:
        if account_id not in accounts:
            accounts[account_id] = _account_row(conn, account_id, tenant_id)
    allowed_owners = {(owner_type, owner_id)} | set(extra_owners or [])
    currencies = set()
    for account_id, _, _ in norm:
        acc = accounts[account_id]
        if (acc["owner_type"], acc["owner_id"]) not in allowed_owners:
            raise FinanceError("cross-owner posting requires an explicit authorised distribution", "owner_scope")
        currencies.add(acc["currency"])
    if len(currencies) != 1:
        raise FinanceError("entry lines must share one currency", "currency_mismatch")
    debits = sum(a for _, d, a in norm if d == "debit")
    credits = sum(a for _, d, a in norm if d == "credit")
    if debits != credits:
        raise FinanceError("entry is not balanced: debit %d credit %d" % (debits, credits), "unbalanced_entry")
    existing = conn.execute("SELECT * FROM fin_journal_entries WHERE tenant_id=? AND idempotency_key=?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing is not None:
        rows = conn.execute("SELECT account_id,direction,amount_minor FROM fin_postings WHERE entry_id=? ORDER BY account_id,direction,amount_minor",
                            (existing["id"],)).fetchall()
        stored = sorted((r["account_id"], r["direction"], int(r["amount_minor"])) for r in rows)
        if stored == norm and existing["kind"] == kind:
            return {"entry_id": existing["id"], "duplicate_suppressed": True, "debit_total_minor": debits,
                    "currency": next(iter(currencies)), "postings": [list(x) for x in norm]}
        raise FinanceError("conflicting journal entry for idempotency key " + str(idempotency_key), "conflict")
    entry_id = "finj_" + secrets.token_hex(8)
    created = now or _now()
    conn.execute("INSERT INTO fin_journal_entries (id,tenant_id,owner_type,owner_id,kind,idempotency_key,description,reversal_of,created_at) "
                 "VALUES (?,?,?,?,?,?,?,'',?)",
                 (entry_id, tenant_id, owner_type, owner_id, kind, idempotency_key, str(description or "")[:500], created))
    for account_id, direction, amount in norm:
        conn.execute("INSERT INTO fin_postings (entry_id,tenant_id,account_id,direction,amount_minor,created_at) VALUES (?,?,?,?,?,?)",
                     (entry_id, tenant_id, account_id, direction, amount, created))
    return {"entry_id": entry_id, "duplicate_suppressed": False, "debit_total_minor": debits,
            "currency": next(iter(currencies)), "postings": [list(x) for x in norm]}


def post_entry(conn, tenant_id, *, owner_type, owner_id, idempotency_key, description, lines,
               kind="journal", now=None):
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise FinanceError("idempotency_key required", "invalid_request")
    with _tx(conn):
        return _post_entry_in_tx(conn, tenant_id, owner_type=owner_type, owner_id=owner_id,
                                 idempotency_key=idempotency_key, description=description,
                                 lines=lines, kind=kind, now=now)


def reverse_entry(conn, tenant_id, *, entry_id, idempotency_key, reason="reversal", now=None):
    entry = conn.execute("SELECT * FROM fin_journal_entries WHERE id=? AND tenant_id=?",
                         (entry_id, tenant_id)).fetchone()
    if entry is None:
        raise FinanceError("unknown entry: " + str(entry_id), "unknown_entry")
    rows = conn.execute("SELECT account_id,direction,amount_minor FROM fin_postings WHERE entry_id=?",
                        (entry_id,)).fetchall()
    if not rows:
        raise FinanceError("entry has no postings", "invalid_entry")
    lines = [{"account_id": r["account_id"],
              "direction": "credit" if r["direction"] == "debit" else "debit",
              "amount_minor": int(r["amount_minor"])} for r in rows]
    with _tx(conn):
        res = _post_entry_in_tx(conn, tenant_id, owner_type=entry["owner_type"], owner_id=entry["owner_id"],
                                idempotency_key=idempotency_key,
                                description="reversal of %s: %s" % (entry_id, reason),
                                lines=lines, kind="reversal", now=now)
        if res["entry_id"] and not res["duplicate_suppressed"]:
            conn.execute("UPDATE fin_journal_entries SET reversal_of=? WHERE id=?", (entry_id, res["entry_id"]))
        return res


def owner_distribution(conn, tenant_id, *, from_owner_id, to_owner_id, currency, amount_minor,
                       idempotency_key, description="authorised owner distribution", now=None):
    """Explicit, recorded distribution from a business owner to a personal owner."""
    _int_positive(amount_minor, "amount_minor")
    if from_owner_id == to_owner_id:
        raise FinanceError("distribution requires distinct owners", "invalid_request")
    for owner_id in (from_owner_id, to_owner_id):
        if conn.execute("SELECT 1 FROM tenants WHERE id=?", (tenant_id,)).fetchone() is None:
            raise FinanceError("tenant not found", "unknown_tenant")
    with _tx(conn):
        biz_cash = _ensure_account_in_tx(conn, tenant_id, "business", from_owner_id, "asset", currency, "cash")
        biz_eq = _ensure_account_in_tx(conn, tenant_id, "business", from_owner_id, "equity", currency, "owner_distributions")
        per_cash = _ensure_account_in_tx(conn, tenant_id, "personal", to_owner_id, "asset", currency, "cash")
        per_eq = _ensure_account_in_tx(conn, tenant_id, "personal", to_owner_id, "equity", currency, "owner_contributions")
        if account_balance(conn, biz_cash["id"], tenant_id) < amount_minor:
            raise FinanceError("insufficient available business cash", "insufficient_funds")
        lines = [
            {"account_id": biz_eq["id"], "direction": "debit", "amount_minor": amount_minor},
            {"account_id": biz_cash["id"], "direction": "credit", "amount_minor": amount_minor},
            {"account_id": per_cash["id"], "direction": "debit", "amount_minor": amount_minor},
            {"account_id": per_eq["id"], "direction": "credit", "amount_minor": amount_minor},
        ]
        res = _post_entry_in_tx(conn, tenant_id, owner_type="business", owner_id=from_owner_id,
                                idempotency_key=idempotency_key, description=description, lines=lines,
                                kind="owner_distribution",
                                extra_owners=(("personal", to_owner_id),), now=now)
        return res


def _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, account_type, currency, purpose,
                          restricted=False):
    restricted_int = 1 if restricted else 0
    row = conn.execute("SELECT * FROM fin_accounts WHERE tenant_id=? AND owner_type=? AND owner_id=? AND account_type=? "
                       "AND purpose=? AND currency=? AND restricted=?",
                       (tenant_id, owner_type, owner_id, account_type, purpose, currency, restricted_int)).fetchone()
    if row is not None:
        return _account_dict(dict(row))
    account_id = "fina_" + secrets.token_hex(8)
    conn.execute("INSERT INTO fin_accounts (id,tenant_id,owner_type,owner_id,account_type,currency,purpose,restricted,mode,created_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (account_id, tenant_id, owner_type, owner_id, account_type, currency, purpose,
                  restricted_int, "simulation", _now()))
    return _account_dict(_account_row(conn, account_id))


# ---------------------------------------------------------------- reports

def trial_balance(conn, tenant_id):
    rows = conn.execute(
        "SELECT a.currency, p.direction, SUM(p.amount_minor) AS total FROM fin_postings p "
        "JOIN fin_accounts a ON a.id = p.account_id WHERE p.tenant_id=? GROUP BY a.currency, p.direction",
        (tenant_id,)).fetchall()
    per_currency = {}
    for r in rows:
        c = per_currency.setdefault(r["currency"], {"debit_minor": 0, "credit_minor": 0})
        c["debit_minor" if r["direction"] == "debit" else "credit_minor"] += int(r["total"])
    for c in per_currency.values():
        c["balanced"] = c["debit_minor"] == c["credit_minor"]
    return {"schema": "ergynth.fin-trial-balance/v1", "tenant_id": tenant_id,
            "per_currency": per_currency,
            "balanced": all(c["balanced"] for c in per_currency.values())}


def financial_statement(conn, tenant_id, owner_type, owner_id):
    accounts = conn.execute("SELECT * FROM fin_accounts WHERE tenant_id=? AND owner_type=? AND owner_id=?",
                            (tenant_id, owner_type, owner_id)).fetchall()
    totals = {t: {} for t in ACCOUNT_TYPES}
    for a in accounts:
        bal = account_balance(conn, a["id"], tenant_id)
        bucket = totals[a["account_type"]]
        bucket[a["currency"]] = bucket.get(a["currency"], 0) + bal
    for currency in set().union(*[set(v) for v in totals.values()]):
        assets = totals["asset"].get(currency, 0)
        liabilities = totals["liability"].get(currency, 0)
        equity = totals["equity"].get(currency, 0)
        income = totals["income"].get(currency, 0)
        expense = totals["expense"].get(currency, 0)
        totals.setdefault("_net_profit", {})[currency] = income - expense
        totals.setdefault("_net_worth", {})[currency] = assets - liabilities
    return {"schema": "ergynth.fin-statement/v1", "tenant_id": tenant_id, "owner_type": owner_type,
            "owner_id": owner_id,
            "assets": totals["asset"], "liabilities": totals["liability"], "equity": totals["equity"],
            "income": totals["income"], "expenses": totals["expense"],
            "net_profit": totals.get("_net_profit", {}), "net_worth": totals.get("_net_worth", {})}


# ---------------------------------------------------------------- allocation policies

def _validate_buckets(buckets):
    if not isinstance(buckets, list) or not buckets:
        raise FinanceError("buckets required", "invalid_policy")
    seen = set()
    clean = []
    total_bps = 0
    for b in buckets:
        if not isinstance(b, dict):
            raise FinanceError("bucket must be object", "invalid_policy")
        name = b.get("bucket")
        if name not in REINVEST_BUCKETS:
            raise FinanceError("unknown allocation bucket: " + str(name), "invalid_policy")
        if name in seen:
            raise FinanceError("duplicate bucket: " + name, "invalid_policy")
        seen.add(name)
        bps = b.get("bps", 0)
        if isinstance(bps, bool) or not isinstance(bps, int) or bps < 0 or bps > 10000:
            raise FinanceError("bps must be integer 0..10000", "invalid_policy")
        fixed = b.get("fixed_minor", 0)
        if isinstance(fixed, bool) or not isinstance(fixed, int) or fixed < 0:
            raise FinanceError("fixed_minor must be integer >= 0", "invalid_policy")
        total_bps += bps
        clean.append({"bucket": name, "bps": bps, "fixed_minor": fixed})
    if total_bps > 10000:
        raise FinanceError("bucket percentages exceed 100%", "invalid_policy")
    return clean


def create_policy(conn, tenant_id, *, owner_type, owner_id, buckets, created_by,
                  mode="simulation", max_total_minor=None, live_bps=0, now=None):
    if owner_type not in OWNER_TYPES:
        raise FinanceError("invalid owner_type", "invalid_policy")
    if mode not in POLICY_MODES:
        raise FinanceError("invalid policy mode", "invalid_policy")
    clean = _validate_buckets(buckets)
    if isinstance(live_bps, bool) or not isinstance(live_bps, int) or live_bps < 0 or live_bps > 10000:
        raise FinanceError("live_bps must be integer 0..10000", "invalid_policy")
    if live_bps > 0 and mode not in ("policy_automation", "approval"):
        raise FinanceError("live allocation requires policy_automation or approval mode", "live_not_authorised")
    if max_total_minor is not None and (isinstance(max_total_minor, bool) or not isinstance(max_total_minor, int) or max_total_minor < 0):
        raise FinanceError("max_total_minor invalid", "invalid_policy")
    with _tx(conn):
        row = conn.execute("SELECT COALESCE(MAX(version),0) AS v FROM fin_allocation_policies WHERE tenant_id=? AND owner_type=? AND owner_id=?",
                           (tenant_id, owner_type, owner_id)).fetchone()
        version = int(row["v"]) + 1
        pid = "finp_" + secrets.token_hex(8)
        conn.execute("INSERT INTO fin_allocation_policies (id,tenant_id,owner_type,owner_id,version,mode,buckets_json,max_total_minor,live_bps,created_by,created_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (pid, tenant_id, owner_type, owner_id, version, mode, json.dumps(clean, sort_keys=True),
                      max_total_minor, live_bps, str(created_by), now or _now()))
    return {"policy_id": pid, "version": version, "mode": mode, "live_bps": live_bps,
            "max_total_minor": max_total_minor, "buckets": clean}


def latest_policy(conn, tenant_id, owner_type, owner_id):
    row = conn.execute("SELECT * FROM fin_allocation_policies WHERE tenant_id=? AND owner_type=? AND owner_id=? "
                       "ORDER BY version DESC LIMIT 1", (tenant_id, owner_type, owner_id)).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["buckets"] = json.loads(out.pop("buckets_json"))
    out["policy_id"] = out["id"]
    return out


def _split(amount_minor, buckets):
    """Deterministic floor + largest-remainder split; never exceeds amount_minor."""
    results = {}
    remaining = amount_minor
    fixed_total = 0
    for b in buckets:
        fixed = min(int(b.get("fixed_minor", 0)), remaining)
        if fixed:
            results[b["bucket"]] = results.get(b["bucket"], 0) + fixed
            remaining -= fixed
            fixed_total += fixed
    weighted = [b for b in buckets if int(b.get("bps", 0)) > 0]
    total_bps = sum(int(b["bps"]) for b in weighted)
    if weighted and total_bps > 0 and remaining > 0:
        shares = []
        allocated = 0
        for idx, b in enumerate(weighted):
            numerator = remaining * int(b["bps"])
            base = numerator // total_bps
            shares.append((base, numerator % total_bps, -idx, b["bucket"]))
            allocated += base
        leftover = remaining - allocated
        for base, _, _, bucket in sorted(shares, key=lambda x: (-x[1], x[2])):
            if leftover <= 0:
                break
            results[bucket] = results.get(bucket, 0) + 1
            leftover -= 1
        for base, _, _, bucket in shares:
            results[bucket] = results.get(bucket, 0) + base
    return results


def plan_allocation(conn, tenant_id, *, owner_type, owner_id, currency,
                    operating_reserve_minor=0, committed_obligations_minor=0,
                    additional_reserves_minor=0, policy_id=None):
    """Conservative available-surplus and policy allocation plan. Never allocates beyond cash."""
    for name, v in (("operating_reserve_minor", operating_reserve_minor),
                    ("committed_obligations_minor", committed_obligations_minor),
                    ("additional_reserves_minor", additional_reserves_minor)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            raise FinanceError(name + " must be integer >= 0", "invalid_amount")
    cash = cash_balances(conn, tenant_id, owner_type, owner_id, currency)
    if policy_id is not None:
        row = conn.execute("SELECT * FROM fin_allocation_policies WHERE id=? AND tenant_id=?",
                           (policy_id, tenant_id)).fetchone()
        if row is None:
            raise FinanceError("unknown policy", "unknown_policy")
        policy = dict(row); policy["buckets"] = json.loads(policy.pop("buckets_json"))
    else:
        policy = latest_policy(conn, tenant_id, owner_type, owner_id)
    committed = max(0, operating_reserve_minor) + max(0, committed_obligations_minor) + max(0, additional_reserves_minor)
    surplus = max(0, cash["available_minor"] - committed)
    out = {"schema": "ergynth.fin-allocation-plan/v1", "tenant_id": tenant_id, "owner_type": owner_type,
           "owner_id": owner_id, "currency": currency,
           "available_cash_minor": cash["available_minor"], "protected_cash_minor": cash["protected_minor"],
           "committed_minor": committed, "available_surplus_minor": surplus,
           "policy_id": policy["id"] if policy else None, "policy_mode": policy["mode"] if policy else None,
           "simulated": True, "live_allocated_minor": 0, "deprecated": False}
    if policy is None:
        out["allocations"] = {}
        out["unallocated_minor"] = surplus
        out["live_eligible_minor"] = 0
        return out
    base = surplus if policy["max_total_minor"] is None else min(surplus, int(policy["max_total_minor"]))
    allocations = _split(base, policy["buckets"])
    allocated = sum(allocations.values())
    live_eligible = 0 if not policy["live_bps"] else (base * int(policy["live_bps"])) // 10000
    out.update({"allocations": allocations, "allocated_minor": allocated,
                "unallocated_minor": surplus - allocated,
                "live_eligible_minor": live_eligible, "live_authorised": False,
                "note": "simulation plan only; live execution is not authorised"})
    return out


# ---------------------------------------------------------------- simulated trading

def _ensure_position(conn, tenant_id, owner_type, owner_id, symbol):
    row = conn.execute("SELECT * FROM fin_positions WHERE tenant_id=? AND owner_type=? AND owner_id=? AND symbol=?",
                       (tenant_id, owner_type, owner_id, symbol)).fetchone()
    if row is None:
        conn.execute("INSERT INTO fin_positions (tenant_id,owner_type,owner_id,symbol,quantity_micros,cost_basis_minor) VALUES (?,?,?,?,0,0)",
                     (tenant_id, owner_type, owner_id, symbol))
        row = conn.execute("SELECT * FROM fin_positions WHERE tenant_id=? AND owner_type=? AND owner_id=? AND symbol=?",
                           (tenant_id, owner_type, owner_id, symbol)).fetchone()
    return dict(row)


def _gross_minor(quantity_micros, price_micros):
    value = Decimal(quantity_micros) * Decimal(price_micros) / Decimal(MICROS * MICROS)
    return int((value * MINOR_SCALE).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def paper_trade(conn, tenant_id, *, owner_type, owner_id, symbol, side, quantity_micros,
                price_micros, currency="GBP", fee_bps=0, slippage_bps=0, idempotency_key,
                risk_limits=None, now=None):
    """Simulated spot trade with fees, slippage, average-cost realised P&L and risk limits."""
    if owner_type not in OWNER_TYPES:
        raise FinanceError("invalid owner_type", "invalid_request")
    if side not in ("buy", "sell"):
        raise FinanceError("side must be buy or sell", "invalid_request")
    _int_positive(quantity_micros, "quantity_micros")
    _int_positive(price_micros, "price_micros")
    if not isinstance(symbol, str) or not symbol:
        raise FinanceError("symbol required", "invalid_request")
    for name, v in (("fee_bps", fee_bps), ("slippage_bps", slippage_bps)):
        if isinstance(v, bool) or not isinstance(v, int) or v < 0 or v > 5000:
            raise FinanceError(name + " must be integer 0..5000", "invalid_request")
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise FinanceError("idempotency_key required", "invalid_request")
    risk_limits = dict(risk_limits or {})
    existing = conn.execute("SELECT * FROM fin_sim_trades WHERE tenant_id=? AND idempotency_key=?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing is not None:
        same = (existing["symbol"] == symbol and existing["side"] == side
                and int(existing["quantity_micros"]) == quantity_micros
                and int(existing["price_micros"]) == price_micros
                and existing["currency"] == currency
                and int(existing["fee_bps"]) == fee_bps and int(existing["slippage_bps"]) == slippage_bps)
        if same:
            out = dict(existing)
            out["trade_id"] = out.pop("id")
            out["duplicate_suppressed"] = True
            out["simulated"] = True
            return out
        raise FinanceError("conflicting trade for idempotency key " + idempotency_key, "conflict")
    if risk_limits.get("kill_switch"):
        raise FinanceError("risk rejected: emergency kill switch engaged", "risk_rejected")
    slip = Decimal(slippage_bps) / Decimal(10000)
    price = Decimal(price_micros)
    exec_price_micros = int((price * (Decimal(1) + slip if side == "buy" else Decimal(1) - slip)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    gross = _gross_minor(quantity_micros, exec_price_micros)
    fee = int((Decimal(gross) * Decimal(fee_bps) / Decimal(10000)).quantize(Decimal(1), rounding=ROUND_HALF_UP))
    net = gross + fee if side == "buy" else gross - fee
    created = now or _now()
    with _tx(conn):
        if side == "buy" and risk_limits.get("max_order_minor") is not None and net > int(risk_limits["max_order_minor"]):
            raise FinanceError("risk rejected: order exceeds max_order_minor", "risk_rejected")
        cash = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "asset", currency, "cash")
        inv = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "asset", currency, "investments")
        gains = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "income", currency, "realised_gains")
        losses = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "expense", currency, "realised_losses")
        position = _ensure_position(conn, tenant_id, owner_type, owner_id, symbol)
        realised = 0
        if side == "buy":
            if account_balance(conn, cash["id"], tenant_id) < net:
                raise FinanceError("insufficient funds", "insufficient_funds")
            if risk_limits.get("max_position_minor") is not None and position["cost_basis_minor"] + net > int(risk_limits["max_position_minor"]):
                raise FinanceError("risk rejected: position limit exceeded", "risk_rejected")
            if risk_limits.get("max_exposure_minor") is not None:
                total = conn.execute("SELECT COALESCE(SUM(cost_basis_minor),0) FROM fin_positions WHERE tenant_id=? AND owner_type=? AND owner_id=?",
                                     (tenant_id, owner_type, owner_id)).fetchone()[0]
                if int(total) + net > int(risk_limits["max_exposure_minor"]):
                    raise FinanceError("risk rejected: exposure limit exceeded", "risk_rejected")
            lines = [{"account_id": inv["id"], "direction": "debit", "amount_minor": net},
                     {"account_id": cash["id"], "direction": "credit", "amount_minor": net}]
            entry = _post_entry_in_tx(conn, tenant_id, owner_type=owner_type, owner_id=owner_id,
                                      idempotency_key="trade:" + idempotency_key,
                                      description="simulated buy %s" % symbol, lines=lines, kind="simulated_trade_buy",
                                      now=created)
            conn.execute("UPDATE fin_positions SET quantity_micros=quantity_micros+?, cost_basis_minor=cost_basis_minor+? "
                         "WHERE tenant_id=? AND owner_type=? AND owner_id=? AND symbol=?",
                         (quantity_micros, net, tenant_id, owner_type, owner_id, symbol))
        else:
            if position["quantity_micros"] < quantity_micros:
                raise FinanceError("insufficient position", "insufficient_position")
            cost_removed = int((Decimal(position["cost_basis_minor"]) * Decimal(quantity_micros) / Decimal(position["quantity_micros"])).quantize(Decimal(1), rounding=ROUND_HALF_UP))
            if quantity_micros == position["quantity_micros"]:
                cost_removed = position["cost_basis_minor"]
            realised = net - cost_removed
            if realised < 0 and risk_limits.get("max_daily_loss_minor") is not None:
                today = created[:10]
                prior = conn.execute("SELECT COALESCE(SUM(realised_pnl_minor),0) FROM fin_sim_trades WHERE tenant_id=? AND owner_type=? AND owner_id=? "
                                     "AND realised_pnl_minor<0 AND created_at LIKE ?", (tenant_id, owner_type, owner_id, today + "%")).fetchone()[0]
                if -int(prior) + (-realised) > int(risk_limits["max_daily_loss_minor"]):
                    raise FinanceError("risk rejected: daily loss limit exceeded", "risk_rejected")
            lines = [{"account_id": cash["id"], "direction": "debit", "amount_minor": net},
                     {"account_id": inv["id"], "direction": "credit", "amount_minor": cost_removed}]
            if realised > 0:
                lines.append({"account_id": gains["id"], "direction": "credit", "amount_minor": realised})
            elif realised < 0:
                lines.append({"account_id": losses["id"], "direction": "debit", "amount_minor": -realised})
            entry = _post_entry_in_tx(conn, tenant_id, owner_type=owner_type, owner_id=owner_id,
                                      idempotency_key="trade:" + idempotency_key,
                                      description="simulated sell %s" % symbol, lines=lines, kind="simulated_trade_sell",
                                      now=created)
            new_qty = position["quantity_micros"] - quantity_micros
            conn.execute("UPDATE fin_positions SET quantity_micros=?, cost_basis_minor=? WHERE tenant_id=? AND owner_type=? AND owner_id=? AND symbol=?",
                         (new_qty, 0 if new_qty == 0 else position["cost_basis_minor"] - cost_removed,
                          tenant_id, owner_type, owner_id, symbol))
        trade_id = "fint_" + secrets.token_hex(8)
        conn.execute("INSERT INTO fin_sim_trades (id,tenant_id,owner_type,owner_id,symbol,side,quantity_micros,price_micros,exec_price_micros,currency,fee_bps,slippage_bps,gross_minor,fee_minor,net_minor,realised_pnl_minor,entry_id,idempotency_key,created_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (trade_id, tenant_id, owner_type, owner_id, symbol, side, quantity_micros, price_micros,
                      exec_price_micros, currency, fee_bps, slippage_bps, gross, fee, net, realised,
                      entry["entry_id"], idempotency_key, created))
    return {"trade_id": trade_id, "symbol": symbol, "side": side, "simulated": True, "currency": currency,
            "quantity_micros": quantity_micros, "price_micros": price_micros,
            "exec_price_micros": exec_price_micros, "gross_minor": gross, "fee_minor": fee,
            "net_minor": net, "realised_pnl_minor": realised, "entry_id": entry["entry_id"],
            "idempotency_key": idempotency_key, "duplicate_suppressed": False,
            "risk_checks": {"kill_switch": bool(risk_limits.get("kill_switch")), "evaluated": sorted(risk_limits)},
            "created_at": created}


def reinvest_realised(conn, tenant_id, *, trade_id, buckets, idempotency_key, now=None):
    """Allocate realised profit from one settled simulated sell trade, at most once per bucket."""
    if not isinstance(idempotency_key, str) or not idempotency_key:
        raise FinanceError("idempotency_key required", "invalid_request")
    clean = _validate_buckets(buckets)
    trade = conn.execute("SELECT * FROM fin_sim_trades WHERE id=? AND tenant_id=?", (trade_id, tenant_id)).fetchone()
    if trade is None:
        raise FinanceError("unknown trade", "unknown_trade")
    if trade["side"] != "sell" or int(trade["realised_pnl_minor"]) <= 0:
        raise FinanceError("only realised positive profit can be reinvested", "no_realised_profit")
    realised = int(trade["realised_pnl_minor"])
    existing = conn.execute("SELECT bucket,amount_minor FROM fin_reinvestments WHERE tenant_id=? AND trade_id=? ORDER BY bucket",
                            (tenant_id, trade_id)).fetchall()
    planned = _split(realised, clean)
    planned = {k: v for k, v in planned.items() if v > 0}
    if existing:
        stored = {r["bucket"]: int(r["amount_minor"]) for r in existing}
        if stored == planned:
            return {"trade_id": trade_id, "allocations": planned, "total_minor": sum(stored.values()),
                    "duplicate_suppressed": True}
        raise FinanceError("reinvestment already recorded for this trade with different allocations", "conflict")
    created = now or _now()
    owner_type, owner_id, currency = trade["owner_type"], trade["owner_id"], trade["currency"]
    total = sum(planned.values())
    with _tx(conn):
        gains = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "income", currency, "realised_gains")
        lines = [{"account_id": gains["id"], "direction": "debit", "amount_minor": total}]
        for bucket, amount in sorted(planned.items()):
            eq = _ensure_account_in_tx(conn, tenant_id, owner_type, owner_id, "equity", currency, bucket)
            lines.append({"account_id": eq["id"], "direction": "credit", "amount_minor": amount})
        entry = _post_entry_in_tx(conn, tenant_id, owner_type=owner_type, owner_id=owner_id,
                                  idempotency_key="reinvest:" + idempotency_key,
                                  description="reinvest realised profit from " + trade_id, lines=lines,
                                  kind="reinvestment", now=created)
        for bucket, amount in sorted(planned.items()):
            conn.execute("INSERT INTO fin_reinvestments (id,tenant_id,trade_id,bucket,amount_minor,created_at) VALUES (?,?,?,?,?,?)",
                         ("finr_" + secrets.token_hex(8), tenant_id, trade_id, bucket, amount, created))
    return {"trade_id": trade_id, "allocations": planned, "total_minor": total, "entry_id": entry["entry_id"],
            "duplicate_suppressed": False, "settled_source": True}
