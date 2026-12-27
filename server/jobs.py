"""Durable job runtime (POL-WP-011) on SQLite. Standard library only.

Hardened after review findings POL-F045…F053:
* lease enforces ``attempts < max_attempts`` and marks exhausted crash-looping
  jobs ``dead`` before choosing (F045);
* heartbeat / complete / fail require the worker's fence **and** an unexpired
  lease of that worker (F046);
* payloads, results and event details are validated JSON with explicit limits —
  never sliced strings (F047);
* the lease result carries ``tenant_id`` (F048); ``events()`` is tenant-scoped
  itself (F049); ``enqueue`` rolls back on failure (F050);
* idempotency keys dedupe submissions per tenant (F051);
* leases prefer tenants with fewer running jobs and respect a per-tenant quota
  (F052);
* cancellation is visible to running workers via ``cancel_requested`` (F053).
"""
from __future__ import annotations

import json
import math
import os
import secrets
from datetime import datetime, timedelta, timezone

MAX_PAYLOAD_BYTES = 100_000
MAX_RESULT_BYTES = 200_000
MAX_DETAIL_CHARS = 2000
DEFAULT_TENANT_QUOTA = 5


class JobError(ValueError):
    pass


def _now(delta_seconds: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _dump(obj, limit: int, what: str) -> str:
    try:
        text = json.dumps(obj if obj is not None else {})
    except (TypeError, ValueError) as exc:
        raise JobError("%s is not JSON-serialisable: %s" % (what, exc)) from exc
    if len(text) > limit:
        raise JobError("%s exceeds the %d byte limit" % (what, limit))
    return text


def _detail(obj) -> str:
    """Event details are JSON-safe and short — never a cut-off JSON string."""
    text = json.dumps(obj if obj is not None else {})
    if len(text) > MAX_DETAIL_CHARS:
        return json.dumps({"_truncated": True, "preview": text[:MAX_DETAIL_CHARS - 60]})
    return text


def _event(conn, job_id, event, worker_id=None, detail=None):
    conn.execute("INSERT INTO job_events (job_id, at, event, worker_id, detail) VALUES (?, ?, ?, ?, ?)",
                 (job_id, _now(), event, worker_id, _detail(detail)))


def _enqueue_in_tx(conn, tenant_id: str, kind: str, payload: dict | None = None,
                   max_attempts: int = 3, idempotency_key: str | None = None) -> str:
    """Insert/reuse a job within the caller's write transaction.

    Planner decomposition must link its step and enqueue its job atomically;
    this private helper never begins, commits or rolls back another unit of work.
    """
    if not conn.in_transaction:
        raise JobError("enqueue requires an active transaction")
    body = _dump(payload or {}, MAX_PAYLOAD_BYTES, "payload")
    if idempotency_key is not None:
        idempotency_key = str(idempotency_key)[:200]
    if idempotency_key:
        row = conn.execute("SELECT id FROM jobs WHERE tenant_id = ? AND idempotency_key = ?",
                           (tenant_id, idempotency_key)).fetchone()
        if row is not None:
            return row["id"]
    job_id = "jb_" + secrets.token_hex(8)
    conn.execute(
        "INSERT INTO jobs (id, tenant_id, kind, payload, status, attempts, max_attempts, fence, created_at, updated_at, idempotency_key) "
        "VALUES (?, ?, ?, ?, 'queued', 0, ?, 0, ?, ?, ?)",
        (job_id, tenant_id, kind[:80], body, int(max_attempts), _now(), _now(), idempotency_key))
    _event(conn, job_id, "queued")
    return job_id


def enqueue(conn, tenant_id: str, kind: str, payload: dict | None = None, max_attempts: int = 3,
            idempotency_key: str | None = None) -> str:
    conn.execute("BEGIN IMMEDIATE")
    try:
        job_id = _enqueue_in_tx(conn, tenant_id, kind, payload, max_attempts, idempotency_key)
        conn.commit()
        return job_id
    except Exception:
        conn.rollback()
        raise


def lease(conn, worker_id: str, lease_seconds: float = 30.0, kinds: list[str] | None = None,
          tenant_quota: int = DEFAULT_TENANT_QUOTA):
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        # F045: crash-looping jobs that exhausted their attempts never get leased again
        conn.execute(
            "UPDATE jobs SET status = 'dead', lease_expires = NULL, updated_at = ? "
            "WHERE status IN ('queued', 'running') AND attempts >= max_attempts "
            "AND (lease_expires IS NULL OR lease_expires < ?) AND (worker_id IS NOT NULL)", (now, now))
        kind_params = []
        kind_sql = ""
        if kinds:
            kind_sql = " AND j.kind IN (%s)" % ",".join("?" * len(kinds))
            kind_params = list(kinds)
        row = conn.execute(
            "SELECT j.id, j.tenant_id, j.kind, j.payload, j.attempts, j.max_attempts FROM jobs j "
            "WHERE j.status IN ('queued', 'running') "
            "AND j.attempts < j.max_attempts "
            "AND (j.status = 'queued' OR j.lease_expires IS NULL OR j.lease_expires < ?) "
            "AND (j.lease_expires IS NULL OR j.lease_expires <= ?) "
            "AND (SELECT COUNT(*) FROM jobs r WHERE r.tenant_id = j.tenant_id AND r.status = 'running' "
            "     AND r.lease_expires IS NOT NULL AND r.lease_expires >= ?) < ? " + kind_sql +
            " ORDER BY (SELECT COUNT(*) FROM jobs q WHERE q.tenant_id = j.tenant_id AND q.status = 'running' "
            "           AND q.lease_expires >= ?), j.created_at, j.id LIMIT 1",
            [now, now, now, int(tenant_quota)] + kind_params + [now]).fetchone()
        if row is None:
            conn.commit()
            return None
        fence = conn.execute("SELECT fence FROM jobs WHERE id = ?", (row["id"],)).fetchone()[0] + 1
        attempts = row["attempts"] + 1
        conn.execute(
            "UPDATE jobs SET status = 'running', worker_id = ?, lease_expires = ?, fence = ?, attempts = ?, updated_at = ? "
            "WHERE id = ?", (worker_id, _now(lease_seconds), fence, attempts, now, row["id"]))
        _event(conn, row["id"], "leased", worker_id, {"attempt": attempts, "fence": fence})
        conn.commit()
        return {"id": row["id"], "tenant_id": row["tenant_id"], "kind": row["kind"],
                "payload": json.loads(row["payload"]), "attempts": attempts,
                "max_attempts": row["max_attempts"], "fence": fence, "worker_id": worker_id}
    except Exception:
        conn.rollback()
        raise


def heartbeat(conn, job_id: str, worker_id: str, fence: int, lease_seconds: float = 30.0) -> bool:
    """Extend the lease — only by the worker that holds it, with its fence, before expiry (F046)."""
    now = _now()
    cur = conn.execute(
        "UPDATE jobs SET lease_expires = ?, updated_at = ? WHERE id = ? AND worker_id = ? AND fence = ? "
        "AND status = 'running' AND lease_expires IS NOT NULL AND lease_expires > ?",
        (_now(lease_seconds), now, job_id, worker_id, fence, now))
    conn.commit()
    return cur.rowcount == 1


def complete(conn, job_id: str, worker_id: str, fence: int, result: dict | None = None) -> bool:
    body = _dump(result or {}, MAX_RESULT_BYTES, "result")
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "UPDATE jobs SET status = 'done', result = ?, lease_expires = NULL, updated_at = ? "
            "WHERE id = ? AND worker_id = ? AND fence = ? AND status = 'running' "
            "AND lease_expires IS NOT NULL AND lease_expires > ?",
            (body, _now(), job_id, worker_id, fence, _now()))
        if cur.rowcount == 1:
            _event(conn, job_id, "done", worker_id, {"fence": fence})
        conn.commit()
        return cur.rowcount == 1
    except Exception:
        conn.rollback()
        raise


