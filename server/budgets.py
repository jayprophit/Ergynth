"""Budget reservations and expenditure enforcement (F087/F115; POL-F056/074/081/082/083).

Ownership, expiry, atomic creation, single-use settlement, concurrent spending
protection, streaming usage accounting, provider-reported usage reconciliation,
cancellation/refunds, duplicate-charge prevention, zero-budget and system-wide
limits, with durable audit evidence in ``budget_events``.

SQLite serialises writers through ``BEGIN IMMEDIATE``. Every mutation is
compare-and-set on the reservation's live status so exactly one settlement can
win, and provider usage is de-duplicated by ``(provider, provider_request_id)``.
"""
from __future__ import annotations

import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone


class BudgetError(ValueError):
    pass


def _now(delta_seconds: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _event(conn, reservation_id: str, tenant_id: str | None, event: str, detail=None):
    conn.execute("INSERT INTO budget_events (reservation_id, tenant_id, at, event, detail) VALUES (?, ?, ?, ?, ?)",
                 (reservation_id, tenant_id, _now(), event,
                  json.dumps(detail, sort_keys=True) if detail is not None else None))


def _num(value, name: str, *, integer: bool = False):
    if integer:
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise BudgetError(name + " must be a non-negative integer")
        return value
    if isinstance(value, bool):
        raise BudgetError(name + " must be non-negative")
    try:
        n = float(value)
    except (TypeError, ValueError) as exc:
        raise BudgetError(name + " must be numeric") from exc
    if not math.isfinite(n) or n < 0:
        raise BudgetError(name + " must be finite and non-negative")
    return n


def _env_ceiling() -> float:
    try:
        c = float(os.environ.get("POLSIA_MAX_SPEND_USD", "0") or 0)
    except ValueError:
        return 0.0
    return c if math.isfinite(c) and c > 0 else 0.0


def _system_limit(conn) -> float:
    try:
        row = conn.execute("SELECT usd_limit FROM system_limits WHERE name = 'usd_global'").fetchone()
    except Exception:  # pragma: no cover - pre-migration compatibility
        return 0.0
    if row is None:
        return 0.0
    try:
        v = float(row["usd_limit"] or 0)
    except (TypeError, ValueError):
        return 0.0
    return v if math.isfinite(v) and v > 0 else 0.0


def set_system_limit(conn, usd_limit: float) -> dict:
    usd_limit = _num(usd_limit, "usd_limit")
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("INSERT INTO system_limits (name, usd_limit, updated_at) VALUES ('usd_global', ?, ?) "
                     "ON CONFLICT(name) DO UPDATE SET usd_limit = excluded.usd_limit, updated_at = excluded.updated_at",
                     (usd_limit, _now()))
        conn.commit()
    except Exception:
        conn.rollback(); raise
    return {"name": "usd_global", "usd_limit": usd_limit}


def _clear_expired_in_tx(conn, now: str | None = None) -> int:
    now = now or _now()
    rows = conn.execute(
        "SELECT * FROM budget_reservations WHERE status = 'open' AND settled_at IS NULL "
        "AND expires_at IS NOT NULL AND expires_at <= ?", (now,)).fetchall()
    delivered = 0
    for r in rows:
        accounted_t = int(r["tokens_used"] or 0)
        accounted_u = float(r["usd_used"] or 0.0)
        remaining_t = max(0, int(r["tokens"]) - accounted_t - int(r["refunded_tokens"] or 0))
        remaining_u = max(0.0, float(r["usd"]) - accounted_u - float(r["refunded_usd"] or 0.0))
        cur = conn.execute(
            "UPDATE budget_reservations SET status = 'expired', settled_at = ?, updated_at = ?, "
            "refunded_tokens = refunded_tokens + ?, refunded_usd = refunded_usd + ? "
            "WHERE id = ? AND status = 'open' AND settled_at IS NULL",
            (now, now, remaining_t, remaining_u, r["id"]))
        if cur.rowcount == 1:
            conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), "
                         "usd_reserved = MAX(usd_reserved - ?, 0) WHERE tenant_id = ?",
                         (remaining_t, remaining_u, r["tenant_id"]))
            _event(conn, r["id"], r["tenant_id"], "expired",
                   {"refunded_tokens": remaining_t, "refunded_usd": remaining_u})
            delivered += 1
    return delivered


