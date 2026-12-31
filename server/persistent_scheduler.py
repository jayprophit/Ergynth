"""Persistent reconciliation scheduler for durable asynchronous execution (Stage 165 Track A/B)."""
from __future__ import annotations
import os, secrets


class SchedulerError(ValueError):
    pass


class PersistentReconciliationScheduler:
    """Discovers durable pending executions, recovers leases and advances them using an external resolver."""

    def __init__(self, store, *, max_failures=3, claim_ttl_seconds=60, owner_id=None):
        self.store = store
        if not isinstance(max_failures, int) or max_failures < 1:
            raise SchedulerError("max_failures must be positive integer")
        self.max_failures = max_failures
        self.claim_ttl_seconds = max(1, int(claim_ttl_seconds))
        self.owner_id = owner_id if isinstance(owner_id, str) and owner_id.strip() else "scheduler-%d-%s" % (os.getpid(), secrets.token_hex(6))

    def tick(self, tenant_id, resolver, *, max_tasks=10):
        if not isinstance(tenant_id, str) or not tenant_id.strip():
            raise SchedulerError("tenant_id required")
        if not callable(resolver):
            raise SchedulerError("resolver must be callable")
        if not isinstance(max_tasks, int) or max_tasks < 1:
            raise SchedulerError("max_tasks must be positive integer")
        reclaimed = self.store.recover_expired_leases(tenant_id)
        pending = self.store.pending_reconciliation(tenant_id)[:max_tasks]
        outcomes = []
        for task in pending:
            eid = task["id"]
            try:
                claim_token = self.store.claim_reconciliation(eid, tenant_id, self.owner_id, ttl_seconds=self.claim_ttl_seconds)
            except Exception as exc:
                outcomes.append({"id": eid, "outcome": "skipped_claim", "error": type(exc).__name__ + ": " + str(exc)})
                continue
            try:
                observation = resolver(task)
                if observation is None:
                    cp = dict(self.store._row(eid, tenant_id)["checkpoint"])
                    cp["reconciliation_waiting"] = True
                    cp["reconciliation_polls"] = int(cp.get("reconciliation_polls", 0)) + 1
                    self.store.checkpoint(eid, tenant_id, cp)
                    outcomes.append({"id": eid, "outcome": "waiting_external"})
                    continue
                if not isinstance(observation, dict):
                    raise SchedulerError("resolver observation must be object or None")
                if "status" not in observation or "jobs" not in observation:
                    raise SchedulerError("resolver observation missing status or jobs")
                out = self.store.reconcile_external(eid, tenant_id, status=observation["status"],
                                                    jobs=observation["jobs"], observed_commit=observation.get("observed_commit"))
                outcomes.append({"id": eid, "outcome": "reconciled", "state": out["state"]})
            except Exception as exc:
                row = self.store._row(eid, tenant_id)
                if row["state"] in ("FAILED", "CANCELLED", "COMPLETED"):
                    outcomes.append({"id": eid, "outcome": "terminal_error", "error": type(exc).__name__ + ": " + str(exc)})
                    continue
                cp = dict(row["checkpoint"])
                failures = int(cp.get("reconcile_failures", 0)) + 1
                cp["reconcile_failures"] = failures
                cp["last_reconcile_error"] = type(exc).__name__ + ": " + str(exc)[:300]
                if failures >= self.max_failures:
                    self.store._fail(eid, tenant_id, "reconciliation failure limit reached: " + cp["last_reconcile_error"])
                    outcomes.append({"id": eid, "outcome": "failed_after_max_failures", "failures": failures})
                else:
                    self.store.checkpoint(eid, tenant_id, cp)
                    outcomes.append({"id": eid, "outcome": "retry_scheduled", "failures": failures})
            finally:
                try:
                    self.store.release_reconciliation(eid, tenant_id, self.owner_id, claim_token)
                except Exception:
                    pass
        return {"tenant_id": tenant_id, "reclaimed_leases": reclaimed, "examined": len(pending), "outcomes": outcomes}

    def run(self, tenant_id, resolver, *, max_ticks=10, max_tasks=10):
        if not isinstance(max_ticks, int) or max_ticks < 1:
            raise SchedulerError("max_ticks must be positive integer")
        ticks = []
        for _ in range(max_ticks):
            result = self.tick(tenant_id, resolver, max_tasks=max_tasks)
            ticks.append(result)
            if result["examined"] == 0 and not result["reclaimed_leases"]:
                break
        return {"tenant_id": tenant_id, "ticks": len(ticks), "results": ticks,
                "remaining_pending": len(self.store.pending_reconciliation(tenant_id))}
