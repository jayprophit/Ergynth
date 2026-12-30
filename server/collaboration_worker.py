"""Executable bounded worker loop for Ergynth's durable collaboration controller.

Workers authenticate with their registered token, discover authorised queued
work, acquire fenced leases through the controller, execute a bounded handler
in an isolated temporary workspace, heartbeat, submit authenticated evidence
and complete. It reuses collaboration_hardening/controller rather than creating
another task authority.
"""
from __future__ import annotations
import hashlib, json, os, secrets, shutil, sqlite3, tempfile, threading, time
from pathlib import Path
from . import ai_collaboration as collab, collaboration_hardening as hard, collaboration_controller as ctrl


class WorkerError(RuntimeError):
    pass


class CollaborationWorker:
    def __init__(self, conn, tenant_id, worker_id, worker_token, capabilities, handlers, *,
                 workspace_root=None, evidence_root=None, lease_seconds=60, budget_amount=0,
                 heartbeat_interval=10.0, max_attempts=3):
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
        self.heartbeat_interval = max(0.05, float(heartbeat_interval))
        self.max_attempts = max(1, min(int(max_attempts), 10))
        row = conn.execute("PRAGMA database_list").fetchone()
        db_path = row[2] if row and len(row) > 2 else ""
        self._db_path = db_path
        if evidence_root is None:
            evidence_root = os.path.join(os.path.dirname(os.path.abspath(db_path)) if db_path else tempfile.gettempdir(), "collaboration_evidence")
        self.evidence_root = os.path.abspath(evidence_root)
        os.makedirs(self.evidence_root, exist_ok=True)
        self._authenticate_capabilities()

    def _authenticate_capabilities(self):
        registered = hard.authenticate_worker(self.conn, self.tenant_id, self.worker_id, self.worker_token)
        if not self.capabilities or not set(self.capabilities).issubset(registered["capabilities"]):
            raise WorkerError("worker capability not registered")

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
        self._authenticate_capabilities()
        hard.worker_heartbeat(self.conn, self.tenant_id, self.worker_id, self.worker_token)
        work = self._next_work(cycle_id)
        if work is None:
            return {"executed": False, "reason": "no_eligible_work"}
        cycle = work["cycle_id"]
        if work["capability"] not in self.capabilities:
            raise WorkerError("capability not authorised")
        try:
            dispatch = ctrl.dispatch_work(self.conn, self.tenant_id, cycle, self.worker_id,
                                          lease_seconds=self.lease_seconds, budget_amount=self.budget_amount,
                                          work_item_id=work["id"])
        except hard.HardeningError:
            return {"executed": False, "reason": "selected_work_dispatch_rejected"}
        if not dispatch.get("dispatched"):
            return {"executed": False, "reason": dispatch.get("reason")}
        lease = dispatch["lease"]; lease_id = lease["lease_id"]; token = lease["lease_token"]; fence = lease["fencing_token"]
        reservation = dispatch.get("budget_reservation")
        workspace = tempfile.mkdtemp(prefix="collab_worker_", dir=self.workspace_root)
        stop_hb = threading.Event(); hb_error = []
        def heartbeat_loop():
            while not stop_hb.wait(self.heartbeat_interval):
                hb_conn = None
                try:
                    hb_conn = sqlite3.connect(self._db_path, timeout=15.0) if self._db_path else self.conn
                    hb_conn.row_factory = sqlite3.Row
                    hard.worker_heartbeat(hb_conn, self.tenant_id, self.worker_id, self.worker_token)
                    hard.renew_lease(hb_conn, self.tenant_id, lease_id, token, fence, self.worker_id, lease_seconds=self.lease_seconds)
                except Exception as exc:
                    hb_error.append(type(exc).__name__ + ": " + str(exc)[:120]); return
                finally:
                    if hb_conn is not None and hb_conn is not self.conn:
                        try: hb_conn.close()
                        except Exception: pass
        hb_thread = threading.Thread(target=heartbeat_loop, daemon=True)
        try:
            bound = hard.validate_lease(self.conn, self.tenant_id, lease_id, token, fence, worker_id=self.worker_id)
            if (dispatch.get("work_item_id") != work["id"] or lease.get("work_item_id") != work["id"]
                    or bound["work_item_id"] != work["id"] or bound["cycle_id"] != cycle):
                raise WorkerError("dispatch lease does not bind selected work")
            task = {"work_item_id": work["id"], "cycle_id": cycle, "capability": work["capability"],
                    "instruction": work["instruction"],
                    "requirement_ids": json.loads(work["requirement_ids_json"] or "[]"),
                    "worker_id": self.worker_id, "fencing_token": fence}
            hb_thread.start()
            result = self.handlers[work["capability"]](task, workspace)
            stop_hb.set(); hb_thread.join(timeout=2)
            if hb_error:
                raise WorkerError("lease/worker heartbeat lost: " + hb_error[0])
            if not isinstance(result, dict):
                raise WorkerError("handler must return an object")
            reference = result.get("evidence_reference") or ""
            if not isinstance(reference, str) or not reference.strip() or ".." in reference or reference.startswith("/"):
                raise WorkerError("handler must return safe evidence_reference")
            evidence_path = os.path.join(workspace, reference)
            if os.path.islink(evidence_path) or not os.path.isfile(evidence_path):
                raise WorkerError("handler evidence file missing or unsafe")
            ws_real = os.path.realpath(workspace)
            ev_real = os.path.realpath(evidence_path)
            if not ev_real.startswith(ws_real + os.sep):
                raise WorkerError("evidence path escapes workspace")
            data = Path(ev_real).read_bytes()
            digest = "sha256:" + hashlib.sha256(data).hexdigest()
            reported = result.get("evidence_digest")
            if reported is not None and reported != digest:
                raise WorkerError("reported evidence digest does not match artifact bytes")
            # Persist evidence outside the temporary workspace before cleanup.
            persisted_rel = os.path.join("collaboration_evidence", self.tenant_id, cycle, work["id"], secrets.token_hex(8) + "_" + os.path.basename(reference))
            dest = os.path.join(os.path.dirname(self.evidence_root), persisted_rel)
            if not os.path.abspath(dest).startswith(os.path.dirname(self.evidence_root) + os.sep):
                raise WorkerError("persistent evidence path unsafe")
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            Path(dest).write_bytes(data)
            if hashlib.sha256(Path(dest).read_bytes()).hexdigest() != digest.split(":", 1)[1]:
                raise WorkerError("persisted evidence verification failed")
            hard.validate_lease(self.conn, self.tenant_id, lease_id, token, fence, worker_id=self.worker_id)
            if reservation:
                hard.settle_budget_for_lease(self.conn, self.tenant_id, reservation["id"], lease_id, token, fence, self.worker_id, status="settled")
            completed = ctrl.record_worker_completion(self.conn, self.tenant_id, lease_id, token, fence,
                                                      self.worker_id, digest, persisted_rel)
            return {"executed": True, "status": "completed", "cycle_id": cycle, "work_item_id": work["id"],
                    "lease_id": lease_id, "fencing_token": fence, "evidence_digest": digest,
                    "evidence_reference": persisted_rel, "handler_output": result.get("output", {}),
                    "completion": completed}
        except Exception as exc:
            stop_hb.set()
            if hb_thread.is_alive(): hb_thread.join(timeout=2)
            if reservation:
                try: hard.settle_budget(self.conn, self.tenant_id, reservation["id"], status="released")
                except Exception: pass
            try:
                attempts = self.conn.execute("SELECT COUNT(*) FROM collaboration_leases WHERE tenant_id=? AND work_item_id=?", (self.tenant_id, work["id"])).fetchone()[0]
                if attempts >= self.max_attempts:
                    self.conn.execute("UPDATE collaboration_work_items SET status='blocked', updated_at=? WHERE tenant_id=? AND id=?",
                                      (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), self.tenant_id, work["id"]))
                    hard.release_lease(self.conn, self.tenant_id, lease_id, token, status="revoked")
                    self.conn.commit()
                else:
                    hard.release_lease(self.conn, self.tenant_id, lease_id, token, status="released")
            except Exception:
                pass
            return {"executed": False, "status": "failed", "cycle_id": cycle, "work_item_id": work["id"],
                    "lease_id": lease_id, "fencing_token": fence, "error": type(exc).__name__ + ": " + str(exc)[:300]}
        finally:
            stop_hb.set()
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
