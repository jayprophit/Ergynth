"""Durable job runtime (POL-WP-011) on the SQLite backend. Standard library only.

Semantics
---------
* A job is a row in ``jobs`` (tenant scoped). Creating one is a transaction;
  nothing is "executed" until a worker leases it.
* Leasing is atomic (``BEGIN IMMEDIATE`` … ``UPDATE … WHERE``): a worker gets a
  job only if it is queued, retryable, or its lease has expired. Each lease
  bumps ``fence`` — the **fencing token**. Completion/failure/heartbeat must
  present the current fence, so a worker whose lease expired can never write a
  result over a newer worker's claim.
* Failures retry up to ``max_attempts`` with exponential backoff
  (``lease_expires`` in the future = not yet eligible); after that the job goes
  to ``dead`` (dead-letter) and stays inspectable.
* Every transition writes a row to ``job_events`` (audit/evidence trail).
* Crash recovery = the same lease-expiry rule: a job whose worker died becomes
  leasable again once its lease has passed.
"""
from __future__ import annotations

import json
import secrets
from datetime import datetime, timedelta, timezone

TERMINAL = {"done", "dead", "cancelled"}


def _now(delta_seconds: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _event(conn, job_id, event, worker_id=None, detail=None):
    conn.execute("INSERT INTO job_events (job_id, at, event, worker_id, detail) VALUES (?, ?, ?, ?, ?)",
                 (job_id, _now(), event, worker_id, (json.dumps(detail)[:500] if detail is not None else None)))


def enqueue(conn, tenant_id: str, kind: str, payload: dict | None = None, max_attempts: int = 3) -> str:
    job_id = "jb_" + secrets.token_hex(8)
    conn.execute("BEGIN IMMEDIATE")
    conn.execute(
        "INSERT INTO jobs (id, tenant_id, kind, payload, status, attempts, max_attempts, fence, created_at, updated_at) "
        "VALUES (?, ?, ?, ?, 'queued', 0, ?, 0, ?, ?)",
        (job_id, tenant_id, kind[:80], json.dumps(payload or {})[:20000], int(max_attempts), _now(), _now()))
    _event(conn, job_id, "queued")
    conn.commit()
    return job_id


def lease(conn, worker_id: str, lease_seconds: float = 30.0, kinds: list[str] | None = None):
    """Atomically claim one runnable job. Returns a dict or None."""
    now = _now()
    conn.execute("BEGIN IMMEDIATE")
    try:
        params = [now, now]
        kind_sql = ""
        if kinds:
            kind_sql = " AND kind IN (%s)" % ",".join("?" * len(kinds))
            params += list(kinds)
        row = conn.execute(
            "SELECT id, kind, payload, attempts, max_attempts FROM jobs "
            "WHERE status IN ('queued', 'running') "
            "AND (status = 'queued' OR lease_expires IS NULL OR lease_expires < ?) "
            "AND (lease_expires IS NULL OR lease_expires <= ?) " + kind_sql +
            " ORDER BY created_at, id LIMIT 1", params).fetchone()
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
        return {"id": row["id"], "kind": row["kind"], "payload": json.loads(row["payload"]),
                "attempts": attempts, "max_attempts": row["max_attempts"], "fence": fence, "worker_id": worker_id}
    except Exception:
        conn.rollback()
        raise


def heartbeat(conn, job_id: str, worker_id: str, fence: int, lease_seconds: float = 30.0) -> bool:
    cur = conn.execute(
        "UPDATE jobs SET lease_expires = ?, updated_at = ? WHERE id = ? AND worker_id = ? AND fence = ? AND status = 'running'",
        (_now(lease_seconds), _now(), job_id, worker_id, fence))
    conn.commit()
    return cur.rowcount == 1


def complete(conn, job_id: str, worker_id: str, fence: int, result: dict | None = None) -> bool:
    """Mark done — only if this worker still holds the current fence."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        cur = conn.execute(
            "UPDATE jobs SET status = 'done', result = ?, lease_expires = NULL, updated_at = ? "
            "WHERE id = ? AND worker_id = ? AND fence = ? AND status = 'running'",
            (json.dumps(result or {})[:20000], _now(), job_id, worker_id, fence))
        if cur.rowcount == 1:
            _event(conn, job_id, "done", worker_id, {"fence": fence})
        conn.commit()
        return cur.rowcount == 1
    except Exception:
        conn.rollback()
        raise


def fail(conn, job_id: str, worker_id: str, fence: int, error: str, retry_delay: float | None = None) -> str:
    """Record a failure. Returns the new status: 'retrying', 'dead' or 'stale'."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute("SELECT attempts, max_attempts FROM jobs WHERE id = ? AND worker_id = ? AND fence = ? AND status = 'running'",
                           (job_id, worker_id, fence)).fetchone()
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


def cancel(conn, tenant_id: str, job_id: str) -> bool:
    cur = conn.execute(
        "UPDATE jobs SET status = 'cancelled', lease_expires = NULL, updated_at = ? "
        "WHERE id = ? AND tenant_id = ? AND status IN ('queued', 'running')",
        (_now(), job_id, tenant_id))
    if cur.rowcount == 1:
        _event(conn, job_id, "cancelled")
    conn.commit()
    return cur.rowcount == 1


def get(conn, tenant_id: str, job_id: str):
    row = conn.execute("SELECT * FROM jobs WHERE id = ? AND tenant_id = ?", (job_id, tenant_id)).fetchone()
    return dict(row) if row else None


def listing(conn, tenant_id: str, limit: int = 50, offset: int = 0):
    rows = conn.execute("SELECT * FROM jobs WHERE tenant_id = ? ORDER BY created_at DESC, id LIMIT ? OFFSET ?",
                        (tenant_id, limit, offset)).fetchall()
    return [dict(r) for r in rows]


def events(conn, job_id: str):
    return [dict(r) for r in conn.execute("SELECT at, event, worker_id, detail FROM job_events WHERE job_id = ? ORDER BY id", (job_id,))]