def reserve(conn, tenant_id: str, tokens: int, usd: float = 0.0, *, owner: str | None = None,
            task_id: str | None = None, worker_id: str | None = None,
            ttl_seconds: float = 3600.0, provider: str | None = None):
    """Atomically reserve tokens/USD for one inference/task attempt.

    Returns a durable reservation id, or ``None`` when the tenant or system
    limit would be exceeded (including zero-budget tenants). Expired holdings
    are released first so crashed callers cannot lock a budget forever.
    """
    tokens = max(0, int(tokens))
    if isinstance(usd, bool):
        return None
    try:
        usd = float(usd or 0.0)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(usd) or usd < 0 or usd > 1_000_000:
        return None
    if not isinstance(ttl_seconds, (int, float)) or not math.isfinite(ttl_seconds) or ttl_seconds <= 0:
        return None
    rid = "br_" + secrets.token_hex(8)
    now = _now()
    expiry = _now(float(ttl_seconds))
    conn.execute("BEGIN IMMEDIATE")
    try:
        _clear_expired_in_tx(conn, now)
        conn.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id) VALUES (?)", (tenant_id,))
        row = conn.execute("SELECT token_limit, tokens_reserved, tokens_used, usd_limit, usd_reserved, usd_used "
                           "FROM tenant_budgets WHERE tenant_id = ?", (tenant_id,)).fetchone()
        if tokens > 0 and (row["token_limit"] is None or row["token_limit"] <= 0):
            _event(conn, rid, tenant_id, "rejected", {"reason": "zero_budget"})
            conn.commit(); return None
        if row["tokens_used"] + row["tokens_reserved"] + tokens > row["token_limit"]:
            _event(conn, rid, tenant_id, "rejected", {"reason": "token_limit"})
            conn.commit(); return None
        if usd > 0:
            env_ceiling = _env_ceiling()
            table_ceiling = _system_limit(conn)
            tenant_ceiling = row["usd_limit"] if row["usd_limit"] > 0 else env_ceiling
            if tenant_ceiling <= 0:
                _event(conn, rid, tenant_id, "rejected", {"reason": "zero_usd_budget"})
                conn.commit(); return None
            if row["usd_used"] + row["usd_reserved"] + usd > tenant_ceiling + 1e-9:
                _event(conn, rid, tenant_id, "rejected", {"reason": "tenant_usd_limit"})
                conn.commit(); return None
            caps = [c for c in (env_ceiling, table_ceiling) if c > 0]
            if caps:
                system_cap = min(caps)
                totals = conn.execute("SELECT COALESCE(SUM(usd_used + usd_reserved), 0) FROM tenant_budgets").fetchone()[0]
                if totals + usd > system_cap + 1e-9:
                    _event(conn, rid, tenant_id, "rejected", {"reason": "system_usd_limit"})
                    conn.commit(); return None
        conn.execute(
            "INSERT INTO budget_reservations (id, tenant_id, tokens, usd, created_at, expires_at, status, "
            "owner, task_id, worker_id, provider, updated_at) VALUES (?, ?, ?, ?, ?, ?, 'open', ?, ?, ?, ?, ?)",
            (rid, tenant_id, tokens, usd, now, expiry, owner, task_id, worker_id, provider, now))
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = tokens_reserved + ?, usd_reserved = usd_reserved + ? "
                     "WHERE tenant_id = ?", (tokens, usd, tenant_id))
        _event(conn, rid, tenant_id, "reserved",
               {"tokens": tokens, "usd": usd, "owner": owner, "task_id": task_id,
                "worker_id": worker_id, "expires_at": expiry})
        conn.commit()
        return rid
    except Exception:
        conn.rollback(); raise


