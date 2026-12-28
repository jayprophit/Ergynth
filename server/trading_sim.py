"""Deterministic simulated cross-exchange trading and strategy evaluation.

All prices/amounts are exact integer minor units / integer asset units. No
network calls, real orders, withdrawals or financial execution occur.
"""
from __future__ import annotations

import json, math, secrets
from . import capital


class TradingError(ValueError):
    pass


SCOPES = ("business", "individual")
RISK_DEFAULT = {"suspended": False, "max_order_minor": None, "max_exposure_minor": None,
                "max_loss_minor": None, "allowed_assets": None}


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _ceil_bps(amount_minor: int, fee_bps: int) -> int:
    if fee_bps < 0:
        raise TradingError("fee_bps must be non-negative")
    return (amount_minor * fee_bps + 9999) // 10000


def evaluate_opportunity(quotes: list[dict], asset: str, capital_minor: int, *, now_ms: int,
                         max_data_age_ms: int = 5000, risk_limits: dict | None = None,
                         requested_qty: int | None = None) -> dict:
    if not isinstance(asset, str) or not asset.strip() or len(asset) > 80:
        raise TradingError("asset required")
    if type(capital_minor) is not int or capital_minor < 0:
        raise TradingError("capital_minor must be non-negative integer")
    if type(now_ms) is not int or now_ms < 0:
        raise TradingError("now_ms must be integer milliseconds")
    risk = {**RISK_DEFAULT, **(risk_limits or {})}
    base = {"schema": "ergynth.trading-simulation.evaluation/v1", "asset": asset, "capital_minor": capital_minor,
            "simulated": True, "real_execution": False, "now_ms": now_ms,
            "stale_venues": [], "partial_fill": False, "risk_limits": risk}
    if risk.get("suspended"):
        return {**base, "status": "rejected_suspended", "reason": "trading suspended by risk policy"}
    allowed = risk.get("allowed_assets")
    if isinstance(allowed, list) and allowed and asset not in allowed:
        return {**base, "status": "rejected_asset_not_allowed", "reason": "asset not in allowed_assets"}
    fresh = []
    for q in quotes if isinstance(quotes, list) else []:
        if not isinstance(q, dict):
            raise TradingError("quote must be an object")
        venue = q.get("venue")
        if not isinstance(venue, str) or not venue:
            raise TradingError("quote venue required")
        for k in ("bid_minor", "ask_minor"):
            if type(q.get(k)) is not int or q[k] <= 0:
                raise TradingError("invalid quote %s" % k)
        for k in ("fee_bps", "depth_buy", "depth_sell", "timestamp_ms"):
            if type(q.get(k)) is not int or q[k] < 0:
                raise TradingError("invalid quote %s" % k)
        if "depth_buy" not in q or "depth_sell" not in q:
            raise TradingError("quote depth required")
        age = now_ms - q["timestamp_ms"]
        if age < 0 or age > max_data_age_ms:
            base["stale_venues"].append({"venue": venue, "age_ms": age})
            continue
        fresh.append(q)
    if not fresh:
        return {**base, "status": "rejected_stale_data", "reason": "no fresh quotes within max_data_age_ms"}
    budget = capital_minor
    if risk.get("max_order_minor") is not None:
        if type(risk["max_order_minor"]) is not int or risk["max_order_minor"] < 0:
            raise TradingError("invalid max_order_minor")
        budget = min(budget, risk["max_order_minor"])
    if risk.get("max_exposure_minor") is not None:
        if type(risk["max_exposure_minor"]) is not int or risk["max_exposure_minor"] < 0:
            raise TradingError("invalid max_exposure_minor")
        budget = min(budget, risk["max_exposure_minor"])
    if budget <= 0:
        return {**base, "status": "rejected_insufficient_capital", "reason": "no deployable capital after risk limits"}
    if requested_qty is not None and (type(requested_qty) is not int or requested_qty < 0):
        raise TradingError("requested_qty must be non-negative integer")
    if min(q["ask_minor"] for q in fresh) > budget:
        return {**base, "status": "rejected_insufficient_capital", "reason": "capital below minimum buy ask"}
    best = None
    for buy in fresh:
        for sell in fresh:
            if buy["venue"] == sell["venue"]:
                continue
            max_by_capital = budget // buy["ask_minor"]
            qty = min(max_by_capital, buy["depth_buy"], sell["depth_sell"])
            if requested_qty is not None:
                qty = min(qty, requested_qty)
            if qty <= 0:
                continue
            gross = qty * (sell["bid_minor"] - buy["ask_minor"])
            buy_notional = qty * buy["ask_minor"]; sell_notional = qty * sell["bid_minor"]
            buy_fee = _ceil_bps(buy_notional, buy["fee_bps"])
            sell_fee = _ceil_bps(sell_notional, sell["fee_bps"])
            withdrawal_fee = int(buy.get("withdrawal_fee_minor", 0) or 0) + int(sell.get("withdrawal_fee_minor", 0) or 0)
            fees = buy_fee + sell_fee + withdrawal_fee
            net = gross - fees
            candidate = {"buy_venue": buy["venue"], "sell_venue": sell["venue"], "fill_qty": qty,
                         "buy_ask_minor": buy["ask_minor"], "sell_bid_minor": sell["bid_minor"],
                         "buy_notional_minor": buy_notional, "sell_notional_minor": sell_notional,
                         "gross_minor": gross, "fees_minor": fees, "net_minor": net,
                         "fee_detail": {"buy_fee_minor": buy_fee, "sell_fee_minor": sell_fee,
                                        "withdrawal_fee_minor": withdrawal_fee},
                         "depth_limited": qty < max_by_capital, "requested_qty": requested_qty}
            if best is None or (candidate["net_minor"], -candidate["fees_minor"]) > (best["net_minor"], -best["fees_minor"]):
                best = candidate
    if best is None:
        return {**base, "status": "rejected_no_viable_pair", "reason": "no valid cross-venue quantity available"}
    max_loss = risk.get("max_loss_minor")
    if max_loss is not None and type(max_loss) is int and best["net_minor"] < -max_loss:
        return {**base, **best, "status": "rejected_risk_limit", "reason": "potential loss exceeds max_loss_minor"}
    if best["net_minor"] <= 0:
        return {**base, **best, "status": "rejected_unprofitable_after_fees",
                "reason": "apparent opportunity is not profitable after fees/spreads"}
    partial_reasons = []
    if best.get("requested_qty") is not None and best["fill_qty"] < best["requested_qty"]:
        partial_reasons.append("requested_qty_not_filled")
    if best["depth_limited"]:
        partial_reasons.append("market_depth_limited")
    base.update(best)
    base["partial_fill"] = bool(partial_reasons)
    base["partial_reasons"] = partial_reasons
    base["status"] = "accepted_simulated"
    return base


