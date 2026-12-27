#!/usr/bin/env python3
"""Continuous worker runtime (POL-WP-011b; hardened per POL-F066…F080).

    python3 -m server.worker --once            # at most one job, then exit
    python3 -m server.worker --max-jobs 5      # up to five, streaming each summary
    python3 -m server.worker                   # run until SIGINT/SIGTERM

Lifecycle: registered in ``workers`` (id, pid, host…), heartbeat row updated
every poll; while a job runs a background thread on its **own connection**
renews the lease every third of the lease duration (F066). If renewal fails
(lease lost / job cancelled) the loss flag flips, the provider transport's
cancellation callback sees it (F069) and any result is discarded. Summaries
are yielded as a generator — nothing accumulates in memory (F067) and the CLI
prints each one immediately (F068). ``--max-jobs 0`` processes nothing and
negative values are rejected (F080).
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import signal as signal_mod
import socket
import threading
import time
import uuid

from . import db as db_mod
from . import jobs, providers

HANDLED_KINDS = ("task.execute", "plan.step", "hive.task")
LEASE_SECONDS = float(os.environ.get("POLSIA_WORKER_LEASE", "30"))


class Worker:
    def __init__(self, database: db_mod.Database, worker_id: str | None = None, provider=None,
                 lease_seconds: float = LEASE_SECONDS, kinds=None, tenant_quota: int = jobs.DEFAULT_TENANT_QUOTA,
                 register: bool = True):
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        self.db = database
        self.worker_id = worker_id or ("worker-" + uuid.uuid4().hex[:8])
        self.provider = provider or providers.provider_from_env()
        self.lease_seconds = float(lease_seconds)
        self.kinds = list(kinds) if kinds else list(HANDLED_KINDS)
        self.tenant_quota = tenant_quota
        self._stop = threading.Event()
        self.processed = 0
        if register:
            self._register()

    # ---------- registry / health (F078) ----------
    def _register(self):
        conn = self.db.connect()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO workers (worker_id, hostname, pid, kinds, provider, status, started_at, last_heartbeat, processed) "
                "VALUES (?, ?, ?, ?, ?, 'idle', ?, ?, 0)",
                (self.worker_id, socket.gethostname()[:80], os.getpid(), json.dumps(self.kinds),
                 json.dumps(providers.provenance(self.provider)), jobs._now(), jobs._now()))
            conn.commit()
        finally:
            conn.close()

    def _set_status(self, status: str):
        conn = self.db.connect()
        try:
            conn.execute("UPDATE workers SET status = ?, last_heartbeat = ?, processed = ? WHERE worker_id = ?",
                         (status, jobs._now(), self.processed, self.worker_id))
            conn.commit()
        finally:
            conn.close()

    def health(self) -> dict:
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT * FROM workers WHERE worker_id = ?", (self.worker_id,)).fetchone()
        finally:
            conn.close()
        return {"worker_id": self.worker_id, "alive": not self._stop.is_set(),
                "provider": providers.provenance(self.provider), "kinds": self.kinds,
                "processed": self.processed, "registered": dict(row) if row else None}

    def close(self):
        self._stop.set()
        try:
            self._set_status("stopped")
        except Exception:
            pass

    # ---------- handlers ----------
    def handle(self, conn, job: dict, signal=None) -> dict:
        if job["kind"] == "task.execute":
            if providers.provenance(self.provider).get("simulated") and os.environ.get("POLSIA_REQUIRE_REAL_PROVIDER") == "1":
                raise RuntimeError("mock provider refused: POLSIA_REQUIRE_REAL_PROVIDER=1 requires a real provider")
            title = str((job["payload"] or {}).get("title") or "")[:2000]
            messages = [
                {"role": "system", "content": "You are the planning member of an autonomous business team. Answer concisely."},
                {"role": "user", "content": title or "Summarise the task."},
            ]
            out = providers.infer(self.provider, messages, max_tokens=int((job["payload"] or {}).get("max_tokens", 256)),
                                  tenant_id=job["tenant_id"], conn=conn, signal=signal,
                                  timeout=self.lease_seconds * 0.8)
            return {"task_id": (job["payload"] or {}).get("task_id"), "text": out.get("text", ""),
                    "usage": out.get("usage", {}), "provenance": out.get("provenance")}
        if job["kind"] == "plan.step":
            return self._handle_plan_step(conn, job, signal)
        if job["kind"] == "hive.task":
            from . import hive
            return hive.handle_job(conn, job, self.worker_id)
        raise RuntimeError("no handler for job kind: " + job["kind"])

    def _handle_plan_step(self, conn, job: dict, signal=None) -> dict:
        """WP-052d/067: execute one dependency-ready plan step through the tool
        registry with its assigned agent. Stale jobs (superseded revision or
        reassigned step) are refused rather than executed."""
        from . import agents, planner, tools
        payload = job["payload"] or {}
        tenant, plan_id, step_key, cap = job["tenant_id"], payload.get("plan_id"), payload.get("step_key"), payload.get("capability")
        revision = payload.get("revision")
        if type(revision) is not int:
            raise RuntimeError("plan.step job lacks an explicit revision")
        plan = planner.get_plan(conn, tenant, plan_id)
        if plan["revision"] != revision or plan["status"] != "approved":
            raise RuntimeError("stale or unapproved plan.step job refused")
        step = next((s for s in plan["steps"] if s["key"] == step_key), None)
        if step is None or step.get("job_id") != job["id"] or step["capability"] != cap:
            raise RuntimeError("stale or mismatched plan.step job refused")

        if payload != planner._step_job_payload(plan, step):
            raise RuntimeError("leased payload does not match the approved plan step")

        # A requested capability is NOT a grant. Only the authoritative
        # tenant/assignment/lease check can supply one.
        def authority(c):
            return agents.authorize_step(c, tenant, plan_id, revision, step_key, cap,
                                         job["id"], worker_id=self.worker_id, fence=job["fence"], expected_payload=payload)

        grant = authority(conn)
        agent_id = grant["agent_id"]
        reg = tools.default_registry()
        matches = [n for n in reg.names() if reg.describe(n)["capability"] == cap]
        if len(matches) != 1:
            raise RuntimeError("capability has no unambiguous registered tool")

        def cancelled():
            if self._stop.is_set():
                return True
            if signal is not None:
                check_signal = signal if callable(signal) else getattr(signal, "is_set", None)
                if not callable(check_signal) or check_signal():
                    return True
            check = self.db.connect()
            try:
                # Re-read authority using a fresh connection; a revoked agent,
                # changed assignment, expired fence or revised plan cancels.
                return authority(check)["agent_id"] != agent_id
            except agents.AgentError:
                return True
            finally:
                check.close()

        context = {"plan_id": plan_id, "revision": revision, "step_key": step_key,
                   "job_id": job["id"], "agent_id": agent_id}
        receipt = reg.invoke(matches[0], payload.get("args", {}), granted=grant["granted"],
                             tenant_id=tenant, signal=cancelled, context=context)
        return {**context, "capability": cap, "evidence_digest": receipt["evidence_digest"],
                "receipt": receipt["receipt"], "output": receipt["output"]}

    # ---------- one job ----------
    def run_once(self):
        conn = self.db.connect()
        lost = threading.Event()
        stop_hb = threading.Event()
        hb_thread = None
        try:
            job = jobs.lease(conn, self.worker_id, lease_seconds=self.lease_seconds, kinds=self.kinds,
                             tenant_quota=self.tenant_quota)
            if job is None:
                return None
            self._set_status("busy")

            def heartbeat_loop():
                # own connection, created in this thread (sqlite connections are thread-affine)
                hb_conn = self.db.connect()
                try:
                    interval = max(0.1, self.lease_seconds / 4.0)
                    while not stop_hb.wait(interval):
                        try:
                            ok = jobs.heartbeat(hb_conn, job["id"], self.worker_id, job["fence"], lease_seconds=self.lease_seconds)
                            hb_conn.execute("UPDATE workers SET last_heartbeat = ? WHERE worker_id = ?", (jobs._now(), self.worker_id))
                            hb_conn.commit()
                        except Exception:
                            ok = False
                        if not ok:
                            lost.set()                      # lease lost → cancel work (F066/F069)
                            return
                finally:
                    try:
                        hb_conn.close()
                    except Exception:
                        pass
            hb_thread = threading.Thread(target=heartbeat_loop, daemon=True)
            hb_thread.start()

            def cancelled():
                if lost.is_set() or self._stop.is_set():
                    return True
                c = self.db.connect()
                try:
                    return jobs.cancel_requested(c, job["id"], worker_id=self.worker_id, fence=job["fence"])
                finally:
                    c.close()

            try:
                result = self.handle(conn, job, signal=cancelled)
            except Exception as exc:
                if lost.is_set():
                    return {"id": job["id"], "status": "lease_lost"}
                msg = self.provider.redact(str(exc))
                status = jobs.fail(conn, job["id"], self.worker_id, job["fence"], type(exc).__name__ + ": " + msg[:300])
                return {"id": job["id"], "status": status, "error": msg[:200]}
            finally:
                stop_hb.set()
                if hb_thread is not None:
                    hb_thread.join(timeout=1.0)
            if lost.is_set() or self._stop.is_set():
                return {"id": job["id"], "status": "lease_lost"}      # discard result (F066)
            c = self.db.connect()
            try:
                if jobs.cancel_requested(c, job["id"]):
                    return {"id": job["id"], "status": "cancelled_after_work_discarded"}
                if jobs.cancel_requested(c, job["id"], worker_id=self.worker_id, fence=job["fence"]):
                    return {"id": job["id"], "status": "lease_lost"}
            finally:
                c.close()
            if not jobs.complete(conn, job["id"], self.worker_id, job["fence"], result):
                return {"id": job["id"], "status": "lease_lost"}
            self.processed += 1
            self._set_status("idle")
            return {"id": job["id"], "status": "done", "result": result}
        finally:
            stop_hb.set()
            conn.close()

    # ---------- loop (generator: no accumulation — F067/F068) ----------
    def run(self, poll_interval: float = 0.5, max_jobs: int | None = None, stop: threading.Event | None = None):
        if max_jobs is not None and max_jobs < 0:
            raise ValueError("max_jobs must be zero or positive")
        stop = stop or self._stop
        done = 0
        while not stop.is_set():
            if max_jobs is not None and done >= max_jobs:
                return
            self._set_status("idle")
            summary = self.run_once()
            if summary is not None:
                done += 1
                yield summary
                continue
            stop.wait(poll_interval)

    def stop(self):
        self._stop.set()


def safe_summary(summary, limit: int = 1500) -> dict:
    """A valid, bounded summary for logs — never a truncated JSON string (POL-F090)."""
    if not isinstance(summary, dict):
        return {"status": "unknown"}
    out = {k: v for k, v in summary.items() if k != "result"}
    res = summary.get("result")
    if isinstance(res, dict):
        out["result"] = {k: (str(v)[:limit] if isinstance(v, str) else v) for k, v in res.items()}
    if isinstance(out.get("error"), str):
        out["error"] = out["error"][:300]
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description="Polsia durable worker")
    parser.add_argument("--once", action="store_true", help="process at most one job and exit")
    parser.add_argument("--max-jobs", type=int, default=None)
    parser.add_argument("--poll", type=float, default=0.5)
    parser.add_argument("--worker-id", default=None)
    args = parser.parse_args(argv)
    if args.max_jobs is not None and args.max_jobs < 0:
        parser.error("--max-jobs must be zero or positive")
    if args.poll <= 0:
        parser.error("--poll must be positive")

    database = db_mod.Database(os.environ.get("POLSIA_DB"))
    database.migrate()
    worker = Worker(database, worker_id=args.worker_id)
    print(json.dumps({"worker": worker.worker_id, "provider": providers.provenance(worker.provider),
                      "kinds": worker.kinds}), flush=True)
    try:
        if args.once:
            if args.max_jobs == 0:
                print(json.dumps({"status": "no_job"}), flush=True)
                return 0
            print(json.dumps(safe_summary(worker.run_once() or {"status": "no_job"})), flush=True)
            return 0
        if args.max_jobs != 0:
            signal_mod.signal(signal_mod.SIGINT, lambda *_: worker.stop())
            signal_mod.signal(signal_mod.SIGTERM, lambda *_: worker.stop())
            for summary in worker.run(poll_interval=args.poll, max_jobs=args.max_jobs):
                print(json.dumps(safe_summary(summary)), flush=True)      # streamed, always valid JSON
    finally:
        worker.close()
        print(json.dumps({"worker": worker.worker_id, "processed": worker.processed, "status": "stopped"}), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
