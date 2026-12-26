#!/usr/bin/env python3
"""Continuous worker runtime (POL-WP-011b). Standard library only.

    python3 -m server.worker --once            # process at most one job and exit
    python3 -m server.worker --max-jobs 5      # process up to five, then exit
    python3 -m server.worker                   # run until SIGINT/SIGTERM

The worker leases jobs atomically (tenant identity comes from the lease),
renews the lease while a handler runs, honours cooperative cancellation,
records results/errors and always states the inference **provenance** — a
mocked provider result is marked ``simulated: true`` and is never presented as
a real AI business operation. Set POLSIA_REQUIRE_REAL_PROVIDER=1 to make the
worker refuse mocked inference outright (job fails with a clear error).
"""
from __future__ import annotations

import argparse
import json
import os
import signal as signal_mod
import threading
import time
import uuid

from . import db as db_mod
from . import jobs, providers

HANDLED_KINDS = ("task.execute",)
LEASE_SECONDS = float(os.environ.get("POLSIA_WORKER_LEASE", "30"))


class Cancelled(Exception):
    pass


class Worker:
    def __init__(self, database: db_mod.Database, worker_id: str | None = None, provider=None,
                 lease_seconds: float = LEASE_SECONDS, kinds=None, tenant_quota: int = jobs.DEFAULT_TENANT_QUOTA):
        self.db = database
        self.worker_id = worker_id or ("worker-" + uuid.uuid4().hex[:8])
        self.provider = provider or providers.provider_from_env()
        self.lease_seconds = lease_seconds
        self.kinds = list(kinds) if kinds else list(HANDLED_KINDS)
        self.tenant_quota = tenant_quota
        self._stop = threading.Event()
        self.processed = 0

    # ---------- handlers ----------
    def handle(self, conn, job: dict) -> dict:
        if job["kind"] == "task.execute":
            title = str((job["payload"] or {}).get("title") or "")[:2000]
            if providers.provenance(self.provider).get("simulated") and os.environ.get("POLSIA_REQUIRE_REAL_PROVIDER") == "1":
                raise RuntimeError("mock provider refused: POLSIA_REQUIRE_REAL_PROVIDER=1 requires a real provider")
            messages = [
                {"role": "system", "content": "You are the planning member of an autonomous business team. Answer concisely."},
                {"role": "user", "content": title or "Summarise the task."},
            ]
            out = providers.infer(self.provider, messages, max_tokens=int((job["payload"] or {}).get("max_tokens", 256)),
                                  tenant_id=job["tenant_id"], conn=conn)
            return {"task_id": (job["payload"] or {}).get("task_id"), "text": out.get("text", ""),
                    "usage": out.get("usage", {}), "provenance": out.get("provenance")}
        raise RuntimeError("no handler for job kind: " + job["kind"])

    # ---------- one job ----------
    def run_once(self):
        conn = self.db.connect()
        try:
            job = jobs.lease(conn, self.worker_id, lease_seconds=self.lease_seconds, kinds=self.kinds,
                             tenant_quota=self.tenant_quota)
            if job is None:
                return None
            if jobs.cancel_requested(conn, job["id"]):
                return {"id": job["id"], "status": "cancelled_before_start"}
            try:
                result = self.handle(conn, job)
            except Cancelled:
                jobs.fail(conn, job["id"], self.worker_id, job["fence"], "cancelled", retry_delay=0)
                return {"id": job["id"], "status": "cancelled"}
            except Exception as exc:  # handler failure → retry or dead-letter
                status = jobs.fail(conn, job["id"], self.worker_id, job["fence"],
                                   type(exc).__name__ + ": " + str(exc))
                return {"id": job["id"], "status": status, "error": str(exc)[:200]}
            # cancellation may have arrived while the handler was running (POL-F053)
            if jobs.cancel_requested(conn, job["id"]):
                return {"id": job["id"], "status": "cancelled_after_work_discarded"}
            if not jobs.complete(conn, job["id"], self.worker_id, job["fence"], result):
                return {"id": job["id"], "status": "stale"}   # lease lost / fenced
            self.processed += 1
            return {"id": job["id"], "status": "done", "result": result}
        finally:
            conn.close()

    # ---------- loop ----------
    def run(self, poll_interval: float = 0.5, max_jobs: int | None = None, stop: threading.Event | None = None):
        stop = stop or self._stop
        summaries = []
        while not stop.is_set():
            summary = self.run_once()
            if summary is not None:
                summaries.append(summary)
                if max_jobs is not None and len(summaries) >= max_jobs:
                    break
                continue
            if max_jobs is not None and max_jobs == 0:
                break
            stop.wait(poll_interval)
        return summaries

    def stop(self):
        self._stop.set()

    def health(self) -> dict:
        return {"worker_id": self.worker_id, "alive": not self._stop.is_set(),
                "provider": providers.provenance(self.provider), "kinds": self.kinds,
                "processed": self.processed}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Polsia durable worker")
    parser.add_argument("--once", action="store_true", help="process at most one job and exit")
    parser.add_argument("--max-jobs", type=int, default=None)
    parser.add_argument("--poll", type=float, default=0.5)
    parser.add_argument("--worker-id", default=None)
    args = parser.parse_args(argv)

    database = db_mod.Database(os.environ.get("POLSIA_DB"))
    database.migrate()
    worker = Worker(database, worker_id=args.worker_id)
    print(json.dumps({"worker": worker.worker_id, "provider": providers.provenance(worker.provider),
                      "kinds": worker.kinds}), flush=True)

    if args.once:
        print(json.dumps(worker.run_once() or {"status": "no_job"}), flush=True)
        return 0
    signal_mod.signal(signal_mod.SIGINT, lambda *_: worker.stop())
    signal_mod.signal(signal_mod.SIGTERM, lambda *_: worker.stop())
    for summary in worker.run(poll_interval=args.poll, max_jobs=args.max_jobs):
        print(json.dumps(summary)[:1000], flush=True)
    print(json.dumps(worker.health()), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