def register_strategy(conn, tenant_id: str, scope: str, strategy_id: str, *, name: str, family: str,
                      spec: dict | None = None, version: str = "1") -> dict:
    if scope not in SCOPES:
        raise TradingError("scope must be business or individual")
    if not isinstance(strategy_id, str) or not strategy_id or len(strategy_id) > 80:
        raise TradingError("strategy_id required")
    if not isinstance(name, str) or not name or not isinstance(family, str) or not family:
        raise TradingError("strategy name and family required")
    spec = spec or {}
    if not isinstance(spec, dict):
        raise TradingError("strategy spec must be object")
    existing = conn.execute("SELECT * FROM trading_strategies WHERE tenant_id=? AND scope=? AND id=?",
                            (tenant_id, scope, strategy_id)).fetchone()
    if existing is not None:
        return dict(existing)
    now = _now()
    conn.execute("INSERT INTO trading_strategies (id,tenant_id,scope,name,family,version,spec_json,status,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                 (strategy_id, tenant_id, scope, name, family, str(version), json.dumps(spec, sort_keys=True),
                  "simulation_only", now))
    conn.commit()
    return {"id": strategy_id, "tenant_id": tenant_id, "scope": scope, "name": name, "family": family,
            "version": str(version), "spec": spec, "status": "simulation_only", "created_at": now}


