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
        self.conn.execute("PRAGMA busy_timeout=30000")
        for attempt in range(60):
            try:
                self.conn.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 59:
                    raise
                time.sleep(0.05)
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS persistent_executions (
            id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, task_id TEXT NOT NULL, repository TEXT NOT NULL,
            expected_commit TEXT NOT NULL, candidate_tree TEXT NOT NULL, workflow_id TEXT NOT NULL,
            workflow_ref TEXT, external_run_id TEXT, required_jobs_json TEXT NOT NULL,
            state TEXT NOT NULL, checkpoint_json TEXT NOT NULL, lease_owner TEXT, lease_expires_at TEXT, lease_token TEXT,
            attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
            UNIQUE(tenant_id, task_id, repository, expected_commit))""")
        cols = {r[1] for r in self.conn.execute("PRAGMA table_info(persistent_executions)").fetchall()}
        if "lease_token" not in cols:
            self.conn.execute("ALTER TABLE persistent_executions ADD COLUMN lease_token TEXT")
        self.conn.execute("CREATE INDEX IF NOT EXISTS idx_persistent_state ON persistent_executions(state)")
        self.conn.execute("""CREATE TABLE IF NOT EXISTS persistent_execution_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, execution_id TEXT NOT NULL, tenant_id TEXT NOT NULL,
            event_type TEXT NOT NULL, detail_json TEXT NOT NULL, created_at TEXT NOT NULL)""")
        self.conn.commit()

    def close(self):
        self.conn.close()

    def _begin_immediate(self):
        for attempt in range(120):
            try:
                self.conn.execute("BEGIN IMMEDIATE")
                return
            except sqlite3.OperationalError as exc:
                if "locked" not in str(exc).lower() or attempt == 119:
                    raise
                time.sleep(0.05)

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
        def existing_row():
            return self.conn.execute("SELECT * FROM persistent_executions WHERE tenant_id=? AND task_id=? AND repository=? AND expected_commit=?",
                                     (tenant_id, task_id, repository, expected_commit)).fetchone()
        existing = existing_row()
        if existing:
            d = self._view(existing)
            if (d["candidate_tree"] != candidate_tree or d["workflow_id"] != workflow_id or
                    d["required_jobs"] != list(required_jobs) or (d["workflow_ref"] or "") != (workflow_ref or "")):
                raise PersistentExecutionError("task identity conflict: existing execution has different specification")
            d["duplicate"] = True; return d
        eid = "exec_" + secrets.token_hex(12); now = _now()
        checkpoint = {"phase": "REGISTERED", "dispatched": False, "external_run_id": None, "reconciled": False}
        self._begin_immediate()
        try:
            self.conn.execute("""INSERT INTO persistent_executions
                (id,tenant_id,task_id,repository,expected_commit,candidate_tree,workflow_id,workflow_ref,external_run_id,required_jobs_json,state,checkpoint_json,lease_owner,lease_expires_at,lease_token,attempts,last_error,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (eid, tenant_id, task_id, repository, expected_commit, candidate_tree, workflow_id, workflow_ref, None,
                 _canonical(list(required_jobs)), "REGISTERED", _canonical(checkpoint), None, None, None, 0, None, now, now))
            self.conn.commit()
        except sqlite3.IntegrityError:
            self.conn.rollback()
            existing = existing_row()
            if existing is None:
                raise
            d = self._view(existing)
            if (d["candidate_tree"] != candidate_tree or d["workflow_id"] != workflow_id or
                    d["required_jobs"] != list(required_jobs)):
                raise PersistentExecutionError("task identity conflict: existing execution has different specification")
            d["duplicate"] = True; return d
        d = self._row(eid, tenant_id); d["duplicate"] = False; return d

    def _event(self, execution_id, tenant_id, event_type, detail):
        self.conn.execute("INSERT INTO persistent_execution_events(execution_id,tenant_id,event_type,detail_json,created_at) VALUES (?,?,?,?,?)",
                          (execution_id, tenant_id, event_type, _canonical(detail), _now()))

    def transition(self, execution_id, tenant_id, to_state, *, note=""):
        if to_state not in STATES:
            raise PersistentExecutionError("unknown state")
        self._begin_immediate()
        try:
            row = self._row(execution_id, tenant_id)
            current = row["state"]
            if to_state not in ALLOWED[current]:
                raise PersistentExecutionError("invalid transition " + current + " -> " + to_state)
            cp = dict(row["checkpoint"]); cp["phase"] = to_state
            if note:
                cp.setdefault("notes", []).append(note)
            cur = self.conn.execute("UPDATE persistent_executions SET state=?, checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=? AND state=?",
                                    (to_state, _canonical(cp), _now(), execution_id, tenant_id, current))
            if cur.rowcount != 1:
                raise PersistentExecutionError("concurrent state transition conflict")
            self._event(execution_id, tenant_id, "state_transition", {"from": current, "to": to_state, "note": note})
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return self._row(execution_id, tenant_id)

    def events(self, execution_id, tenant_id):
        self._row(execution_id, tenant_id)
        rows = self.conn.execute("SELECT event_type, detail_json, created_at FROM persistent_execution_events WHERE execution_id=? AND tenant_id=? ORDER BY id", (execution_id, tenant_id)).fetchall()
        return [{"event_type": r[0], "detail": json.loads(r[1]), "created_at": r[2]} for r in rows]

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
        now = _now()
        self._begin_immediate()
        try:
            row = self._row(execution_id, tenant_id)
            if row["state"] in ("WAITING_EXTERNAL", "COMPLETED", "FAILED", "CANCELLED", "AWAITING_ACCEPTANCE"):
                raise PersistentExecutionError("worker lease not permitted in state " + row["state"])
            if row["lease_owner"] and row["lease_owner"] != owner and (row["lease_expires_at"] or "") > now:
                raise PersistentExecutionError("active lease held by another worker")
            token = "lease_" + secrets.token_hex(12)
            expires = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + max(1, int(ttl_seconds))))
            cur = self.conn.execute("UPDATE persistent_executions SET lease_owner=?, lease_expires_at=?, lease_token=?, updated_at=? WHERE id=? AND tenant_id=? AND (lease_owner IS NULL OR lease_owner=? OR lease_expires_at<=?)",
                                    (owner, expires, token, now, execution_id, tenant_id, owner, now))
            if cur.rowcount != 1:
                raise PersistentExecutionError("active lease held by another worker")
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return self._row(execution_id, tenant_id)

    def fenced_transition(self, execution_id, tenant_id, to_state, *, lease_owner, lease_token, note=""):
        row = self._row(execution_id, tenant_id)
        if row["lease_owner"] != lease_owner or row["lease_token"] != lease_token or (row["lease_expires_at"] or "") <= _now():
            raise PersistentExecutionError("stale or expired worker lease fencing rejected")
        return self.transition(execution_id, tenant_id, to_state, note=note)

    def cancel(self, execution_id, tenant_id, *, reason="cancelled"):
        row = self._row(execution_id, tenant_id)
        if row["state"] in ("COMPLETED", "FAILED", "CANCELLED"):
            raise PersistentExecutionError("cannot cancel terminal state " + row["state"])
        out = self.transition(execution_id, tenant_id, "CANCELLED", note=reason)
        cp = dict(out["checkpoint"]); cp["cancelled_reason"] = reason
        self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (_canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def record_ambiguous_dispatch(self, execution_id, tenant_id):
        row = self._row(execution_id, tenant_id)
        if row["state"] != "DISPATCHED":
            raise PersistentExecutionError("ambiguous dispatch recovery requires DISPATCHED state")
        cp = dict(row["checkpoint"]); cp["dispatch_ambiguous"] = True
        self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (_canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self._row(execution_id, tenant_id)

    def recover_ambiguous_dispatch(self, execution_id, tenant_id, *, external_run_id, observed_commit):
        row = self._row(execution_id, tenant_id)
        if row["state"] != "DISPATCHED" or not row["checkpoint"].get("dispatch_ambiguous"):
            raise PersistentExecutionError("not in ambiguous dispatch recovery state")
        if observed_commit != row["expected_commit"]:
            raise PersistentExecutionError("ambiguous dispatch commit does not match; do not redispatch automatically")
        cp = dict(row["checkpoint"]); cp.update({"dispatch_ambiguous": False, "recovered_external_run_id": str(external_run_id)})
        self.conn.execute("UPDATE persistent_executions SET external_run_id=?, checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                          (str(external_run_id), _canonical(cp), _now(), execution_id, tenant_id))
        self.conn.commit(); return self.transition(execution_id, tenant_id, "WAITING_EXTERNAL")

    def claim_reconciliation(self, execution_id, tenant_id, owner, ttl_seconds=60):
        if not isinstance(owner, str) or not owner.strip():
            raise PersistentExecutionError("reconciliation owner required")
        now = _now(); self._begin_immediate()
        try:
            row = self._row(execution_id, tenant_id)
            if row["state"] not in ("WAITING_EXTERNAL", "RECONCILING"):
                raise PersistentExecutionError("task not awaiting reconciliation")
            cp = dict(row["checkpoint"])
            current_owner = cp.get("reconcile_owner")
            expires = cp.get("reconcile_lease_expires") or ""
            if current_owner and current_owner != owner and expires > now:
                raise PersistentExecutionError("reconciliation claim held by another scheduler")
            token = "recon_" + secrets.token_hex(12)
            cp["reconcile_owner"] = owner; cp["reconcile_token"] = token
            cp["reconcile_lease_expires"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + max(1, int(ttl_seconds))))
            self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                              (_canonical(cp), now, execution_id, tenant_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise
        return token

    def release_reconciliation(self, execution_id, tenant_id, owner, token):
        self._begin_immediate()
        try:
            row = self._row(execution_id, tenant_id)
            cp = dict(row["checkpoint"])
            if cp.get("reconcile_owner") != owner or cp.get("reconcile_token") != token:
                raise PersistentExecutionError("stale reconciliation claim")
            cp.pop("reconcile_owner", None); cp.pop("reconcile_token", None); cp.pop("reconcile_lease_expires", None)
            self.conn.execute("UPDATE persistent_executions SET checkpoint_json=?, updated_at=? WHERE id=? AND tenant_id=?",
                              (_canonical(cp), _now(), execution_id, tenant_id))
            self.conn.commit()
        except Exception:
            self.conn.rollback(); raise

    def release_lease(self, execution_id, tenant_id):
        self._row(execution_id, tenant_id)
        self.conn.execute("UPDATE persistent_executions SET lease_owner=NULL, lease_expires_at=NULL, lease_token=NULL, updated_at=? WHERE id=? AND tenant_id=?",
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
            self.conn.execute("UPDATE persistent_executions SET lease_owner=NULL, lease_expires_at=NULL, lease_token=NULL, last_error='lease expired; reclaimed for safe retry', updated_at=? WHERE id=? AND tenant_id=?",
                              (_now(), row["id"], tenant_id))
            released.append(row["id"])
        self.conn.commit(); return released
