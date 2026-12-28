"""Executable bounded worker loop for Ergynth's durable collaboration controller.

Workers authenticate with their registered token, discover authorised queued
work, acquire fenced leases through the controller, execute a bounded handler
in an isolated temporary workspace, heartbeat, submit authenticated evidence
and complete. It reuses collaboration_hardening/controller rather than creating
another task authority.
"""
from __future__ import annotations
import hashlib, json, os, secrets, shutil, tempfile, time
from . import ai_collaboration as collab, collaboration_hardening as hard, collaboration_controller as ctrl


class WorkerError(RuntimeError):
    pass


class CollaborationWorker:
    def __init__(self, conn, tenant_id, worker_id, worker_token, capabilities, handlers, *,
                 workspace_root=None, lease_seconds=60, budget_amount=0):
        self.conn = conn; self.tenant_id = tenant_id; self.worker_id = worker_id
        self.worker_token = worker_token
        self.capabilities = list(capabilities)
        if not isinstance(handlers, dict) or not handlers:
            raise WorkerError("handlers required")
        for cap in self.capabilities:
            if cap not in handlers:
                raise WorkerError("missing handler for capability: " + str(cap))
        self.handlers = handlers; self.workspace_root = workspace_root
        self.lease_seconds = lease_seconds; self.budget_amount = budget_amount
        hard.authenticate_worker(conn, tenant_id, worker_id, worker_token)

    @classmethod
    def register(cls, conn, tenant_id, worker_id, capabilities, handlers, **kwargs):
        reg = hard.register_worker(conn, tenant_id, worker_id, capabilities)
        return cls(conn, tenant_id, worker_id, reg["token"], capabilities, handlers, **kwargs), reg["token"]

    def _next_work(self, cycle_id=None):
        caps = ",".join("?" for _ in self.capabilities)
        if cycle_id:
            rows = self.conn.execute(
                "SELECT w.*, c.status AS cycle_status FROM collaboration_work_items w JOIN collaboration_cycles c ON c.id=w.cycle_id "
                "WHERE w.tenant_id=? AND w.cycle_id=? AND w.status='queued' AND c.status IN ('running','executing') AND w.capability IN (" + caps + ") ORDER BY w.created_at,w.id LIMIT 1",
                [self.tenant_id, cycle_id] + self.capabilities).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT w.*, c.status AS cycle_status FROM collaboration_work_items w JOIN collaboration_cycles c ON c.id=w.cycle_id "
                "WHERE w.tenant_id=? AND w.status='queued' AND c.status IN ('running','executing') AND w.capability IN (" + caps + ") ORDER BY w.created_at,w.id LIMIT 1",
                [self.tenant_id] + self.capabilities).fetchall()
        return dict(rows[0]) if rows else None

    def run_once(self, cycle_id=None):
        hard.authenticate_worker(self.conn, self.tenant_id, self.worker_id, self.worker_token)
        hard.worker_heartbeat(self.conn, self.tenant_id, self.worker_id, self.worker_token)
        work = self._next_work(cycle_id)
        if work is None:
            return {"executed": False, "reason": "no_eligible_work"}
        cycle = work["cycle_id"]
        if work["capability"] not in self.capabilities:
            raise WorkerError("capability not authorised")
        dispatch = ctrl.dispatch_work(self.conn, self.tenant_id, cycle, self.worker_id,
                                      lease_seconds=self.lease_seconds, budget_amount=self.budget_amount)
        if not dispatch.get("dispatched"):
            return {"executed": False, "reason": dispatch.get("reason")}
        lease = dispatch["lease"]; lease_id = lease["lease_id"]; token = lease["lease_token"]; fence = lease["fencing_token"]
        workspace = tempfile.mkdtemp(prefix="collab_worker_", dir=self.workspace_root)
        try:
            # Ensure authority is still current immediately before side effects.
            hard.validate_lease(self.conn, self.tenant_id, lease_id, token, fence, worker_id=self.worker_id)
            task = {"work_item_id": work["id"], "cycle_id": cycle, "capability": work["capability"],
                    "instruction": work["instruction"],
                    "requirement_ids": json.loads(work["requirement_ids_json"] or "[]"),
                    "worker_id": self.worker_id, "fencing_token": fence}
            handler = self.handlers[work["capability"]]
            result = handler(task, workspace)
            if not isinstance(result, dict):
                raise WorkerError("handler must return an object")
            digest = result.get("evidence_digest") or ""
            reference = result.get("evidence_reference") or ""
            if not isinstance(digest, str) or not digest.startswith("sha256:") or len(digest) != 71:
                raise WorkerError("handler must return sha256 evidence_digest")
            if not isinstance(reference, str) or not reference.strip() or ".." in reference or reference.startswith("/"):
                raise WorkerError("handler must return safe evidence_reference")
            if not os.path.isabs(reference):
                evidence_path = os.path.join(workspace, reference)
                if not os.path.isfile(evidence_path):
                    raise WorkerError("handler evidence file missing in workspace")
            # Revalidate fencing and submit authenticated completion.
            hard.worker_heartbeat(self.conn, self.tenant_id, self.worker_id, self.worker_token)
            completed = ctrl.record_worker_completion(self.conn, self.tenant_id, lease_id, token, fence,
                                                      self.worker_id, digest, reference)
            return {"executed": True, "status": "completed", "cycle_id": cycle, "work_item_id": work["id"],
                    "lease_id": lease_id, "fencing_token": fence, "evidence_digest": digest,
                    "evidence_reference": reference, "handler_output": result.get("output", {}),
                    "completion": completed}
        except Exception as exc:
            # Never claim completion; release the lease back to the queue if still active.
            try:
                hard.release_lease(self.conn, self.tenant_id, lease_id, token, status="released")
            except Exception:
                pass
            return {"executed": False, "status": "failed", "cycle_id": cycle, "work_item_id": work["id"],
                    "lease_id": lease_id, "fencing_token": fence, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        finally:
            shutil.rmtree(workspace, ignore_errors=True)

    def run(self, *, cycle_id=None, max_work_items=5, stop_flag=None):
        processed = []
        for _ in range(max(1, min(int(max_work_items), 100))):
            if stop_flag is not None and stop_flag():
                break
            res = self.run_once(cycle_id=cycle_id)
            if not res.get("executed") and res.get("reason") == "no_eligible_work":
                break
            processed.append(res)
            if not res.get("executed"):
                break
        return {"worker_id": self.worker_id, "processed": processed,
                "completed": sum(1 for x in processed if x.get("status") == "completed")}
