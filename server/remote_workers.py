"""Authenticated remote Hive workers (Workstream B).

Remote workers register with an owner/admin session, receive a one-time worker
token (only its SHA-256 hash is stored), and then claim/execute/complete Hive
tasks over the transport-free API. Execution evidence uses the existing
``ergynth.tool/2`` receipts and is independently verified server-side before a
task can complete.

This provides a genuine remote-worker protocol; qualification across separate
hosts depends on deploying the API endpoint and is tracked separately from
in-process/tests qualifications.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import time
import urllib.request
import urllib.error

from . import agents, hive, tools


class RemoteWorkerError(ValueError):
    pass


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf8")).hexdigest()


def register(conn, tenant_id: str, name: str, capabilities) -> dict:
    name = str(name or "").strip()
    if not name or len(name) > 120:
        raise RemoteWorkerError("worker name required (max 120 chars)")
    caps = agents._caps(list(capabilities or []))
    if not caps:
        raise RemoteWorkerError("worker needs at least one capability")
    worker_id = "rw_" + secrets.token_hex(8)
    token = "rwt_" + secrets.token_hex(24)
    now = hive._now()
    owns = not conn.in_transaction
    conn.execute("INSERT INTO remote_workers (worker_id, tenant_id, name, token_hash, capabilities, status, created_at) "
                 "VALUES (?, ?, ?, ?, ?, 'active', ?)",
                 (worker_id, tenant_id, name, _hash_token(token), json.dumps(caps), now))
    if owns:
        conn.commit()
    return {"worker_id": worker_id, "tenant_id": tenant_id, "name": name, "capabilities": caps,
            "token": token, "token_returned_once": True, "status": "active", "created_at": now}


def authenticate(conn, token: str):
    if not isinstance(token, str) or not token.startswith("rwt_"):
        return None
    row = conn.execute("SELECT * FROM remote_workers WHERE token_hash = ? AND status = 'active' AND revoked_at IS NULL",
                       (_hash_token(token),)).fetchone()
    return dict(row) if row else None


def heartbeat(conn, worker_id: str) -> dict:
    now = hive._now()
    owns = not conn.in_transaction
    conn.execute("UPDATE remote_workers SET last_heartbeat = ? WHERE worker_id = ? AND status = 'active'",
                 (now, worker_id))
    if owns:
        conn.commit()
    return {"worker_id": worker_id, "last_heartbeat": now}


def revoke(conn, tenant_id: str, worker_id: str) -> bool:
    owns = not conn.in_transaction
    cur = conn.execute("UPDATE remote_workers SET status = 'revoked', revoked_at = ? "
                       "WHERE worker_id = ? AND tenant_id = ? AND revoked_at IS NULL",
                       (hive._now(), worker_id, tenant_id))
    if owns:
        conn.commit()
    return cur.rowcount == 1


def list_workers(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT worker_id, name, capabilities, status, created_at, last_heartbeat, revoked_at "
                        "FROM remote_workers WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["capabilities"] = json.loads(d["capabilities"])
        out.append(d)
    return out


# ---------------------------------------------------------------------------
# Client used by a remote worker process / test transport
# ---------------------------------------------------------------------------
class RemoteWorker:
    """Remote worker client; uses an injected transport or HTTP base URL."""

    def __init__(self, worker_id: str, token: str, tenant_id: str, *, transport=None,
                 base_url: str = "", timeout: float = 15.0, registry=None):
        self.worker_id = worker_id
        self.token = token
        self.tenant_id = tenant_id
        self.transport = transport
        self.base_url = (base_url or "").rstrip("/")
        self.timeout = float(timeout)
        self.registry = registry or tools.default_registry()

    def _call(self, method: str, route: str, body=None) -> dict:
        if self.transport is not None:
            status, payload = self.transport(method, "/api/v1" + route, body, self.token)
        else:
            if not self.base_url:
                raise RemoteWorkerError("remote worker needs a transport or base_url")
            data = json.dumps(body).encode("utf8") if body is not None else None
            req = urllib.request.Request(self.base_url + "/api/v1" + route, data=data, method=method,
                                         headers={"Authorization": "Bearer " + self.token,
                                                  "Content-Type": "application/json"})
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    status = r.status
                    payload = json.loads(r.read().decode("utf8") or "null")
            except urllib.error.HTTPError as exc:
                status = exc.code
                try:
                    payload = json.loads(exc.read().decode("utf8") or "null")
                except Exception:  # noqa: BLE001
                    payload = {}
            except Exception as exc:  # noqa: BLE001
                raise RemoteWorkerError("remote API transport error: " + type(exc).__name__) from exc
        if status >= 400:
            msg = ""
            if isinstance(payload, dict):
                msg = str((payload.get("error") or {}).get("message", ""))[:200]
            raise RemoteWorkerError("remote API HTTP %s %s" % (status, msg))
        return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload

    def heartbeat(self):
        return self._call("POST", "/worker/heartbeat", {})

    def claim(self, hive_id: str, lease_seconds: float = 60.0):
        return self._call("POST", "/worker/claim", {"hive_id": hive_id, "lease_seconds": lease_seconds})

    def heartbeat_task(self, hive_id: str, task_id: str, lease_token: str, lease_seconds: float = 60.0):
        return self._call("POST", "/worker/hive/heartbeat",
                          {"hive_id": hive_id, "task_id": task_id, "lease_token": lease_token,
                           "lease_seconds": lease_seconds})

    def complete(self, hive_id: str, task_id: str, lease_token: str, result: dict,
                 tokens_used=None, usd_used=None):
        return self._call("POST", "/worker/hive/complete",
                          {"hive_id": hive_id, "task_id": task_id, "lease_token": lease_token,
                           "result": result,
                           "tokens_used": tokens_used, "usd_used": usd_used})

    def fail(self, hive_id: str, task_id: str, lease_token: str, error: str = ""):
        return self._call("POST", "/worker/hive/fail",
                          {"hive_id": hive_id, "task_id": task_id, "lease_token": lease_token,
                           "error": str(error)[:300]})

    def execute_claimed(self, task: dict) -> dict:
        """Execute a claimed task locally through the tool registry boundary.

        Only non-consequential tools are executed remotely; consequential tools
        remain gated by the server-side approval workflow.
        """
        hive_id, task_id = task["hive_id"], task["task_id"]
        lease = task["lease_token"]
        capability = task["capability"]
        reg = self.registry
        matches = [n for n in reg.names() if reg.describe(n)["capability"] == capability]
        if len(matches) != 1:
            self.fail(hive_id, task_id, lease, "no unambiguous local tool for capability")
            return {"task_id": task_id, "status": "failed", "error": "no local tool"}
        tool_name = matches[0]
        if tools.consequential(tool_name, capability):
            self.fail(hive_id, task_id, lease, "consequential capability cannot run on remote worker")
            return {"task_id": task_id, "status": "failed", "error": "consequential refused"}
        context = {"hive_id": hive_id, "task_id": task_id, "agent_id": task.get("owner_agent_id") or ""}
        args = task.get("payload") if isinstance(task.get("payload"), dict) else {}
        try:
            res = reg.invoke(tool_name, args, granted={capability}, tenant_id=self.tenant_id, context=context)
        except Exception as exc:  # noqa: BLE001
            self.fail(hive_id, task_id, lease, type(exc).__name__ + ": " + str(exc)[:200])
            return {"task_id": task_id, "status": "failed", "error": type(exc).__name__}
        result = {"output": res["output"], "receipt": res["receipt"], "evidence_digest": res["evidence_digest"]}
        out = self.complete(hive_id, task_id, lease, result)
        return {"task_id": task_id, "status": "completed", "evidence_digest": res["evidence_digest"],
                "server": out}

    def run_once(self, hive_id: str, lease_seconds: float = 60.0):
        self.heartbeat()
        task = self.claim(hive_id, lease_seconds)
        if not task:
            return None
        return self.execute_claimed(task)


def verify_remote_completion(conn, worker: dict, hive_id: str, task_id: str, result: dict) -> dict:
    """Server-side receipt verification binding tenant, hive, task and agent context."""
    task = hive.task_record(conn, hive_id, task_id)
    if task["tenant_id"] != worker["tenant_id"]:
        raise RemoteWorkerError("worker tenant does not own this task")
    if not isinstance(result, dict) or not isinstance(result.get("output"), object) or \
            not isinstance(result.get("receipt"), dict):
        raise RemoteWorkerError("completion requires a tool result with output and receipt")
    context = {"hive_id": hive_id, "task_id": task_id, "agent_id": task["owner_agent_id"] or ""}
    if not tools.verify_receipt(result, tenant_id=worker["tenant_id"], capability=task["capability"],
                                context=context):
        raise RemoteWorkerError("remote execution receipt failed verification")
    if result["evidence_digest"] != res_digest(result):
        raise RemoteWorkerError("evidence digest mismatch")
    return task


def res_digest(result: dict) -> str:
    return str(result.get("evidence_digest", ""))