def usage(conn, reservation_id: str, tokens: int = 0, usd: float = 0.0, *, event_key: str | None = None,
          provider_request_id: str | None = None) -> dict:
    """Account an incremental (streaming) usage delta against an open reservation.

    The hold is never exceeded; an over-run raises ``BudgetError`` without
    mutating balances. Repeating an ``event_key`` is idempotent (no double charge).
    """
    tokens = _num(tokens, "tokens", integer=True)
    usd = _num(usd, "usd")
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
        if r is None:
            raise BudgetError("unknown reservation")
        if r["status"] != "open" or r["settled_at"] is not None:
            raise BudgetError("reservation is not open (status=%s)" % r["status"])
        if r["expires_at"] and r["expires_at"] <= now:
            _clear_expired_in_tx(conn, now)
            conn.commit()
            raise BudgetError("reservation expired")
        if event_key:
            dup = conn.execute("SELECT 1 FROM budget_usage_events WHERE reservation_id = ? AND event_key = ?",
                               (reservation_id, str(event_key)[:200])).fetchone()
            if dup is not None:
                conn.commit()
                return {"duplicate": True, "reservation_id": reservation_id, "tokens": 0, "usd": 0.0}
        accounted_t = int(r["tokens_used"] or 0)
        accounted_u = float(r["usd_used"] or 0.0)
        remaining_t = int(r["tokens"]) - accounted_t - int(r["refunded_tokens"] or 0)
        remaining_u = float(r["usd"]) - accounted_u - float(r["refunded_usd"] or 0.0)
        if tokens > remaining_t or usd > remaining_u + 1e-9:
            raise BudgetError("usage exceeds the remaining reservation hold")
        conn.execute("INSERT INTO budget_usage_events (reservation_id, event_key, at, tokens, usd, source) "
                     "VALUES (?, ?, ?, ?, ?, 'stream')",
                     (reservation_id, str(event_key)[:200] if event_key else None, now, tokens, usd))
        conn.execute("UPDATE budget_reservations SET tokens_used = COALESCE(tokens_used, 0) + ?, "
                     "usd_used = COALESCE(usd_used, 0) + ?, provider_request_id = COALESCE(?, provider_request_id), "
                     "updated_at = ? WHERE id = ? AND status = 'open'",
                     (tokens, usd, provider_request_id, now, reservation_id))
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), "
                     "tokens_used = tokens_used + ?, usd_reserved = MAX(usd_reserved - ?, 0), "
                     "usd_used = usd_used + ? WHERE tenant_id = ?",
                     (tokens, tokens, usd, usd, r["tenant_id"]))
        _event(conn, reservation_id, r["tenant_id"], "usage", {"tokens": tokens, "usd": usd})
        conn.commit()
        return {"duplicate": False, "reservation_id": reservation_id, "tokens": tokens, "usd": usd,
                "remaining_tokens": remaining_t - tokens, "remaining_usd": remaining_u - usd}
    except Exception:
        conn.rollback(); raise


def _finalise_in_tx(conn, r, tokens_used: int, usd_used: float, status: str) -> bool:
    accounted_t = int(r["tokens_used"] or 0)
    accounted_u = float(r["usd_used"] or 0.0)
    refunded_t = int(r["refunded_tokens"] or 0)
    refunded_u = float(r["refunded_usd"] or 0.0)
    remaining_t = max(0, int(r["tokens"]) - accounted_t - refunded_t)
    remaining_u = max(0.0, float(r["usd"]) - accounted_u - refunded_u)
    final_t = max(0, min(int(tokens_used), int(r["tokens"]) - refunded_t))
    final_u = max(0.0, min(float(usd_used), max(0.0, float(r["usd"]) - refunded_u)))
    extra_t = max(0, final_t - accounted_t)
    extra_u = max(0.0, final_u - accounted_u)
    credit_t = max(0, accounted_t - final_t)     # provider reported lower actual usage
    credit_u = max(0.0, accounted_u - final_u)
    if extra_t > remaining_t or extra_u > remaining_u + 1e-9:
        extra_t = min(extra_t, remaining_t)
        extra_u = min(extra_u, remaining_u)
    refund_t = remaining_t - extra_t
    refund_u = remaining_u - extra_u
    now = _now()
    cur = conn.execute(
        "UPDATE budget_reservations SET status = ?, settled_at = ?, updated_at = ?, "
        "tokens_used = ?, usd_used = ?, refunded_tokens = refunded_tokens + ?, refunded_usd = refunded_usd + ? "
        "WHERE id = ? AND status = 'open' AND settled_at IS NULL",
        (status, now, now, final_t, final_u, refund_t, refund_u, r["id"]))
    if cur.rowcount != 1:
        return False
    conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), "
                 "tokens_used = MAX(tokens_used + ? - ?, 0), usd_reserved = MAX(usd_reserved - ?, 0), "
                 "usd_used = MAX(usd_used + ? - ?, 0) WHERE tenant_id = ?",
                 (remaining_t, extra_t, credit_t, remaining_u, extra_u, credit_u, r["tenant_id"]))
    _event(conn, r["id"], r["tenant_id"], status,
           {"tokens_used": final_t, "usd_used": final_u,
            "refunded_tokens": refund_t, "refunded_usd": refund_u,
            "credited_tokens": credit_t, "credited_usd": credit_u})
    return True


