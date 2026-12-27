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

import concurrent.futures
import json
import threading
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
        breaker = _client_breaker(self)
        if not breaker.allow():
            raise UpstreamError("circuit breaker open for %s" % self.upstream, upstream=self.upstream)
        for attempt in range(retries + 1):
            started = time.monotonic()
            try:
                pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
                fut = pool.submit(self.transport, method, url, self._headers(idempotency_key), payload)
                try:
                    status, headers, data = fut.result(timeout=self.timeout)   # actual deadline (F118)
                finally:
                    pool.shutdown(wait=False)
            except (TimeoutError, concurrent.futures.TimeoutError) as exc:
                self._record(method, path, None, started, idempotency_key, "timeout")
                breaker.record_failure()
                last = UpstreamError("timeout after %.1fs" % self.timeout, upstream=self.upstream)
                break                                    # timeouts are not retried blindly
            except Exception as exc:                     # noqa: BLE001
                self._record(method, path, None, started, idempotency_key, "error")
                breaker.record_failure()
                raise UpstreamError("transport error: " + type(exc).__name__, upstream=self.upstream) from exc
            self._record(method, path, status, started, idempotency_key)
            if status is not None and status >= 500:
                breaker.record_failure()
            elif status is not None and status < 400:
                breaker.record_success()
            retry_safe = (method == "GET") or bool(idempotency_key)
            if status in (429, 502, 503, 504) and retry_safe and attempt < retries:
                continue                                 # F118: state-changing calls without an idempotency key are never retried
            if isinstance(headers, dict):
                got = headers.get("X-Upstream-Revision") or headers.get("x-upstream-revision")
                if status == 200 and require_pin:
                    if not got:
                        raise UpstreamError("upstream did not report a revision; pin %s cannot be verified" % self.revision,
                                            status=status, upstream=self.upstream)
                    if str(got) != self.revision:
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
        """POST /v1/chat/completions → upstream returns OpenAI-style
        {"choices": [{"message": {"content": ...}}]}; normalised to {"text": ...}."""
        data = self._call("POST", "/v1/chat/completions", {"messages": messages, "model": model}, idempotency_key)
        try:
            text = data["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise UpstreamError("genesis chat response missing choices[0].message.content", upstream=self.upstream)
        return {"text": text, "raw": data}

    def agent(self, task: str, idempotency_key: str, context: dict | None = None):
        """POST /v1/agent with the upstream field name ``task`` (POL-F116)."""
        if not idempotency_key:
            raise UpstreamError("genesis.agent requires an idempotency key", upstream=self.upstream)
        body = {"task": task}
        if context:
            body["context"] = context
        return self._call("POST", "/v1/agent", body, idempotency_key)

    def run(self, prompt: str, idempotency_key: str = "", context: dict | None = None) -> str:
        """Agent first, then chat fallback; returns plain text."""
        if not idempotency_key:
            raise UpstreamError("genesis.run requires an idempotency key", upstream=self.upstream)
        try:
            data = self.agent(prompt, idempotency_key, context)
            out = data.get("result") or data.get("output") or data.get("text") or ""
            if isinstance(out, dict):
                out = out.get("text") or json.dumps(out, sort_keys=True)
            if not out:
                # F116: an empty agent result is NOT evidence that no operation ran
                raise UpstreamError("genesis agent returned an empty result (not reinterpreted as absent work)",
                                    status=200, upstream=self.upstream)
            return str(out)
        except UpstreamError as exc:
            # F116: fall back to chat ONLY when the agent endpoint is definitively
            # absent (404/405/501). Transport errors (status None) and other
            # failures propagate instead of silently switching endpoint.
            if exc.status not in (404, 405, 501):
                raise
        return self.chat([{"role": "user", "content": prompt}], idempotency_key=idempotency_key)["text"]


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


# ---------------------------------------------------------------------------
# Versioned capability manifests, circuit breaker and health checks
# ---------------------------------------------------------------------------
CAPABILITY_MANIFEST_VERSION = "ergynth.capabilities/1"
CAPABILITY_MANIFESTS = {
    "genesis": {
        "version": "1.0", "pin": PINS["genesis"], "state": "contract-tested",
        "capabilities": ["chat", "agent", "models", "tools"],
        "note": "HTTP contract verified with deterministic fixtures; no live endpoint provisioned.",
    },
    "aetherius_one": {
        "version": "1.0", "pin": PINS["aetherius_one"], "state": "contract-tested",
        "capabilities": ["programme.tasks", "leases", "heartbeat", "recovery"],
        "note": "Contract fixtures only; upstream file-backed leasing is not distributed leasing.",
    },
    "aetherius_os": {
        "version": "1.0", "pin": None, "state": "not-connected",
        "capabilities": ["os.services", "compute.resources", "virtual.infrastructure"],
        "note": "Repository discovered (jayprophit/Aetherius-OS); live interface not yet qualified.",
    },
    "agent_bridge": {
        "version": "1.0", "pin": PINS["agent_bridge"], "state": "contract-tested",
        "capabilities": ["execution.start", "checkpoint", "verify", "finalise"],
        "note": "HTTP contract verified with deterministic fixtures; no live endpoint provisioned.",
    },
    "mat": {
        "version": "1.0", "pin": None, "state": "not-connected",
        "capabilities": ["scientific.research", "materials", "engineering", "manufacturing"],
        "note": "No canonical MAT repository/interface verified yet.",
    },
    "hive_federation": {
        "version": "1.0", "pin": None, "state": "local-only",
        "capabilities": ["identity.proof", "capability.exchange"],
        "note": "Local Ergynth Hive identity proofs exist; cross-project federation is not qualified.",
    },
}


def capability_manifests() -> dict:
    """Return a copy of the versioned capability manifests (no over-claiming)."""
    return {"schema": CAPABILITY_MANIFEST_VERSION,
            "upstreams": json.loads(json.dumps(CAPABILITY_MANIFESTS, sort_keys=True))}


class CircuitBreaker:
    """Simple bounded circuit breaker: open after consecutive failures, half-open
    after a cooldown, closes on a successful probe."""

    def __init__(self, failure_threshold: int = 3, recovery_seconds: float = 30.0, clock=time.monotonic):
        self.failure_threshold = int(failure_threshold)
        self.recovery_seconds = float(recovery_seconds)
        self._clock = clock
        self.failures = 0
        self.opened_at = None
        self._lock = threading.Lock()

    def state(self) -> str:
        with self._lock:
            if self.opened_at is None:
                return "closed"
            if self._clock() - self.opened_at >= self.recovery_seconds:
                return "half-open"
            return "open"

    def allow(self) -> bool:
        with self._lock:
            if self.opened_at is None:
                return True
            return self._clock() - self.opened_at >= self.recovery_seconds

    def record_success(self) -> None:
        with self._lock:
            self.failures = 0
            self.opened_at = None

    def record_failure(self) -> None:
        with self._lock:
            self.failures += 1
            if self.failures >= self.failure_threshold:
                self.opened_at = self._clock()


def _client_breaker(client):
    if getattr(client, "breaker", None) is None:
        client.breaker = CircuitBreaker()
    return client.breaker


def health_check(client: "EcosystemClient") -> dict:
    """Bounded GET /health with the client's circuit breaker. Returns a structured
    result and never turns a contract fixture into a claim of live connectivity."""
    breaker = _client_breaker(client)
    if not breaker.allow():
        return {"upstream": client.upstream, "ok": False, "error": "circuit_open",
                "breaker": breaker.state(), "state": "contract-tested"}
    try:
        data = client._call("GET", "/health", retries=0, require_pin=False)
        return {"upstream": client.upstream, "ok": True, "health": data,
                "breaker": breaker.state(), "state": "contract-tested"}
    except UpstreamError as exc:
        return {"upstream": client.upstream, "ok": False, "error": str(exc)[:200],
                "breaker": breaker.state(), "state": "contract-tested"}
