"""Durable asynchronous execution and recovery store (Stage 163 Track B/C / persistent self-building foundation)."""
from __future__ import annotations
import json, secrets, sqlite3, time

STATES = ("REGISTERED", "AUTHORIZED", "DISPATCHED", "WAITING_EXTERNAL",
          "RECONCILING", "VERIFYING", "AWAITING_ACCEPTANCE", "COMPLETED", "FAILED", "CANCELLED")
ALLOWED = {
    "REGISTERED": {"AUTHORIZED", "CANCELLED"},
    "AUTHORIZED": {"DISPATCHED", "CANCELLED"},
    "DISPATCHED": {"WAITING_EXTERNAL", "RECONCILING", "FAILED", "CANCELLED"},
    "WAITING_EXTERNAL": {"RECONCILING", "FAILED", "CANCELLED"},
    "RECONCILING": {"VERIFYING", "WAITING_EXTERNAL", "FAILED", "CANCELLED"},
    "VERIFYING": {"AWAITING_ACCEPTANCE", "FAILED", "CANCELLED"},
    "AWAITING_ACCEPTANCE": {"COMPLETED", "FAILED", "CANCELLED"},
    "COMPLETED": set(), "FAILED": set(), "CANCELLED": set(),
}


class PersistentExecutionError(ValueError):
    pass


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