def execute_simulated(conn, tenant_id: str, scope: str, strategy_id: str, asset: str, quotes: list[dict],
                      capital_minor: int, idempotency_key: str, *, now_ms: int, max_data_age_ms: int = 5000,
                      risk_limits: dict | None = None, requested_qty: int | None = None,
                      use_capital_accounting: bool = False) -> dict:
    if scope not in SCOPES:
        raise TradingError("scope must be business or individual")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise TradingError("idempotency_key required")
    strategy = conn.execute("SELECT * FROM trading_strategies WHERE tenant_id=? AND scope=? AND id=?",
                            (tenant_id, scope, strategy_id)).fetchone()
    if strategy is None:
        raise TradingError("strategy not registered")
    existing = conn.execute("SELECT * FROM trading_sim_runs WHERE tenant_id=? AND scope=? AND idempotency_key=?",
                            (tenant_id, scope, idempotency_key)).fetchone()
    if existing is not None:
        return {"run_id": existing["id"], "status": existing["status"], "duplicate": True,
                "detail": json.loads(existing["detail_json"]), "net_minor": existing["net_minor"],
                "simulated": True, "real_execution": False}
    ev = evaluate_opportunity(quotes, asset, capital_minor, now_ms=now_ms, max_data_age_ms=max_data_age_ms,
                              risk_limits=risk_limits, requested_qty=requested_qty)
    accounting = None
    status = ev["status"]
    if status == "accepted_simulated" and use_capital_accounting:
        try:
            accounting = capital.simulate_trade(
                conn, tenant_id, scope, asset=asset, principal_minor=ev["buy_notional_minor"],
                gross_gain_minor=ev["gross_minor"], fees_minor=ev["fees_minor"],
                idempotency_key=idempotency_key, memo="Simulated cross-exchange strategy " + strategy_id)
        except capital.CapitalError as exc:
            status = "rejected_capital_accounting"
            ev["capital_error"] = str(exc)[:300]
    detail = {**ev, "strategy_id": strategy_id, "accounting": accounting}
    run_id = "tsr_" + secrets.token_hex(8)
    try:
        conn.execute("INSERT INTO trading_sim_runs (id,tenant_id,scope,strategy_id,asset,status,capital_minor,fill_qty,gross_minor,fees_minor,net_minor,buy_venue,sell_venue,idempotency_key,detail_json,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (run_id, tenant_id, scope, strategy_id, asset, status, capital_minor,
                      int(ev.get("fill_qty", 0)), int(ev.get("gross_minor", 0)), int(ev.get("fees_minor", 0)),
                      int(ev.get("net_minor", 0)), ev.get("buy_venue", ""), ev.get("sell_venue", ""),
                      idempotency_key, json.dumps(detail, sort_keys=True), _now()))
        conn.commit()
    except Exception as exc:
        try: conn.rollback()
        except Exception: pass
        dup = conn.execute("SELECT * FROM trading_sim_runs WHERE tenant_id=? AND scope=? AND idempotency_key=?",
                           (tenant_id, scope, idempotency_key)).fetchone()
        if dup is not None:
            return {"run_id": dup["id"], "status": dup["status"], "duplicate": True,
                    "detail": json.loads(dup["detail_json"]), "net_minor": dup["net_minor"],
                    "simulated": True, "real_execution": False}
        raise TradingError("failed to persist trading simulation: " + type(exc).__name__) from exc
    return {"run_id": run_id, "status": status, "duplicate": False, "detail": detail,
            "net_minor": int(ev.get("net_minor", 0)), "simulated": True, "real_execution": False}


def report(conn, tenant_id: str, scope: str) -> dict:
    if scope not in SCOPES:
        raise TradingError("scope must be business or individual")
    strategies = [dict(r) for r in conn.execute("SELECT id,name,family,version,status FROM trading_strategies WHERE tenant_id=? AND scope=? ORDER BY id",
                                                (tenant_id, scope)).fetchall()]
    runs = [dict(r) for r in conn.execute("SELECT id,strategy_id,asset,status,capital_minor,fill_qty,gross_minor,fees_minor,net_minor,buy_venue,sell_venue,idempotency_key,created_at FROM trading_sim_runs WHERE tenant_id=? AND scope=? ORDER BY created_at DESC LIMIT 100",
                                          (tenant_id, scope)).fetchall()]
    status_counts = {}
    for r in runs: status_counts[r["status"]] = status_counts.get(r["status"], 0) + 1
    return {"schema": "ergynth.trading-simulation.report/v1", "tenant_id": tenant_id, "scope": scope,
            "strategies": strategies, "runs": runs, "status_counts": status_counts,
            "net_simulated_minor": sum(int(r["net_minor"]) for r in runs if r["status"] == "accepted_simulated"),
            "simulated": True, "real_execution": False,
            "capital_summary": None}
