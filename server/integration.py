"""Revision-pinned consumer adapters for the shared ecosystem (POL-F102).

Ergynth *consumes* these authorities — it never reimplements them:
  * Genesis       (Hive Mind / intelligence)       pinned afe45f43
  * Aetherius ONE (programme control / leases)     pinned becb3e05
  * Agent Bridge  (tool execution lifecycle)       pinned 5c700d65

Live endpoints/credentials are not provisioned (£0), so every adapter talks
through an injectable ``transport(method, url, headers, body) -> (status, headers, json)``
and is qualified today with deterministic contract fixtures only. No socket is
opened unless a production transport is explicitly supplied.
"""
from __future__ import annotations

import json
import time
import urllib.parse

PINS = {"genesis": "afe45f43", "aetherius_one": "becb3e05", "agent_bridge": "5c700d65"}
STATES = ("contract-tested", "locally-integrated", "simulated", "live")


class UpstreamError(Exception):
    def __init__(self, message: str, status: int | None = None, upstream: str = ""):
        super().__init__(message)
        self.status = status
        self.upstream = upstream


class EcosystemClient:
    """Common HTTP/JSON contract client with provenance, idempotency and bounded retries."""

    upstream = ""

    def __init__(self, base_url: str, transport=None, revision: str | None = None,
                 timeout: float = 10.0, token: str = ""):
        self.base_url = (base_url or "").rstrip("/")
        self.transport = transport
        self.revision = revision or PINS.get(self.upstream, "")
        self.timeout = float(timeout)
        self._token = token
        self.calls: list[dict] = []          # provenance / audit trail (no secrets)

    # -- plumbing -----------------------------------------------------------
    def _headers(self, idempotency_key: str | None) -> dict:
        h = {"Accept": "application/json", "Content-Type": "application/json",
             "X-Ergynth-Client": "ergynth-integration/1", "X-Ergynth-Pin": self.revision}
        if self._token:
            h["Authorization"] = "Bearer " + self._token
        if idempotency_key:
            h["X-Idempotency-Key"] = str(idempotency_key)
        return h

    def _call(self, method: str, path: str, body: dict | None = None,
              idempotency_key: str | None = None, retries: int = 1, require_pin: bool = True) -> dict:
        if self.transport is None:
            raise UpstreamError("no transport configured (live binding not qualified)", upstream=self.upstream)
        url = self.base_url + path
        payload = json.dumps(body, sort_keys=True).encode("utf8") if body is not None else None
        last: Exception | None = None
        for attempt in range(retries + 1):
            started = time.monotonic()
            try:
                status, headers, data = self.transport(method, url, self._headers(idempotency_key), payload)
            except TimeoutError as exc:
                self._record(method, path, None, started, idempotency_key, "timeout")
                last = UpstreamError("timeout after %.1fs" % self.timeout, upstream=self.upstream)
                break                                    # timeouts are not retried blindly
            except Exception as exc:                     # noqa: BLE001
                self._record(method, path, None, started, idempotency_key, "error")
                raise UpstreamError("transport error: " + type(exc).__name__, upstream=self.upstream) from exc
            self._record(method, path, status, started, idempotency_key)
            if status in (429, 502, 503, 504) and attempt < retries:
                continue                                 # bounded retry for transient failures only
            if isinstance(headers, dict):
                got = headers.get("X-Upstream-Revision") or headers.get("x-upstream-revision")
                if status == 200 and require_pin and got and not str(got).startswith(self.revision[:7]):
                    raise UpstreamError("upstream revision %s does not match pinned %s" % (got, self.revision),
                                        status=status, upstream=self.upstream)
            if status != 200:
                msg = ""
                if isinstance(data, dict):
                    msg = str(data.get("error") or data.get("message") or "")[:200]
                raise UpstreamError("HTTP %s%s" % (status, (": " + msg) if msg else ""), status=status, upstream=self.upstream)
            if not isinstance(data, dict):
                raise UpstreamError("malformed JSON body", status=status, upstream=self.upstream)
            return data
        raise last or UpstreamError("call failed", upstream=self.upstream)

    def _record(self, method, path, status, started, idem, error=""):
        self.calls.append({"upstream": self.upstream, "revision": self.revision, "method": method,
                           "path": path, "status": status, "idempotency_key": idem,
                           "latency_ms": int((time.monotonic() - started) * 1000), "error": error})

    def provenance(self) -> dict:
        return {"upstream": self.upstream, "pinned_revision": self.revision, "state": "contract-tested",
                "calls": len(self.calls)}