class PersistentExecutionStore:
    """SQLite-backed durable execution state machine. A controller timeout never marks an external operation failed."""

    def __init__(self, path="persistent_execution.db"):
        if not isinstance(path, str) or not path:
            raise PersistentExecutionError("database path required")
        self.path = path
        self.conn = sqlite3.connect(path, timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS persistent_executions (
            id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, task_id TEXT NOT NULL, repository TEXT NOT NULL,
            expected_commit TEXT NOT NULL, candidate_tree TEXT NOT NULL, workflow_id TEXT NOT NULL,
            workflow_ref TEXT, external_run_id TEXT, required_jobs_json TEXT NOT NULL,
            state TEXT NOT NULL, checkpoint_json TEXT NOT NULL, lease_owner TEXT, lease_expires_at TEXT,
            attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(tenant_id, task_id, repository, expected_commit))""")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_persistent_state ON persistent_executions(state)")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _row(self, execution_id, tenant_id=None):
        if tenant_id is None:
            row = self.conn.execute("SELECT * FROM persistent_executions WHERE id=?", (execution_id,)).fetchone()
        else:
            row = self.conn.execute("SELECT * FROM persistent_executions WHERE id=? AND tenant_id=?", (execution_id, tenant_id)).fetchone()
        if row is None:
            raise LookupError("execution not found")
        return self._view(row)

    @staticmethod
    def _view(row):
        d = dict(row)
        d["required_jobs"] = json.loads(d.pop("required_jobs_json"))
        d["checkpoint"] = json.loads(d.pop("checkpoint_json"))
        return d

    def register(self, tenant_id, task_id, repository, expected_commit, candidate_tree, workflow_id,
                 required_jobs, workflow_ref=""):
        for name, value in (("tenant_id", tenant_id), ("task_id", task_id), ("repository", repository),
                            ("expected_commit", expected_commit), ("candidate_tree", candidate_tree),
                            ("workflow_id", workflow_id)):
            if not isinstance(value, str) or not value.strip():
                raise PersistentExecutionError(name + " required")
        if not isinstance(required_jobs, (list, tuple)) or not required_jobs or any(not isinstance(j, str) or not j.strip() for j in required_jobs):
            raise PersistentExecutionError("required_jobs must be a non-empty list of strings")
        existing = self.conn.execute("SELECT * FROM persistent_executions WHERE tenant_id=? AND task_id=? AND repository=? AND expected_commit=?",
                                     (tenant_id, task_id, repository, expected_commit)).fetchone()
        if existing:
            d = self._view(existing); d["duplicate"] = True; return d
        eid = "exec_" + secrets.token_hex(12); now = _now()
        checkpoint = {"phase": "REGISTERED", "dispatched": False, "external_run_id": None, "reconciled": False}
        self.conn.execute("""INSERT INTO persistent_executions
            (id,tenant_id,task_id,repository,expected_commit,candidate_tree,workflow_id,workflow_ref,external_run_id,required_jobs_json,state,checkpoint_json,lease_owner,lease_expires_at,attempts,last_error,created_at,updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (eid, tenant_id, task_id, repository, expected_commit, candidate_tree, workflow_id, workflow_ref, None,
             _canonical(list(required_jobs)), "REGISTERED", _canonical(checkpoint), None, None, 0, None, now, now))
        self.conn.commit(); d = self._row(eid, tenant_id); d["duplicate"] = False; return d

    def transition(self, execution_id, tenant_id, to_state, *, note=""):
        row = self._row(execution_id, tenant_id)
        if to_state not in STATES:
            raise PersistentExecutionError("unknown state")
        if to_state not in ALLOWED[row["state"]]:
            raise PersistentExecutionError("invalid transition " + row["state"] + " -> " + to_state)
        cp = dict(row["checkpoint"]); cp["phase"] = to_state
        if note:
            cp.setdefault("notes", []).append(note)
        self.conn.execute("UPDATE persistent_executions SET state=?, checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (to_state, _canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def checkpoint(self, execution_id, tenant_id, data):
        row = self._row(execution_id, tenant_id)
        if not isinstance(data, dict):
            raise PersistentExecutionError("checkpoint must be an object")
        cp = dict(row["checkpoint"]); cp.update(data)
        cp["phase"] = row["state"]
        self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (_canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def record_dispatch(self, execution_id, tenant_id, external_run_id, dispatched_commit, required_jobs):
        row = self._row(execution_id, tenant_id)
        if row["state"] != "DISPATCHED":
            raise PersistentExecutionError("dispatch recording requires DISPATCHED state")
        if dispatched_commit != row["expected_commit"]:
            raise PersistentExecutionError("dispatched commit does not match expected commit")
        cp = dict(row["checkpoint"]); cp.update({"dispatched": True, "external_run_id": str(external_run_id),
                                                  "dispatched_commit": dispatched_commit,
                                                  "required_jobs": list(required_jobs)})
        self.conn.execute("UPDATE persistent_executions SET external_run_id=?, checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (str(external_run_id), _canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self.transition(execution_id, tenant_id, "WAITING_EXTERNAL")

    def acquire_lease(self, execution_id, tenant_id, owner, ttl_seconds=60):
        if not isinstance(owner, str) or not owner.strip():
            raise PersistentExecutionError("lease owner required")
        row = self._row(execution_id, tenant_id)
        if row["state"] == "WAITING_EXTERNAL":
            raise PersistentExecutionError("worker must be released while waiting for external CI")
        if row["lease_owner"] and row["lease_owner"] != owner:
            expiry = row["lease_expires_at"] or ""
            if expiry > _now():
                raise PersistentExecutionError("active lease held by another worker")
        expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + max(1, int(ttl_seconds))))
        self.conn.execute("UPDATE persistent_executions SET lease_owner=?, lease_expires_at=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (owner, expires, _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def release_lease(self, execution_id, tenant_id):
        self._row(execution_id, tenant_id)
        self.conn.execute("UPDATE persistent_executions SET lease_owner=NULL, lease_expires_at=NULL, updated_at=? WHERE id=? AND tenant_id=?",
                          (_now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def reconcile_external(self, execution_id, tenant_id, *, status, jobs, observed_commit=None):
        row = self._row(execution_id, tenant_id)
        if row["state"] not in ("WAITING_EXTERNAL", "RECONCILING"):
            raise PersistentExecutionError("execution not waiting for external reconciliation")
        cp = dict(row["checkpoint"])
        if observed_commit is not None and observed_commit != row["expected_commit"]:
            self._fail(execution_id, tenant_id, "observed commit mismatch"); raise PersistentExecutionError("observed commit mismatch")
        if status not in ("completed", "in_progress", "cancelled", "timed_out", "failure", "success"):
            raise PersistentExecutionError("unsupported external status")
        if not isinstance(jobs, list):
            raise PersistentExecutionError("jobs must be list")
        cp["external_status"] = status; cp["reconciled"] = True; cp["observed_jobs"] = jobs
        if status in ("success", "completed"):
            have = {j.get("name"): j.get("conclusion") for j in jobs if isinstance(j, dict)}
            required = cp.get("required_jobs") or row["required_jobs"]
            if not all(have.get(name) == "success" for name in required):
                self._fail(execution_id, tenant_id, "required CI jobs not all successful")
                raise PersistentExecutionError("required CI jobs not all successful")
            cp["verified_required_jobs"] = True
            self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                              (_canonical(cp), _now(), execution_id, tenant_id))
            self.conn.commit()
            self.transition(execution_id, tenant_id, "RECONCILING")
            self.transition(execution_id, tenant_id, "VERIFYING")
            self.transition(execution_id, tenant_id, "AWAITING_ACCEPTANCE")
            return self._row(execution_id, tenant_id)
        if status in ("failure", "cancelled", "timed_out"):
            self._fail(execution_id, tenant_id, "external CI " + status)
            return self._row(execution_id, tenant_id)
        cp["worker_released"] = True; cp["external_pending"] = True
        self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (_canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def _fail(self, execution_id, tenant_id, reason):
        cp = json.loads(self.conn.execute("SELECT checkpoint_json FROM persistent_executions WHERE id=? AND tenant_id=?",
                                          (execution_id, tenant_id)).fetchone()[0])
        cp["failure_reason"] = reason
        self.conn.execute("UPDATE persistent_executions SET state='FAILED', checkpoint_json=?, last_error=?, lease_owner=NULL, lease_expires_at=NULL, updated_at=? WHERE id=? AND tenant_id=?",
                          (_canonical(cp), reason, _now(), execution_id, tenant_id))
        self.conn.commit()

    def pending_reconciliation(self, tenant_id):
        rows = self.conn.execute("SELECT * FROM persistent_executions WHERE tenant_id=? AND state IN ('WAITING_EXTERNAL','RECONCILING') ORDER BY created_at,id",
                                 (tenant_id,)).fetchall()
        return [self._view(r) for r in rows]

    def recover_expired_leases(self, tenant_id, now=None):
        now = now or _now(); released = []
        rows = self.conn.execute("SELECT * FROM persistent_executions WHERE tenant_id=? AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL AND lease_expires_at < ?",
                                 (tenant_id, now)).fetchall()
        for row in rows:
            self.conn.execute("UPDATE persistent_executions SET lease_owner=NULL, lease_expires_at=NULL, last_error='lease expired; reclaimed for safe retry', updated_at=? WHERE id=? AND tenant_id=?",
                              (_now(), row["id"], tenant_id))
            released.append(row["id"])
        self.conn.commit(); return released