def settle(conn, reservation_id: str, tokens_used: int = 0, usd_used: float = 0.0) -> bool:
    """Settle a reservation exactly once with final cumulative usage.

    Usage already recorded incrementally through :func:`usage` is not charged
    twice: only the difference to the final total moves, the unused hold is
    refunded.
    """
    try:
        tokens_used = max(0, int(tokens_used))
        usd_used = float(usd_used or 0.0)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(usd_used) or usd_used < 0:
        return False
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
        if r is None or r["status"] != "open" or r["settled_at"] is not None:
            conn.commit(); return False
        ok = _finalise_in_tx(conn, r, tokens_used, usd_used, "settled")
        conn.commit()
        return ok
    except Exception:
        conn.rollback(); raise


def cancel(conn, reservation_id: str, reason: str = "") -> dict:
    """Cancel an open reservation, refunding the unused hold; idempotent-safe."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
        if r is None or r["status"] != "open" or r["settled_at"] is not None:
            conn.commit()
            return {"cancelled": False, "reservation_id": reservation_id}
        accounted_t = int(r["tokens_used"] or 0)
        accounted_u = float(r["usd_used"] or 0.0)
        remaining_t = max(0, int(r["tokens"]) - accounted_t - int(r["refunded_tokens"] or 0))
        remaining_u = max(0.0, float(r["usd"]) - accounted_u - float(r["refunded_usd"] or 0.0))
        now = _now()
        cur = conn.execute("UPDATE budget_reservations SET status = 'cancelled', settled_at = ?, updated_at = ?, "
                           "refunded_tokens = refunded_tokens + ?, refunded_usd = refunded_usd + ? "
                           "WHERE id = ? AND status = 'open' AND settled_at IS NULL",
                           (now, now, remaining_t, remaining_u, reservation_id))
        if cur.rowcount != 1:
            conn.commit(); return {"cancelled": False, "reservation_id": reservation_id}
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), "
                     "usd_reserved = MAX(usd_reserved - ?, 0) WHERE tenant_id = ?",
                     (remaining_t, remaining_u, r["tenant_id"]))
        _event(conn, reservation_id, r["tenant_id"], "cancelled",
               {"reason": str(reason)[:200], "refunded_tokens": remaining_t, "refunded_usd": remaining_u})
        conn.commit()
        return {"cancelled": True, "reservation_id": reservation_id,
                "refunded_tokens": remaining_t, "refunded_usd": remaining_u}
    except Exception:
        conn.rollback(); raise


def refund(conn, reservation_id: str, tokens: int = 0, usd: float = 0.0) -> dict:
    """Return part of the still-held amount to the tenant budget."""
    tokens = _num(tokens, "tokens", integer=True)
    usd = _num(usd, "usd")
    conn.execute("BEGIN IMMEDIATE")
    try:
        r = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
        if r is None or r["status"] != "open" or r["settled_at"] is not None:
            conn.commit(); return {"refunded": False, "reservation_id": reservation_id}
        accounted_t = int(r["tokens_used"] or 0)
        accounted_u = float(r["usd_used"] or 0.0)
        remaining_t = max(0, int(r["tokens"]) - accounted_t - int(r["refunded_tokens"] or 0))
        remaining_u = max(0.0, float(r["usd"]) - accounted_u - float(r["refunded_usd"] or 0.0))
        if tokens > remaining_t or usd > remaining_u + 1e-9:
            raise BudgetError("refund exceeds the remaining hold")
        now = _now()
        conn.execute("UPDATE budget_reservations SET refunded_tokens = refunded_tokens + ?, "
                     "refunded_usd = refunded_usd + ?, updated_at = ? WHERE id = ?",
                     (tokens, usd, now, reservation_id))
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), "
                     "usd_reserved = MAX(usd_reserved - ?, 0) WHERE tenant_id = ?",
                     (tokens, usd, r["tenant_id"]))
        _event(conn, reservation_id, r["tenant_id"], "refunded", {"tokens": tokens, "usd": usd})
        conn.commit()
        return {"refunded": True, "reservation_id": reservation_id, "tokens": tokens, "usd": usd}
    except Exception:
        conn.rollback(); raise


def reconcile_provider_usage(conn, provider: str, provider_request_id: str, tokens: int, usd: float = 0.0,
                             *, reservation_id: str | None = None, tenant_id: str | None = None) -> dict:
    """Record provider-reported usage once and reconcile the linked reservation.

    ``(provider, provider_request_id)`` is unique, so a duplicated provider
    webhook/poll never double-charges. Returns ``duplicate: True`` when ignored.
    """
    if not provider or not provider_request_id:
        raise BudgetError("provider and provider_request_id are required")
    tokens = _num(tokens, "tokens", integer=True)
    usd = _num(usd, "usd")
    pid = "pu_" + secrets.token_hex(8)
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        dup = conn.execute("SELECT * FROM provider_usage WHERE provider = ? AND provider_request_id = ?",
                           (provider, provider_request_id)).fetchone()
        if dup is not None:
            conn.commit()
            return {"duplicate": True, "provider_usage_id": dup["id"], "reservation_id": dup["reservation_id"]}
        r = None
        if reservation_id:
            r = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
            if r is None:
                raise BudgetError("unknown reservation")
            if tenant_id and r["tenant_id"] != tenant_id:
                raise BudgetError("reservation belongs to a different tenant")
            tenant_id = r["tenant_id"]
        conn.execute("INSERT INTO provider_usage (id, tenant_id, reservation_id, provider, provider_request_id, tokens, usd, recorded_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (pid, tenant_id, reservation_id, provider, provider_request_id, tokens, usd, now))
        result = {"duplicate": False, "provider_usage_id": pid, "reservation_id": reservation_id}
        if r is not None and r["status"] == "open" and r["settled_at"] is None:
            if r["expires_at"] and r["expires_at"] <= now:
                _clear_expired_in_tx(conn, now)
            else:
                accounted_t = int(r["tokens_used"] or 0)
                accounted_u = float(r["usd_used"] or 0.0)
                available_t = int(r["tokens"]) - int(r["refunded_tokens"] or 0)
                available_u = max(0.0, float(r["usd"]) - float(r["refunded_usd"] or 0.0))
                capped = tokens > available_t or usd > available_u + 1e-9
                ok = _finalise_in_tx(conn, r, min(tokens, available_t), min(usd, available_u), "reconciled")
                result.update({"reconciled": ok, "capped": capped,
                               "requested_tokens": tokens, "requested_usd": usd})
                if capped:
                    _event(conn, reservation_id, r["tenant_id"], "provider_usage_capped",
                           {"provider_tokens": tokens, "provider_usd": usd})
        conn.commit()
        return result
    except Exception:
        conn.rollback(); raise


def reconcile(conn, older_than_seconds: float = 3600.0, usd_limit: float | None = None) -> int:
    """Crash recovery: expire holds past their TTL and settle stale open
    reservations at the reserved worst case (a request may have been sent)."""
    if usd_limit is not None:
        conn.execute("UPDATE tenant_budgets SET usd_limit = ?", (float(usd_limit),))
        conn.commit()
    cutoff = _now(-float(older_than_seconds))
    conn.execute("BEGIN IMMEDIATE")
    try:
        _clear_expired_in_tx(conn)
        rows = conn.execute("SELECT * FROM budget_reservations WHERE status = 'open' AND settled_at IS NULL AND created_at < ?",
                            (cutoff,)).fetchall()
        n = 0
        for r in rows:
            worst_t = int(r["tokens"]) - int(r["refunded_tokens"] or 0)
            worst_u = max(0.0, float(r["usd"]) - float(r["refunded_usd"] or 0.0))
            if _finalise_in_tx(conn, r, worst_t, worst_u, "reconciled_worst_case"):
                n += 1
        conn.commit()
        return n
    except Exception:
        conn.rollback(); raise


def reservation(conn, reservation_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM budget_reservations WHERE id = ?", (reservation_id,)).fetchone()
    return dict(row) if row else None


def events(conn, reservation_id: str) -> list[dict]:
    rows = conn.execute("SELECT at, event, detail FROM budget_events WHERE reservation_id = ? ORDER BY id",
                        (reservation_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        try:
            d["detail"] = json.loads(d["detail"]) if d["detail"] else None
        except ValueError:
            pass
        out.append(d)
    return out
