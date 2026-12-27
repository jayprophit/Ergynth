"""Executable development-graph task engine (Wave 8 batch 5).

Turns graph impact/task proposals into leased, retry-bounded durable tasks.
Tasks survive crashes; expired leases are reclaimed; attempts are bounded;
failures record defects into the development graph; completion requires
structured evidence. Execution handlers reuse existing Creation Engine tests
and AI full-stack repair helpers rather than duplicating them.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time

from . import creation, dev_graph


class GraphTaskError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _task_row(conn, tenant_id, project_id, task_id):
    r = conn.execute("SELECT * FROM dev_graph_tasks WHERE id = ? AND tenant_id = ? AND project_id = ?",
                     (task_id, tenant_id, project_id)).fetchone()
    if r is None:
        raise GraphTaskError("task not found")
    return r


def _event(conn, tenant_id, project_id, event, detail):
    conn.execute("INSERT INTO dev_graph_events (id, tenant_id, project_id, at, event, detail) VALUES (?,?,?,?,?,?)",
                 ("dge_" + secrets.token_hex(8), tenant_id, project_id, _now(), event,
                  json.dumps(detail or {}, sort_keys=True)[:4000]))


def enqueue_tasks(conn, tenant_id: str, project_id: str, tasks: list | None = None) -> dict:
    """Idempotently enqueue tasks from explicit proposals or graph impact."""
    proj = conn.execute("SELECT id FROM creation_projects WHERE id = ? AND tenant_id = ?", (project_id, tenant_id)).fetchone()
    if proj is None:
        raise GraphTaskError("creation project not found")
    proposals = []
    if tasks:
        if not isinstance(tasks, list):
            raise GraphTaskError("tasks must be a list")
        for t in tasks[:100]:
            if not isinstance(t, dict):
                raise GraphTaskError("task proposal must be an object")
            kind = str(t.get("kind") or t.get("task") or "run_test")[:80]
            target = str(t.get("target") or "")[:300]
            key = str(t.get("task_key") or ("%s:%s" % (kind, target or secrets.token_hex(4))))[:300]
            pr = int(t.get("priority") or 0)
            proposals.append((key, kind, target, pr, dict(t.get("payload") or {}), int(t.get("max_attempts") or 3)))
    else:
        g = dev_graph.get_graph(conn, tenant_id, project_id)
        # defects blocking project have highest priority
        for n in g["nodes"]:
            if n["kind"] == "defect":
                proposals.append(("repair:" + n["key"][7:], "repair_defect", n["key"], 100, {"message": n["attrs"].get("message", ""), "files": n["attrs"].get("files", [])}, 2))
            if n["kind"] == "task" and n["attrs"].get("status") not in ("done", "ready"):
                key = "phase:" + n["key"][5:]
                proposals.append((key, "complete_phase", n["name"], 20, {"phase": n["name"]}, 2))
        for n in g["nodes"]:
            if n["kind"] == "test":
                path = n["attrs"].get("path", n["name"])
                proposals.append(("run_test:" + path, "run_test", path, 50, {"path": path}, 3))
        if not proposals:
            proposals.append(("rerun_project_tests", "rerun_project_tests", project_id, 10, {}, 3))
    added, existing = 0, 0
    with conn:
        for key, kind, target, priority, payload, max_attempts in proposals:
            if conn.execute("SELECT 1 FROM dev_graph_tasks WHERE project_id = ? AND task_key = ?", (project_id, key)).fetchone():
                existing += 1; continue
            conn.execute("INSERT INTO dev_graph_tasks (id, tenant_id, project_id, task_key, kind, target, status, priority, attempts, max_attempts, payload, created_at, updated_at) "
                         "VALUES (?,?,?,?,?,?,'queued',?,0,?,?,?,?)",
                         ("dgt_" + secrets.token_hex(8), tenant_id, project_id, key, kind, target, max(0, min(priority, 1000)),
                          max(1, min(max_attempts, 10)), json.dumps(payload, sort_keys=True), _now(), _now()))
            added += 1
        _event(conn, tenant_id, project_id, "tasks_enqueued", {"added": added, "existing": existing})
    return {"project_id": project_id, "added": added, "existing": existing, "tasks": list_tasks(conn, tenant_id, project_id)}


def recover_expired_leases(conn, tenant_id: str, project_id: str | None = None) -> int:
    now = time.time()
    q = "SELECT id, project_id, task_key, attempts, max_attempts FROM dev_graph_tasks WHERE status = 'leased' AND lease_expires_at > 0 AND lease_expires_at < ?"
    args = [now]
    if project_id:
        q += " AND project_id = ?"; args.append(project_id)
    rows = conn.execute(q, args).fetchall()
    n = 0
    with conn:
        for r in rows:
            if int(r["attempts"]) >= int(r["max_attempts"]):
                status = "failed"
                err = "lease expired after max attempts"
            else:
                status = "queued"; err = ""
            conn.execute("UPDATE dev_graph_tasks SET status=?, lease_owner='', lease_expires_at=0, error=?, updated_at=? WHERE id=?",
                         (status, err, _now(), r["id"]))
            _event(conn, tenant_id, r["project_id"], "task_lease_expired", {"task_id": r["id"], "task_key": r["task_key"], "new_status": status})
            n += 1
    return n


def lease_task(conn, tenant_id: str, project_id: str, worker_id: str, *, kinds: list | None = None,
               ttl_seconds: int = 300) -> dict | None:
    worker_id = str(worker_id or "").strip()
    if not worker_id or len(worker_id) > 120:
        raise GraphTaskError("worker_id required")
    ttl_seconds = max(5, min(int(ttl_seconds), 3600))
    recover_expired_leases(conn, tenant_id, project_id)
    q = "SELECT * FROM dev_graph_tasks WHERE tenant_id = ? AND project_id = ? AND status = 'queued'"
    args = [tenant_id, project_id]
    if kinds:
        q += " AND kind IN (%s)" % ",".join("?" for _ in kinds); args.extend(kinds)
    q += " ORDER BY priority DESC, created_at ASC, rowid ASC LIMIT 1"
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = conn.execute(q, args).fetchone()
        if row is None:
            conn.commit(); return None
        attempts = int(row["attempts"]) + 1
        if attempts > int(row["max_attempts"]):
            conn.execute("UPDATE dev_graph_tasks SET status='failed', error='max attempts exceeded', updated_at=? WHERE id=?", (_now(), row["id"]))
            conn.commit(); return None
        now = time.time()
        conn.execute("UPDATE dev_graph_tasks SET status='leased', lease_owner=?, lease_expires_at=?, attempts=?, updated_at=? WHERE id=?",
                     (worker_id, now + ttl_seconds, attempts, _now(), row["id"]))
        _event(conn, tenant_id, project_id, "task_leased", {"task_id": row["id"], "kind": row["kind"], "target": row["target"], "worker": worker_id, "attempt": attempts})
        conn.commit()
    except Exception:
        conn.rollback(); raise
    out = dict(_task_row(conn, tenant_id, project_id, row["id"]))
    for k in ("payload", "result"):
        try: out[k] = json.loads(out[k] or "{}")
        except ValueError: out[k] = {}
    return out


def _require_lease(row, worker_id):
    if row["status"] != "leased" or row["lease_owner"] != worker_id:
        raise GraphTaskError("task lease not owned by worker")
    if float(row["lease_expires_at"] or 0) < time.time():
        raise GraphTaskError("task lease expired")


def complete_task(conn, tenant_id: str, project_id: str, task_id: str, worker_id: str,
                  result: dict, *, passed: bool, error: str = "") -> dict:
    row = _task_row(conn, tenant_id, project_id, task_id)
    _require_lease(row, worker_id)
    if not isinstance(result, dict):
        raise GraphTaskError("result evidence object required")
    evidence = dict(result)
    evidence["evidence_sha256"] = "sha256:" + hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
    attempts = int(row["attempts"])
    if passed:
        status = "completed"; err = ""
    elif attempts < int(row["max_attempts"]):
        status = "queued"; err = str(error or "attempt failed")[:500]
    else:
        status = "failed"; err = str(error or "max attempts failed")[:500]
    with conn:
        conn.execute("UPDATE dev_graph_tasks SET status=?, lease_owner='', lease_expires_at=0, result=?, error=?, updated_at=? WHERE id=?",
                     (status, json.dumps(evidence, sort_keys=True), err, _now(), task_id))
        _event(conn, tenant_id, project_id, "task_completed" if passed else "task_failed",
               {"task_id": task_id, "kind": row["kind"], "target": row["target"], "worker": worker_id,
                "passed": passed, "new_status": status, "attempts": attempts, "evidence_sha256": evidence["evidence_sha256"]})
        if not passed and status == "failed":
            dev_graph.record_defect(conn, tenant_id, project_id, "task:" + row["task_key"],
                                    "graph task failed: %s (%s)" % (row["kind"], err[:200]),
                                    files=[row["target"]] if row["target"] else [], severity="error")
    return {"task_id": task_id, "status": status, "passed": passed, "attempts": attempts,
            "evidence": evidence, "error": err}


def cancel_task(conn, tenant_id: str, project_id: str, task_id: str) -> dict:
    row = _task_row(conn, tenant_id, project_id, task_id)
    if row["status"] in ("completed", "cancelled"):
        return {"task_id": task_id, "status": row["status"], "duplicate": True}
    with conn:
        conn.execute("UPDATE dev_graph_tasks SET status='cancelled', lease_owner='', lease_expires_at=0, error='cancelled', updated_at=? WHERE id=?",
                     (_now(), task_id))
        _event(conn, tenant_id, project_id, "task_cancelled", {"task_id": task_id, "kind": row["kind"]})
    return {"task_id": task_id, "status": "cancelled", "duplicate": False}


def list_tasks(conn, tenant_id: str, project_id: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM dev_graph_tasks WHERE tenant_id = ? AND project_id = ? ORDER BY priority DESC, created_at ASC",
                        (tenant_id, project_id)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("payload", "result"):
            try: d[k] = json.loads(d[k] or "{}")
            except ValueError: d[k] = {}
        out.append(d)
    return out


def execute_task(conn, tenant_id: str, project_id: str, task: dict, worker_id: str) -> dict:
    """Execute one leased task with built-in handlers, then complete it with evidence."""
    kind = task["kind"]
    try:
        if kind in ("run_test", "rerun_project_tests"):
            res = creation.test_project(conn, tenant_id, project_id)
            passed = bool(res.get("passed"))
            out = {"tests": res.get("checks", []), "passed": passed, "status": res.get("status"),
                   "kind": res.get("kind"), "static_only": True}
            return complete_task(conn, tenant_id, project_id, task["id"], worker_id, out, passed=passed,
                                 error="" if passed else "deterministic checks failed")
        if kind == "complete_phase":
            phase = task.get("payload", {}).get("phase") or task.get("target")
            proj = creation.get_project(conn, tenant_id, project_id)
            plan = [dict(p) for p in proj.get("plan", [])]
            found = False
            for p in plan:
                if p.get("phase") == phase:
                    p["status"] = "done"; found = True
            with conn:
                conn.execute("UPDATE creation_projects SET plan = ?, updated_at = ? WHERE id = ? AND tenant_id = ?",
                             (json.dumps(plan), _now(), project_id, tenant_id))
                dev_graph.sync_project(conn, tenant_id, project_id, files=proj.get("files", {}),
                                       requirements=proj.get("requirements", []), plan=plan, team=proj.get("team", []),
                                       reason="phase_completed")
            return complete_task(conn, tenant_id, project_id, task["id"], worker_id,
                                 {"phase": phase, "found": found, "plan": plan}, passed=found,
                                 error="" if found else "phase not found in plan")
        if kind == "repair_defect":
            # deterministic repair proposal: rerun tests first; AI repair is explicitly
            # separate through fullstack_ai when configured. Never claim AI repair here.
            res = creation.test_project(conn, tenant_id, project_id)
            return complete_task(conn, tenant_id, project_id, task["id"], worker_id,
                                 {"repair_mode": "deterministic-inspection", "recheck_passed": bool(res.get("passed")),
                                  "limitations": "No source mutation performed by built-in handler; AI repair runs via fullstack_ai."},
                                 passed=bool(res.get("passed")), error="defect persists after deterministic recheck")
        raise GraphTaskError("unsupported task kind: " + str(kind))
    except Exception as exc:
        return complete_task(conn, tenant_id, project_id, task["id"], worker_id,
                             {"handler_error": type(exc).__name__ + ": " + str(exc)[:300]}, passed=False,
                             error=type(exc).__name__ + ": " + str(exc)[:300])


def run_next(conn, tenant_id: str, project_id: str, worker_id: str, *, ttl_seconds: int = 300) -> dict:
    task = lease_task(conn, tenant_id, project_id, worker_id, ttl_seconds=ttl_seconds)
    if task is None:
        return {"executed": False, "reason": "no queued tasks"}
    res = execute_task(conn, tenant_id, project_id, task, worker_id)
    return {"executed": True, "task": {k: task[k] for k in ("id", "task_key", "kind", "target", "attempts", "priority")}, "result": res}