def fail(conn, job_id: str, worker_id: str, fence: int, error: str, retry_delay: float | None = None) -> str:
    """Record a failure: 'retrying' | 'dead' | 'stale' (fence/lease no longer ours)."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(
            "SELECT attempts, max_attempts FROM jobs WHERE id = ? AND worker_id = ? AND fence = ? AND status = 'running' "
            "AND lease_expires IS NOT NULL AND lease_expires > ?", (job_id, worker_id, fence, _now())).fetchone()
        if row is None:
            conn.commit()
            return "stale"
        err = str(error)[:500]
        if row["attempts"] >= row["max_attempts"]:
            conn.execute("UPDATE jobs SET status = 'dead', error = ?, lease_expires = NULL, updated_at = ? WHERE id = ?",
                         (err, _now(), job_id))
            _event(conn, job_id, "dead", worker_id, {"error": err})
            status = "dead"
        else:
            delay = retry_delay if retry_delay is not None else min(300.0, 2.0 ** row["attempts"])
            conn.execute("UPDATE jobs SET status = 'queued', error = ?, lease_expires = ?, updated_at = ? WHERE id = ?",
                         (err, _now(delay), _now(), job_id))
            _event(conn, job_id, "retry_scheduled", worker_id, {"error": err, "delay_seconds": delay})
            status = "retrying"
        conn.commit()
        return status
    except Exception:
        conn.rollback()
        raise


def _cancel_in_tx(conn, tenant_id: str, job_id: str, reason: str = "requested") -> bool:
    """Revoke any outstanding lease and record a cancellation in this transaction."""
    if not conn.in_transaction:
        raise JobError("cancellation requires an active transaction")
    cur = conn.execute(
        "UPDATE jobs SET status = 'cancelled', lease_expires = NULL, fence = fence + 1, updated_at = ? "
        "WHERE id = ? AND tenant_id = ? AND status IN ('queued', 'running')",
        (_now(), job_id, tenant_id))
    if cur.rowcount == 1:
        _event(conn, job_id, "cancelled", detail={"reason": reason})
    return cur.rowcount == 1


def cancel(conn, tenant_id: str, job_id: str) -> bool:
    conn.execute("BEGIN IMMEDIATE")
    try:
        changed = _cancel_in_tx(conn, tenant_id, job_id)
        conn.commit()
        return changed
    except Exception:
        conn.rollback()
        raise


def cancel_requested(conn, job_id: str, *, worker_id: str | None = None,
                     fence: int | None = None) -> bool:
    """Cooperative cancellation check; optionally also reject a stale lease."""
    row = conn.execute("SELECT status, worker_id, fence, lease_expires FROM jobs WHERE id = ?",
                       (job_id,)).fetchone()
    if row is None or row["status"] in ("cancelled", "dead"):
        return True
    if worker_id is not None or fence is not None:
        return (row["status"] != "running" or row["worker_id"] != worker_id
                or row["fence"] != fence or not row["lease_expires"]
                or row["lease_expires"] <= _now())
    return False


def get(conn, tenant_id: str, job_id: str):
    row = conn.execute("SELECT * FROM jobs WHERE id = ? AND tenant_id = ?", (job_id, tenant_id)).fetchone()
    return dict(row) if row else None


def listing(conn, tenant_id: str, limit: int = 50, offset: int = 0):
    rows = conn.execute("SELECT * FROM jobs WHERE tenant_id = ? ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
                        (tenant_id, limit, offset)).fetchall()
    return [dict(r) for r in rows]


def events(conn, job_id: str, tenant_id: str | None = None):
    """Job events; when tenant_id is given the query itself is tenant-scoped (F049)."""
    if tenant_id is None:
        raise JobError("tenant_id is required to read job events")
    rows = conn.execute(
        "SELECT e.at, e.event, e.worker_id, e.detail FROM job_events e JOIN jobs j ON j.id = e.job_id "
        "WHERE e.job_id = ? AND j.tenant_id = ? ORDER BY e.id", (job_id, tenant_id)).fetchall()
    return [dict(r) for r in rows]


# ---- tenant budgets with durable reservation ids (POL-F056/074/081/082/083) ----
def budget_reserve(conn, tenant_id: str, tokens: int, usd: float = 0.0):
    """Atomically reserve tokens (and USD) for one inference call.

    Returns a reservation id (str) or None when the limit would be exceeded.
    Reservations are durable rows so settlement is idempotent and a crash
    leaves a reconcilable record; inspect `budget_reconcile` for cleanup.
    """
    tokens = max(0, int(tokens))
    usd = float(usd or 0.0)
    if not math.isfinite(usd) or usd < 0:            # POL-F106: NaN/inf/negative rejected
        return None
    if usd > 1_000_000:                              # absurd ceiling sanity bound
        return None
    rid = "br_" + secrets.token_hex(8)
    conn.execute("BEGIN IMMEDIATE")
    try:
        conn.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id) VALUES (?)", (tenant_id,))
        row = conn.execute("SELECT token_limit, tokens_reserved, tokens_used, usd_limit, usd_reserved, usd_used "
                           "FROM tenant_budgets WHERE tenant_id = ?", (tenant_id,)).fetchone()
        if row["tokens_used"] + row["tokens_reserved"] + tokens > row["token_limit"]:
            conn.commit(); return None
        try:
            try:
                env_ceiling = float(os.environ.get("POLSIA_MAX_SPEND_USD", "0") or 0)
            except ValueError:
                env_ceiling = 0.0
            if not math.isfinite(env_ceiling) or env_ceiling <= 0:
                env_ceiling = 0.0
        except ValueError:
            env_ceiling = 0.0
        ceiling = row["usd_limit"] if row["usd_limit"] > 0 else env_ceiling   # POL-F082
        if usd > 0 and (ceiling <= 0 or row["usd_used"] + row["usd_reserved"] + usd > ceiling + 1e-9):
            conn.commit(); return None
        if usd > 0:
            # POL-F097: the ceiling is also a SYSTEM-WIDE cap across all tenants
            totals = conn.execute("SELECT COALESCE(SUM(usd_used + usd_reserved), 0) FROM tenant_budgets").fetchone()[0]
            if totals + usd > env_ceiling + 1e-9:
                conn.commit(); return None
        conn.execute("INSERT INTO budget_reservations (id, tenant_id, tokens, usd, created_at) VALUES (?, ?, ?, ?, ?)",
                     (rid, tenant_id, tokens, usd, _now()))
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = tokens_reserved + ?, usd_reserved = usd_reserved + ? WHERE tenant_id = ?",
                     (tokens, usd, tenant_id))
        conn.commit()
        return rid
    except Exception:
        conn.rollback(); raise


def budget_settle(conn, reservation_id: str, tokens_used: int = 0, usd_used: float = 0.0) -> bool:
    """Settle a reservation exactly once. Returns False if unknown or already settled."""
    tokens_used = max(0, int(tokens_used)); usd_used = max(0.0, float(usd_used or 0))
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT tenant_id, tokens, usd, settled_at FROM budget_reservations WHERE id = ?",
                           (reservation_id,)).fetchone()
        if row is None or row["settled_at"]:
            conn.commit(); return False
        t_used = min(tokens_used, row["tokens"]); u_used = min(usd_used, row["usd"])
        conn.execute("UPDATE budget_reservations SET settled_at = ?, tokens_used = ?, usd_used = ? WHERE id = ?",
                     (_now(), t_used, u_used, reservation_id))
        conn.execute("UPDATE tenant_budgets SET tokens_reserved = MAX(tokens_reserved - ?, 0), tokens_used = tokens_used + ?, "
                     "usd_reserved = MAX(usd_reserved - ?, 0), usd_used = usd_used + ? WHERE tenant_id = ?",
                     (row["tokens"], t_used, row["usd"], u_used, row["tenant_id"]))
        conn.commit(); return True
    except Exception:
        conn.rollback(); raise


def budget_reconcile(conn, older_than_seconds: float = 3600.0, usd_limit: float | None = None) -> int:
    """Crash recovery: settle stale open reservations (releasing their hold).

    With usd_limit given, also sets tenant_budgets.usd_limit (POL-F082 ceiling).
    """
    if usd_limit is not None:
        conn.execute("UPDATE tenant_budgets SET usd_limit = ?", (float(usd_limit),)); conn.commit()
    cutoff = _now(-older_than_seconds)
    rows = conn.execute("SELECT id FROM budget_reservations WHERE settled_at IS NULL AND created_at < ?", (cutoff,)).fetchall()
    n = 0
    for r in rows:
        # POL-F098: an interrupted external request may already have incurred cost —
        # settle at the reserved amount (worst case) rather than clearing it at zero.
        row = conn.execute("SELECT tokens, usd FROM budget_reservations WHERE id = ?", (r["id"],)).fetchone()
        if budget_settle(conn, r["id"], row["tokens"] if row else 0, row["usd"] if row else 0.0):
            n += 1
    return n