class GenesisClient(EcosystemClient):
    """Genesis Hive Mind consumer. INTERNAL-ONLY: never expose to public tenants."""
    upstream = "genesis"
    exposure = "internal"

    def health(self): return self._call("GET", "/health", require_pin=False)
    def models(self): return self._call("GET", "/v1/models")
    def tools(self): return self._call("GET", "/v1/tools")
    def chat(self, messages, model: str = "", idempotency_key: str | None = None):
        return self._call("POST", "/v1/chat/completions", {"messages": messages, "model": model}, idempotency_key)
    def agent(self, prompt: str, session_id: str = "", idempotency_key: str | None = None):
        if not idempotency_key:
            raise UpstreamError("genesis.agent requires an idempotency key", upstream=self.upstream)
        return self._call("POST", "/v1/agent", {"prompt": prompt, "session_id": session_id}, idempotency_key)
    def run(self, prompt: str, **kw):
        return (self.agent(prompt, **kw).get("output") or self.chat([{"role": "user", "content": prompt}], **kw).get("text") or "")


class AetheriusOneClient(EcosystemClient):
    """Aetherius ONE programme-control consumer (task/lease/digest lifecycle).
    NOTE: upstream is file-backed today; not qualified distributed leasing (INF-149)."""
    upstream = "aetherius_one"

    def register_task(self, task: dict, idempotency_key: str):
        if not idempotency_key:
            raise UpstreamError("register_task requires an idempotency key", upstream=self.upstream)
        return self._call("POST", "/programme/tasks", task, idempotency_key)
    def get_task(self, task_id: str):
        return self._call("GET", "/programme/tasks/" + urllib.parse.quote(task_id, safe=""))
    def acquire_lease(self, task_id: str, worker_id: str, ttl_seconds: int = 60):
        return self._call("POST", "/programme/tasks/%s/lease" % urllib.parse.quote(task_id, safe=""),
                          {"worker_id": worker_id, "ttl_seconds": int(ttl_seconds)})
    def heartbeat(self, task_id: str, lease_token: str):
        return self._call("POST", "/programme/tasks/%s/heartbeat" % urllib.parse.quote(task_id, safe=""),
                          {"lease_token": lease_token})
    def complete(self, task_id: str, lease_token: str, evidence_digest: str, ok: bool = True):
        if not evidence_digest:
            raise UpstreamError("complete requires an evidence digest", upstream=self.upstream)
        return self._call("POST", "/programme/tasks/%s/complete" % urllib.parse.quote(task_id, safe=""),
                          {"lease_token": lease_token, "evidence_digest": evidence_digest, "ok": ok})
    def recover_expired(self):
        return self._call("POST", "/programme/recover", {})


class AgentBridgeClient(EcosystemClient):
    """Agent Bridge execution-contract consumer: start → checkpoint → verify → finalise."""
    upstream = "agent_bridge"

    def start(self, execution_id: str, plan: dict, capability: str, idempotency_key: str):
        if not idempotency_key:
            raise UpstreamError("start requires an idempotency key", upstream=self.upstream)
        return self._call("POST", "/bridge/v1/executions",
                          {"execution_id": execution_id, "plan": plan, "capability": capability}, idempotency_key)
    def checkpoint(self, execution_id: str, step: str, state: dict):
        return self._call("POST", "/bridge/v1/executions/%s/checkpoint" % urllib.parse.quote(execution_id, safe=""),
                          {"step": step, "state": state})
    def verify(self, execution_id: str, evidence: dict):
        return self._call("POST", "/bridge/v1/executions/%s/verify" % urllib.parse.quote(execution_id, safe=""), {"evidence": evidence})
    def finalise(self, execution_id: str, result: dict, idempotency_key: str = ""):
        return self._call("POST", "/bridge/v1/executions/%s/finalise" % urllib.parse.quote(execution_id, safe=""),
                          {"result": result}, idempotency_key or None)
