"""Versioned JSON API — transport-free core (POL-WP-004; hardened per POL-F001..F013).

``Api.handle(method, path, body, token, client)`` returns ``(status, payload)``
and never touches a socket. Every call opens its own short-lived database
connection from the ``Database`` (POL-F001) and commits its unit of work in one
transaction (POL-F006). Auth endpoints are rate limited (POL-F003), inputs are
type-checked (POL-F010), list endpoints paginate (POL-F013), writes require an
owner/admin role (POL-F007).

Routes (v1):
  GET  /api/v1/health
  POST /api/v1/auth/register   {email, password, tenant_name}
  POST /api/v1/auth/login      {email, password}
  POST /api/v1/auth/logout     (bearer)
  GET  /api/v1/me              (bearer)
  GET  /api/v1/companies?limit=&offset=     POST /api/v1/companies {name}
  GET  /api/v1/tasks?limit=&offset=         POST /api/v1/tasks {title, company_id?}
"""
from __future__ import annotations

import json
import time
from collections import defaultdict, deque
from datetime import datetime, timezone

from . import approvals as approvals_mod
from . import auth
from . import dashboard as dashboard_mod
from . import db as db_mod
from . import finance as fin_mod
from . import jobs as jobs_mod
from . import remote_workers as remote_workers_mod

API_PREFIX = "/api/v1"
WRITE_ROLES = {"owner", "admin"}
MAX_LIMIT, DEFAULT_LIMIT = 200, 50


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def err(status: int, code: str, message: str, extra=None):
    body = {"error": {"code": code, "message": message}}
    if extra:
        body["error"].update(extra)
    return status, body


class RateLimiter:
    """Sliding-window limiter: max ``limit`` calls per ``window`` seconds per key."""

    def __init__(self, limit: int, window: float, clock=time.monotonic):
        self.limit, self.window, self._clock = limit, window, clock
        self._hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = self._clock()
        q = self._hits[key]
        while q and now - q[0] > self.window:
            q.popleft()
        if len(q) >= self.limit:
            return False
        q.append(now)
        return True


class Api:
    def __init__(self, database, auth_limit: int = 10, auth_window: float = 300.0):
        self.db = database if isinstance(database, db_mod.Database) else None
        if self.db is None:
            raise TypeError("Api() needs a server.db.Database instance")
        self.auth_limiter = RateLimiter(auth_limit, auth_window)

    # ---------- helpers ----------
    @staticmethod
    def _s(data, key, max_len=500):
        """Strict string field (POL-F010): non-strings are rejected, never coerced."""
        v = data.get(key)
        if v is None:
            return None
        if not isinstance(v, str):
            return False
        v = v.strip()
        if len(v) > max_len:
            return False
        return v

    @staticmethod
    def _json_body(body):
        if body is None:
            return {}
        if isinstance(body, (bytes, bytearray)):
            if len(body) > 1024 * 1024:
                return None
            try:
                body = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                return None
        return body if isinstance(body, dict) else None

    @staticmethod
    def _page(query: dict):
        try:
            limit = int(query.get("limit", [DEFAULT_LIMIT])[0])
            offset = int(query.get("offset", [0])[0])
        except (TypeError, ValueError):
            return None
        if limit < 0 or offset < 0 or limit > MAX_LIMIT:
            return None
        return ("LIMIT %d OFFSET %d" % (limit or DEFAULT_LIMIT, offset)), limit, offset

    # ---------- dispatch ----------
    def handle(self, method: str, path: str, body=None, token: str | None = None, client: str = "local"):
        method = (method or "GET").upper()
        raw_path = path or "/"
        path_only, _, qs = raw_path.partition("?")
        query: dict = {}
        for part in qs.split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                query.setdefault(k, []).append(v)
        if not path_only.startswith(API_PREFIX):
            return err(404, "not_found", "Unknown route")
        route = path_only[len(API_PREFIX):] or "/"
        data = self._json_body(body)
        if data is None:
            return err(400, "bad_request", "Body must be a JSON object of at most 1 MiB")

        if route == "/health" and method == "GET":
            # liveness only: the process answers (no schema claim)
            return 200, {"ok": True, "service": "polsia-backend", "api": "v1",
                         "database": self.db.health(), "time": _now()}

        if route == "/ready" and method == "GET":
            # readiness: reachable AND schema at the expected version (POL-F023)
            r = self.db.readiness()
            return (200 if r["ok"] else 503), {"ok": r["ok"], "readiness": r, "time": _now()}

        if route in ("/auth/register", "/auth/login") and method == "POST":
            if not self.auth_limiter.allow("auth:" + client):
                return err(429, "rate_limited", "Too many attempts. Try again later.", {"retry_after_seconds": 300})
            return self._register(data) if route.endswith("register") else self._login(data)

        conn = self.db.connect()
        try:
            # ---- authenticated remote-worker routes (worker token, not a user session) ----
            if route.startswith("/worker/"):
                if not token:
                    return err(401, "unauthorized", "Worker token required")
                worker = remote_workers_mod.authenticate(conn, token)
                if worker is None:
                    return err(401, "unauthorized", "Invalid, revoked or inactive worker token")
                if method != "POST":
                    return err(405, "method_not_allowed", "Worker routes are POST")
                caps = json.loads(worker["capabilities"])
                from . import hive as hive_mod
                from . import tools as tools_mod
                if route == "/worker/heartbeat":
                    return 200, {"data": remote_workers_mod.heartbeat(conn, worker["worker_id"])}
                if route == "/worker/claim":
                    hive_id = self._s(data, "hive_id", 80)
                    if not hive_id:
                        return err(422, "invalid_hive", "hive_id is required")
                    lease = data.get("lease_seconds", 60)
                    if isinstance(lease, bool) or not isinstance(lease, (int, float)) or not (1 <= float(lease) <= 3600):
                        return err(422, "invalid_lease", "lease_seconds must be 1..3600")
                    own = conn.execute("SELECT tenant_id FROM hive_identities WHERE hive_id = ?",
                                       (hive_id,)).fetchone()
                    if own is None or own["tenant_id"] != worker["tenant_id"]:
                        return err(404, "not_found", "Hive not found for this worker")
                    try:
                        task = hive_mod.claim_next_task(conn, hive_id, caps, worker_id=worker["worker_id"],
                                                        lease_seconds=float(lease))
                    except hive_mod.HiveError as exc:
                        return err(404, "not_found", str(exc))
                    return 200, {"data": task}
                if route == "/worker/hive/heartbeat":
                    hive_id, task_id = self._s(data, "hive_id", 80), self._s(data, "task_id", 80)
                    lease_token = self._s(data, "lease_token", 200)
                    lease = data.get("lease_seconds", 60)
                    if not hive_id or not task_id or not lease_token:
                        return err(422, "invalid_request", "hive_id, task_id and lease_token are required")
                    if isinstance(lease, bool) or not isinstance(lease, (int, float)) or not (1 <= float(lease) <= 3600):
                        return err(422, "invalid_lease", "lease_seconds must be 1..3600")
                    try:
                        task_row = hive_mod.task_record(conn, hive_id, task_id)
                    except hive_mod.HiveError as exc:
                        return err(404, "not_found", str(exc))
                    if task_row["tenant_id"] != worker["tenant_id"]:
                        return err(404, "not_found", "Task not found for this worker")
                    ok = hive_mod.heartbeat_task(conn, hive_id, task_id, lease_token, float(lease))
                    if not ok:
                        return err(409, "lease_lost", "Task lease is missing, expired or fenced")
                    return 200, {"data": {"task_id": task_id, "renewed": True}}
                if route == "/worker/hive/complete":
                    hive_id, task_id = self._s(data, "hive_id", 80), self._s(data, "task_id", 80)
                    lease_token = self._s(data, "lease_token", 200)
                    result = data.get("result")
                    if not hive_id or not task_id or not lease_token or not isinstance(result, dict):
                        return err(422, "invalid_request", "hive_id, task_id, lease_token and result object are required")
                    try:
                        task = remote_workers_mod.verify_remote_completion(conn, worker, hive_id, task_id, result)
                        out = hive_mod.complete_task(conn, hive_id, task_id, lease_token, result,
                                                     result.get("evidence_digest"),
                                                     tokens_used=data.get("tokens_used"),
                                                     usd_used=data.get("usd_used"))
                    except remote_workers_mod.RemoteWorkerError as exc:
                        return err(422, "invalid_evidence", str(exc))
                    except hive_mod.HiveError as exc:
                        return err(409, "lease_conflict", str(exc))
                    return 200, {"data": out}
                if route == "/worker/hive/fail":
                    hive_id, task_id = self._s(data, "hive_id", 80), self._s(data, "task_id", 80)
                    lease_token = self._s(data, "lease_token", 200)
                    if not hive_id or not task_id or not lease_token:
                        return err(422, "invalid_request", "hive_id, task_id and lease_token are required")
                    try:
                        task_row = hive_mod.task_record(conn, hive_id, task_id)
                    except hive_mod.HiveError as exc:
                        return err(404, "not_found", str(exc))
                    if task_row["tenant_id"] != worker["tenant_id"]:
                        return err(404, "not_found", "Task not found for this worker")
                    try:
                        out = hive_mod.fail_task(conn, hive_id, task_id, lease_token,
                                                 self._s(data, "error", 300) or "remote failure")
                    except hive_mod.HiveError as exc:
                        return err(409, "lease_conflict", str(exc))
                    return 200, {"data": out}
                return err(404, "not_found", "Unknown worker route")

            if route == "/auth/logout" and method == "POST":
                if not token:
                    return err(401, "unauthorized", "Bearer token required")
                auth.revoke_session(conn, token)
                return 204, None

            if (route not in ("/me", "/companies", "/tasks", "/jobs", "/accounts", "/journal", "/trial-balance", "/workers", "/workers/remote", "/approvals", "/notifications")
                    and not route.startswith("/jobs/") and not route.startswith("/approvals/") and not route.startswith("/notifications/")
                    and not route.startswith("/workers/remote/") and not route.startswith("/mat") and not route.startswith("/business")
                    and not route.startswith("/hive") and not route.startswith("/ecosystem") and not route.startswith("/requirements")
                    and not route.startswith("/equipment") and not route.startswith("/dependencies")
                    and not route.startswith("/creation")
                    and not route.startswith("/providers") and not route.startswith("/knowledge") and not route.startswith("/repositories") and not route.startswith("/execution") and not route.startswith("/native-tools") and not route.startswith("/capital") and not route.startswith("/ai-collaboration")):
                return err(404, "not_found", "Unknown route")

            if not token:
                return err(401, "unauthorized", "Bearer token required")
            row = auth.resolve_session(conn, token)
            if row is None:
                return err(401, "unauthorized", "Session expired or invalid")
            user = {"user_id": row["user_id"], "email": row["email"], "role": row["role"], "tenant_id": row["tenant_id"]}

            if route == "/me" and method == "GET":
                return 200, {"data": {"id": user["user_id"], "email": user["email"], "role": user["role"],
                                       "tenant_id": user["tenant_id"]}}

            if route == "/ai-collaboration" or route.startswith("/ai-collaboration/"):
                from . import ai_collaboration as collab
                from . import collaboration_hardening as hard
                from . import collaboration_controller as ctrl
                from . import verification_authority as va
                from . import attestation_verifier as av
                from urllib.parse import parse_qs, unquote
                query = parse_qs(qs)
                if route == "/ai-collaboration/protocols" and method == "GET":
                    collab.ensure_improved_development_loop(conn)
                    return 200, {"data": collab.list_protocols(conn)}
                if route == "/ai-collaboration/workers":
                    if method == "POST":
                        if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot register workers")
                        try:
                            out = hard.register_worker(conn, user["tenant_id"], self._s(data, "worker_id", 300), data.get("capabilities") or [])
                            return 201, {"data": out}
                        except (ValueError, TypeError, hard.HardeningError) as exc:
                            conn.rollback(); return err(422, "validation_error", str(exc))
                    return err(405, "method_not_allowed", "Unsupported worker method")
                if route == "/ai-collaboration/workers/heartbeat" and method == "POST":
                    try:
                        out = hard.worker_heartbeat(conn, user["tenant_id"], self._s(data, "worker_id", 300), self._s(data, "worker_token", 300))
                        return 200, {"data": out}
                    except (ValueError, hard.HardeningError) as exc:
                        conn.rollback(); return err(422, "validation_error", str(exc))
                if route == "/ai-collaboration/workers/revoke" and method == "POST":
                    if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot revoke workers")
                    try:
                        out = hard.revoke_worker(conn, user["tenant_id"], self._s(data, "worker_id", 300))
                        return 200, {"data": out}
                    except (ValueError, hard.HardeningError) as exc:
                        conn.rollback(); return err(422, "validation_error", str(exc))
                if route == "/ai-collaboration/cycles":
                    if method == "GET":
                        return 200, {"data": collab.list_cycles(conn, user["tenant_id"], status=query.get("status", [None])[0])}
                    if method == "POST":
                        if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot create collaboration cycles")
                        try:
                            collab.ensure_improved_development_loop(conn)
                            out = collab.create_cycle(conn, user["tenant_id"], self._s(data, "objective", 10000),
                                reviewer_id=self._s(data, "reviewer_id", 300), executor_id=self._s(data, "executor_id", 300),
                                project_id=str(data.get("project_id", "")), repository_id=str(data.get("repository_id", "")),
                                business_id=str(data.get("business_id", "")), programme_id=str(data.get("programme_id", "")),
                                provider_id=str(data.get("provider_id", "")), model_id=str(data.get("model_id", "")),
                                max_iterations=int(data.get("max_iterations", 3)), budget_minor=int(data.get("budget_minor", 0)),
                                idempotency_key=str(data.get("idempotency_key", "")), actor=user["user_id"])
                            conn.commit(); return 201, {"data": out}
                        except (ValueError, TypeError) as exc:
                            conn.rollback(); return err(422, "validation_error", str(exc))
                        except LookupError as exc:
                            conn.rollback(); return err(409, "conflict", str(exc))
                    return err(405, "method_not_allowed", "Unsupported cycle method")
                parts = [unquote(p) for p in route[len("/ai-collaboration/cycles/"):].split("/") if p] if route.startswith("/ai-collaboration/cycles/") else []
                if len(parts) == 1 and method == "GET":
                    try: return 200, {"data": collab.get_cycle(conn, user["tenant_id"], parts[0])}
                    except LookupError as exc: return err(404, "not_found", str(exc))
                if len(parts) == 2:
                    cid, action = parts
                    if method == "GET" and action in ("messages", "events", "outbox"):
                        try:
                            if action == "messages": data_out = collab.list_messages(conn, user["tenant_id"], cid)
                            elif action == "events": data_out = collab.events(conn, user["tenant_id"], cid)
                            else: data_out = ctrl.pending_outbox(conn, user["tenant_id"], cid)
                            return 200, {"data": data_out}
                        except LookupError as exc: return err(404, "not_found", str(exc))
                    if method == "POST":
                        if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot modify collaboration cycles")
                        try:
                            if action == "report":
                                cyc_now = collab.get_cycle(conn, user["tenant_id"], cid)
                                if cyc_now["status"] in ("completed", "rejected", "failed", "emergency_stopped", "paused"):
                                    return err(409, "cycle_not_dispatchable", "Cycle is not dispatchable")
                                out = collab.build_review_report(conn, user["tenant_id"], cid, summary=str(data.get("summary", "")),
                                    test_evidence=data.get("test_evidence"), ci_status=data.get("ci_status"),
                                    changed_paths=data.get("changed_paths"), open_blockers=data.get("open_blockers"),
                                    evidence_refs=data.get("evidence_refs"))
                                conn.commit(); return 201, {"data": out}
                            if action == "review":
                                cyc_now = collab.get_cycle(conn, user["tenant_id"], cid)
                                if cyc_now["status"] in ("completed", "rejected", "failed", "emergency_stopped", "paused"):
                                    return err(409, "cycle_not_dispatchable", "Cycle is not dispatchable")
                                hard.validate_instruction(self._s(data, "content", 200000))
                                out = collab.record_review_response(conn, user["tenant_id"], cid,
                                    parent_message_id=self._s(data, "parent_message_id", 300), content=self._s(data, "content", 200000),
                                    provider_id=str(data.get("provider_id", "")), model_id=str(data.get("model_id", "")),
                                    evidence_refs=data.get("evidence_refs"), idempotency_key=str(data.get("idempotency_key", "")))
                                conn.commit(); return 201, {"data": out}
                            if action == "checkpoint":
                                out = hard.authenticated_checkpoint(conn, user["tenant_id"], cid, note=str(data.get("note", "")))
                                conn.commit(); return 201, {"data": out}
                            if action == "recover":
                                out = hard.recover_authenticated(conn, user["tenant_id"], cid); conn.commit(); return 200, {"data": out}
                            if action == "budget-reserve":
                                out = hard.reserve_budget(conn, user["tenant_id"], cid, int(data.get("amount_minor", 0)), self._s(data, "idempotency_key", 300))
                                return 201, {"data": out}
                            if action == "budget-settle":
                                out = hard.settle_budget(conn, user["tenant_id"], self._s(data, "reservation_id", 300), status=str(data.get("status", "settled")), message_id=str(data.get("message_id", "")))
                                return 200, {"data": out}
                            if action == "lease-acquire":
                                out = hard.acquire_lease(conn, user["tenant_id"], cid, self._s(data, "work_item_id", 300), self._s(data, "worker_id", 300), lease_seconds=int(data.get("lease_seconds", 60)))
                                return 201, {"data": out}
                            if action == "lease-release":
                                out = hard.release_lease(conn, user["tenant_id"], self._s(data, "lease_id", 300), self._s(data, "lease_token", 300), status=str(data.get("status", "released")))
                                return 200, {"data": out}
                            if action == "lease-renew":
                                out = hard.renew_lease(conn, user["tenant_id"], self._s(data, "lease_id", 300), self._s(data, "lease_token", 300), int(data.get("fencing_token", 0)), self._s(data, "worker_id", 300), lease_seconds=int(data.get("lease_seconds", 60)))
                                return 200, {"data": out}
                            if action == "lease-complete":
                                out = hard.complete_work(conn, user["tenant_id"], self._s(data, "lease_id", 300), self._s(data, "lease_token", 300), int(data.get("fencing_token", 0)), self._s(data, "worker_id", 300), evidence_digest=str(data.get("evidence_digest", "")))
                                return 200, {"data": out}
                            if action == "leases-expire":
                                out = hard.expire_leases(conn, user["tenant_id"], cid)
                                return 200, {"data": out}
                            if action == "controller-start":
                                out = ctrl.start(conn, user["tenant_id"], cid); return 200, {"data": out}
                            if action == "dispatch":
                                out = ctrl.dispatch_work(conn, user["tenant_id"], cid, self._s(data, "worker_id", 300), lease_seconds=int(data.get("lease_seconds", 60)), budget_amount=int(data.get("budget_amount", 0)))
                                return 200, {"data": out}
                            if action == "complete":
                                out = ctrl.record_worker_completion(conn, user["tenant_id"], self._s(data, "lease_id", 300), self._s(data, "lease_token", 300), int(data.get("fencing_token", 0)), self._s(data, "worker_id", 300), str(data.get("evidence_digest", "")), self._s(data, "evidence_reference", 1000))
                                return 200, {"data": out}
                            if action == "outcome":
                                out = ctrl.record_review_outcome(conn, user["tenant_id"], cid, outcome=self._s(data, "outcome", 80), payload=data.get("payload") or {}, parent_message_id=str(data.get("parent_message_id", "")), provider_id=str(data.get("provider_id", "")), model_id=str(data.get("model_id", "")), reviewer_id=str(data.get("reviewer_id", "")))
                                return 201, {"data": out}
                            if action == "controller-recover":
                                out = ctrl.recover(conn, user["tenant_id"], cid); return 200, {"data": out}
                            if action == "outbox-dispatch":
                                out = ctrl.dispatch_outbox(conn, user["tenant_id"], cid, limit=int(data.get("limit", 10))); return 200, {"data": out}
                            if action == "outbox-ack":
                                out = ctrl.acknowledge_outbox(conn, user["tenant_id"], self._s(data, "outbox_id", 300), status=str(data.get("status", "acknowledged")), retry_seconds=int(data.get("retry_seconds", 0))); return 200, {"data": out}
                            if action in ("request-verification", "accept-attestation"):
                                import os as _os
                                from . import keyless_acceptance as ka
                                if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot accept verification")
                                # Protected policy fields can only come from protected server configuration.
                                protected_overrides = set(ka.POLICY_KEYS) | {"policy", "expected", "subject_digest", "subject_bytes"}
                                if action == "accept-attestation":
                                    protected_overrides |= {"expected_independent_execution_id", "expected_run_invocation_uri"}
                                if isinstance(data, dict) and any(k in data for k in protected_overrides):
                                    return err(422, "validation_error", "protected verification fields cannot be overridden by caller")
                                if action == "request-verification":
                                    try:
                                        out = ka.request_independent_verification(conn, user["tenant_id"], cid,
                                            expected_independent_execution_id=self._s(data, "expected_independent_execution_id", 200),
                                            expected_run_invocation_uri=self._s(data, "expected_run_invocation_uri", 500),
                                            actor=user["user_id"])
                                        conn.commit(); return 201, {"data": out}
                                    except LookupError as exc:
                                        conn.rollback(); return err(404, "not_found", str(exc))
                                    except (va.VerificationError, ValueError, TypeError) as exc:
                                        conn.rollback(); return err(422, "validation_error", str(exc)[:300])
                                root = _os.environ.get("ERGYNTH_EVIDENCE_ROOT", "")
                                if not root: return err(503, "verification_unconfigured", "evidence root not configured")
                                subject_path = self._s(data, "subject_path", 1000)
                                root_abs = _os.path.realpath(root)
                                resolved = _os.path.realpath(_os.path.join(root_abs, subject_path))
                                if not resolved.startswith(root_abs + _os.sep): return err(422, "validation_error", "subject path outside evidence root")
                                if _os.path.islink(resolved) or not _os.path.isfile(resolved): return err(422, "validation_error", "subject path unsafe")
                                if resolved in (_os.path.realpath(_os.path.join(root_abs, "policy.json")),): return err(422, "validation_error", "subject path is a protected policy file")
                                try:
                                    policy = ka.load_protected_policy(_os.environ)
                                    out = ka.accept_with_keyless_attestation(conn, user["tenant_id"], cid, subject_path=resolved, policy=policy, env=_os.environ, actor=user["user_id"])
                                    return 200, {"data": out}
                                except LookupError as exc:
                                    conn.rollback(); return err(404, "not_found", str(exc))
                                except (va.VerificationError, av.AttestationError, ValueError, TypeError) as exc:
                                    conn.rollback(); return err(422, "validation_error", str(exc)[:300])
                            if action == "accept-receipt":
                                import os as _os
                                from . import verification_authority as va
                                if user["role"] not in WRITE_ROLES: return err(403, "forbidden", "Your role cannot accept verification")
                                secret = _os.environ.get("ERGYNTH_VERIFIER_KEY", "")
                                issuers = [x.strip() for x in _os.environ.get("ERGYNTH_TRUSTED_ISSUERS", "").split(",") if x.strip()]
                                verifiers = [x.strip() for x in _os.environ.get("ERGYNTH_TRUSTED_VERIFIERS", "").split(",") if x.strip()]
                                if not secret or not issuers or not verifiers:
                                    return err(503, "verification_unconfigured", "trusted verification configuration unavailable")
                                receipt = data.get("receipt")
                                if not isinstance(receipt, dict): return err(422, "validation_error", "receipt object required")
                                out = va.accept_cycle_with_receipt(conn, user["tenant_id"], cid, receipt, secret.encode(), expected=None, trusted_issuers=issuers, trusted_verifiers=verifiers, actor=user["user_id"])
                                return 200, {"data": out}
                            if action == "pause":
                                out = collab.pause_cycle(conn, user["tenant_id"], cid, actor=user["user_id"]); conn.commit(); return 200, {"data": out}
                            if action == "resume":
                                out = collab.resume_cycle(conn, user["tenant_id"], cid, actor=user["user_id"]); conn.commit(); return 200, {"data": out}
                            if action == "emergency-stop":
                                out = hard.effective_emergency_stop(conn, user["tenant_id"], cid, actor=user["user_id"], reason=str(data.get("reason", "")))
                                conn.commit(); return 200, {"data": out}
                            return err(404, "not_found", "Unknown collaboration action")
                        except LookupError as exc:
                            conn.rollback(); return err(404, "not_found", str(exc))
                        except (collab.CollaborationError, hard.HardeningError, ctrl.ControllerError) as exc:
                            conn.rollback(); return err(422, "validation_error", str(exc))
                        except (ValueError, TypeError) as exc:
                            conn.rollback(); return err(422, "validation_error", str(exc))
                if route == "/ai-collaboration/inbox" and method == "GET":
                    rid = query.get("recipient_id", [""])[0]
                    if not rid: return err(422, "validation_error", "recipient_id required")
                    return 200, {"data": collab.get_inbox(conn, user["tenant_id"], rid, status=query.get("status", [None])[0])}
                return err(404, "not_found", "Unknown collaboration route")

            if route == "/equipment" or route.startswith("/equipment/"):
                from . import equipment_location as eq_mod
                from urllib.parse import parse_qs, unquote
                query = parse_qs(qs)
                if route == "/equipment" and method == "GET":
                    return 200, {"data": eq_mod.list_equipment(conn, user["tenant_id"], query.get("location", [None])[0])}
                if route == "/equipment" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot register equipment")
                    lat, lon = data.get("latitude"), data.get("longitude")
                    if lat is not None and (isinstance(lat, bool) or not isinstance(lat, (int, float))):
                        return err(422, "invalid_coordinates", "latitude must be numeric")
                    if lon is not None and (isinstance(lon, bool) or not isinstance(lon, (int, float))):
                        return err(422, "invalid_coordinates", "longitude must be numeric")
                    try:
                        out = eq_mod.register_equipment(conn, user["tenant_id"], self._s(data, "equipment_id", 120),
                                                        self._s(data, "name", 160), self._s(data, "location", 240),
                                                        lat, lon, actor=user["user_id"])
                        conn.commit(); return 201, {"data": out}
                    except LookupError as exc:
                        conn.rollback(); return err(409, "conflict", str(exc))
                    except ValueError as exc:
                        conn.rollback(); return err(422, "validation_error", str(exc))
                parts = [unquote(p) for p in route[len("/equipment/"):].split("/") if p]
                if len(parts) == 1:
                    eid = parts[0]
                    if method == "GET":
                        try: return 200, {"data": eq_mod.get_equipment(conn, user["tenant_id"], eid)}
                        except LookupError as exc: return err(404, "not_found", str(exc))
                    if method == "PATCH":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot update equipment location")
                        lat, lon = data.get("latitude"), data.get("longitude")
                        if lat is not None and (isinstance(lat, bool) or not isinstance(lat, (int, float))):
                            return err(422, "invalid_coordinates", "latitude must be numeric")
                        if lon is not None and (isinstance(lon, bool) or not isinstance(lon, (int, float))):
                            return err(422, "invalid_coordinates", "longitude must be numeric")
                        try:
                            conn.execute("BEGIN IMMEDIATE")
                            out = eq_mod.update_location(conn, user["tenant_id"], eid, self._s(data, "location", 240), lat, lon, actor=user["user_id"])
                            conn.commit(); return 200, {"data": out}
                        except LookupError as exc: conn.rollback(); return err(404, "not_found", str(exc))
                        except ValueError as exc: conn.rollback(); return err(422, "validation_error", str(exc))
                    if method == "DELETE":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot delete equipment")
                        try:
                            eq_mod.delete_equipment(conn, user["tenant_id"], eid, actor=user["user_id"]); conn.commit()
                            return 200, {"data": {"deleted": True, "equipment_id": eid}}
                        except LookupError as exc: conn.rollback(); return err(404, "not_found", str(exc))
                if len(parts) == 2 and parts[1] == "history" and method == "GET":
                    return 200, {"data": eq_mod.get_history(conn, user["tenant_id"], parts[0])}
                return err(404, "not_found", "Unknown equipment route")

            if route == "/dependencies" or route.startswith("/dependencies/"):
                from . import project_dependencies as dep_mod
                if route == "/dependencies/projects" and method == "GET":
                    rows = conn.execute(
                        "SELECT p.id, p.customer_name, substr(p.brief,1,50) AS brief, b.name AS business "
                        "FROM business_projects p JOIN businesses b ON b.id=p.business_id AND b.tenant_id=p.tenant_id "
                        "WHERE p.tenant_id=? ORDER BY b.name,p.customer_name,p.id", (user["tenant_id"],))
                    return 200, {"data": [dict(row) for row in rows]}
                if route == "/dependencies" and method == "GET":
                    pid = query.get("project_id", [None])[0]
                    if not pid: return err(422, "project_id", "project_id query parameter is required")
                    return 200, {"data": dep_mod.list_dependencies(conn, user["tenant_id"], pid)}
                if route == "/dependencies" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot modify project dependencies")
                    try:
                        out = dep_mod.add_dependency(conn, user["tenant_id"], self._s(data, "project_id", 120),
                                                     self._s(data, "depends_on_project_id", 120),
                                                     relation_type=self._s(data, "relation_type", 40) or "requires",
                                                     actor=user["user_id"])
                        conn.commit(); return 201, {"data": out}
                    except LookupError as exc: conn.rollback(); return err(404, "not_found", str(exc))
                    except ValueError as exc: conn.rollback(); return err(422, "validation_error", str(exc))
                if route == "/dependencies/remove" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot remove project dependencies")
                    try:
                        dep_mod.remove_dependency(conn, user["tenant_id"], self._s(data, "project_id", 120),
                                                  self._s(data, "depends_on_project_id", 120)); conn.commit()
                        return 200, {"data": {"removed": True}}
                    except LookupError as exc: conn.rollback(); return err(404, "not_found", str(exc))
                if route in ("/dependencies/prerequisites", "/dependencies/dependents", "/dependencies/impact") and method == "GET":
                    pid = query.get("project_id", [None])[0]
                    if not pid: return err(422, "project_id", "project_id query parameter is required")
                    if route.endswith("prerequisites"): out = dep_mod.prerequisites(conn, user["tenant_id"], pid)
                    else: out = dep_mod.dependents(conn, user["tenant_id"], pid)
                    return 200, {"data": out}
                if route == "/dependencies/blocked" and method == "GET":
                    return 200, {"data": dep_mod.blocked_status(conn, user["tenant_id"])}
                if route == "/dependencies/order" and method == "GET":
                    raw = query.get("project_ids", [None])[0]
                    subset = [x for x in raw.split(",") if x] if raw else None
                    try: return 200, {"data": dep_mod.topo_order(conn, user["tenant_id"], subset)}
                    except ValueError as exc: return err(422, "cycle", str(exc))
                return err(404, "not_found", "Unknown dependency route")

            if route == "/approvals":
                if method == "GET":
                    status_filter = (query.get("status", [None])[0] or None)
                    if status_filter not in (None, "pending", "approved", "rejected", "revoked", "expired", "consumed"):
                        return err(422, "invalid_status", "Unknown approval status filter")
                    try:
                        page = self._page(query)
                        limit = page[1] if page else DEFAULT_LIMIT
                    except Exception:
                        limit = DEFAULT_LIMIT
                    return 200, {"data": approvals_mod.list_approvals(conn, user["tenant_id"], status_filter, limit or DEFAULT_LIMIT)}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot request approvals")
                    action = self._s(data, "action", 120)
                    if action is False or not action:
                        return err(422, "invalid_action", "action must be a string of 1-120 characters")
                    payload = data.get("payload")
                    if not isinstance(payload, dict):
                        return err(422, "invalid_payload", "payload must be an object")
                    requester = user["user_id"]
                    if data.get("requester") not in (None, requester):
                        return err(403, "identity_mismatch", "requester must be the authenticated principal")
                    ttl = data.get("ttl_seconds", approvals_mod.DEFAULT_TTL_SECONDS)
                    if isinstance(ttl, bool) or not isinstance(ttl, int):
                        return err(422, "invalid_ttl", "ttl_seconds must be an integer")
                    reason = self._s(data, "reason", 500) or ""
                    try:
                        out = approvals_mod.request(conn, user["tenant_id"], action, payload, requester, ttl, reason)
                    except approvals_mod.ApprovalError as exc:
                        return err(422, "invalid_approval", str(exc))
                    return 201, {"data": out}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route == "/approvals/dashboard" and method == "GET":
                conn.close()
                conn = self.db.connect()
                try:
                    html_doc = dashboard_mod.render_approvals_dashboard(conn, user["tenant_id"])
                    data_summary = dashboard_mod.summary(conn, user["tenant_id"])
                finally:
                    conn.close()
                return 200, {"data": data_summary, "html": html_doc}

            if route == "/approvals/escalate" and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Your role cannot escalate approvals")
                older = data.get("older_than_seconds", approvals_mod.DEFAULT_ESCALATION_SECONDS)
                if isinstance(older, bool) or not isinstance(older, (int, float)) or older < 0:
                    return err(422, "invalid_threshold", "older_than_seconds must be non-negative")
                count = approvals_mod.escalate_pending(conn, user["tenant_id"], float(older))
                return 200, {"data": {"escalated": count}}

            if route == "/approvals/delegations" and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Your role cannot create delegations")
                delegator = user["user_id"]
                if data.get("delegator") not in (None, delegator):
                    return err(403, "identity_mismatch", "delegator must be the authenticated principal")
                delegate = self._s(data, "delegate", 200)
                if not delegate:
                    return err(422, "invalid_delegate", "delegate is required")
                ttl = data.get("ttl_seconds", approvals_mod.DEFAULT_TTL_SECONDS)
                try:
                    out = approvals_mod.delegate_authority(
                        conn, user["tenant_id"], delegator, delegate,
                        action_prefix=self._s(data, "action_prefix", 120) or "",
                        max_risk=data.get("max_risk", "low"), ttl_seconds=ttl)
                except approvals_mod.ApprovalError as exc:
                    return err(422, "invalid_delegation", str(exc))
                return 201, {"data": out}

            if route.startswith("/approvals/"):
                parts = [p for p in route[len("/approvals/"):].split("/") if p]
                if not parts or not parts[0].startswith("ap_") or len(parts[0]) > 40:
                    return err(404, "not_found", "Unknown approval")
                aid = parts[0]
                if len(parts) == 1 and method == "GET":
                    try:
                        return 200, {"data": approvals_mod.get(conn, user["tenant_id"], aid)}
                    except approvals_mod.ApprovalError as exc:
                        return err(404, "not_found", str(exc))
                if len(parts) == 2 and parts[1] == "events" and method == "GET":
                    try:
                        approvals_mod.get(conn, user["tenant_id"], aid)
                    except approvals_mod.ApprovalError:
                        return err(404, "not_found", "Unknown approval")
                    return 200, {"data": approvals_mod.events(conn, user["tenant_id"], aid)}
                if len(parts) == 2 and parts[1] == "decide" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot decide approvals")
                    approve = data.get("approve")
                    if type(approve) is not bool:
                        return err(422, "invalid_decision", "approve must be true or false")
                    approver = user["user_id"]
                    if data.get("approver") not in (None, approver):
                        return err(403, "identity_mismatch", "approver must be the authenticated principal")
                    try:
                        out = approvals_mod.decide(conn, user["tenant_id"], aid, approver, approve,
                                                   self._s(data, "reason", 500) or "",
                                                   self._s(data, "delegation", 120) or "")
                    except approvals_mod.ApprovalError as exc:
                        return err(409, "approval_conflict", str(exc))
                    return 200, {"data": out}
                if len(parts) == 2 and parts[1] == "revoke" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot revoke approvals")
                    try:
                        out = approvals_mod.revoke(conn, user["tenant_id"], aid, user["user_id"],
                                                   self._s(data, "reason", 500) or "")
                    except approvals_mod.ApprovalError as exc:
                        return err(409, "approval_conflict", str(exc))
                    return 200, {"data": out}
                if len(parts) == 2 and parts[1] == "execute" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot execute approvals")
                    payload = data.get("payload")
                    if not isinstance(payload, dict):
                        return err(422, "invalid_payload", "payload must be an object")
                    idem = self._s(data, "idempotency_key", 200)
                    if not idem:
                        return err(422, "idempotency_key", "idempotency_key is required")
                    requester = user["user_id"]
                    if data.get("requester") not in (None, requester):
                        return err(403, "identity_mismatch", "requester must be the authenticated principal")
                    try:
                        out = fin_mod.post_approved_entry(conn, user["tenant_id"], aid, requester,
                                                          user["user_id"], payload, idem)
                    except approvals_mod.ApprovalError as exc:
                        return err(409, "approval_conflict", str(exc))
                    except fin_mod.LedgerError as exc:
                        return err(422, "invalid_entry", str(exc))
                    return 201, {"data": out}
                return err(405, "method_not_allowed", "Unsupported approval route")

            if route == "/notifications" and method == "GET":
                recipient = self._s(data, "recipient", 200)
                unread = query.get("unread", [""])[0] in ("1", "true")
                if not recipient and user["role"] not in WRITE_ROLES:
                    recipient = user["user_id"]
                return 200, {"data": approvals_mod.notifications(conn, user["tenant_id"], recipient, unread)}

            if route.startswith("/notifications/") and method == "POST":
                parts = [p for p in route[len("/notifications/"):].split("/") if p]
                if len(parts) == 2 and parts[1] == "read" and parts[0].startswith("nt_"):
                    ok = approvals_mod.mark_notification_read(conn, user["tenant_id"], parts[0])
                    if not ok:
                        return err(404, "not_found", "Unknown notification")
                    return 200, {"data": {"id": parts[0], "read": True}}
                return err(404, "not_found", "Unknown notification route")

            if route == "/creation/projects" or route.startswith("/creation/projects/"):
                from . import creation as creation_mod
                if route == "/creation/projects":
                    if method == "GET":
                        return 200, {"data": creation_mod.list_projects(conn, user["tenant_id"])}
                    if method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot create projects")
                        key = self._s(data, "idempotency_key", 200) or ("creation:" + user["user_id"])
                        try:
                            out = creation_mod.create_project(
                                conn, user["tenant_id"], data.get("name"), data.get("idea"),
                                kind=data.get("kind", "website"), autonomy=data.get("autonomy", 3),
                                idempotency_key=key, use_ai=bool(data.get("use_ai", False)),
                                allow_fallback=bool(data.get("allow_fallback", True)),
                                model=data.get("model"))
                        except creation_mod.CreationError as exc:
                            return err(422, "invalid_creation", str(exc))
                        return 201, {"data": out}
                    return err(405, "method_not_allowed", "Use GET or POST")
                parts = [p for p in route[len("/creation/projects/"):].split("/") if p]
                if not parts or not parts[0].startswith("cp_"):
                    return err(404, "not_found", "Unknown creation project")
                pid = parts[0]
                try:
                    if len(parts) == 1 and method == "GET":
                        return 200, {"data": creation_mod.get_project(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "files" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot edit project files")
                        out = creation_mod.update_file(conn, user["tenant_id"], pid,
                                                       data.get("path"), data.get("content"))
                        return 200, {"data": out}
                    if len(parts) == 2 and parts[1] == "test" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot run project tests")
                        return 200, {"data": creation_mod.test_project(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "export" and method == "GET":
                        return 200, {"data": creation_mod.export_archive(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "conversation":
                        if method == "GET":
                            return 200, {"data": creation_mod.messages(conn, user["tenant_id"], pid)}
                        if method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot modify projects")
                            return 200, {"data": creation_mod.converse(conn, user["tenant_id"], pid, data.get("message"),
                                                                         use_ai=bool(data.get("use_ai", False)),
                                                                         model=data.get("model"))}
                        return err(405, "method_not_allowed", "Use GET or POST")
                    if len(parts) == 2 and parts[1] == "versions" and method == "GET":
                        return 200, {"data": creation_mod.list_versions(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "restore" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot restore checkpoints")
                        version = data.get("version")
                        if isinstance(version, bool) or not isinstance(version, int):
                            return err(422, "invalid_version", "version integer required")
                        return 200, {"data": creation_mod.restore_version(conn, user["tenant_id"], pid, version)}
                    if len(parts) == 2 and parts[1] == "progress" and method == "GET":
                        return 200, {"data": creation_mod.progress(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "graph" and method == "GET":
                        from . import dev_graph
                        return 200, {"data": dev_graph.get_graph(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "impact" and method == "POST":
                        from . import dev_graph
                        paths = data.get("changed_paths")
                        if not isinstance(paths, list) or not paths:
                            return err(422, "invalid_paths", "changed_paths list required")
                        return 200, {"data": dev_graph.impact(conn, user["tenant_id"], pid,
                                                               [str(x) for x in paths][:50])}
                    if len(parts) == 2 and parts[1] == "contained-tests" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot execute project tests")
                        from . import containment as c_mod
                        return 200, {"data": c_mod.run_project_tests(conn, user["tenant_id"], pid)}
                    if len(parts) == 2 and parts[1] == "predict" and method == "POST":
                        from . import predictive as pred_mod
                        try:
                            out = pred_mod.predict_change(conn, user["tenant_id"], pid, data.get("action_type"),
                                                          data.get("changed_paths"), params=data.get("params") if isinstance(data.get("params"), dict) else {})
                        except pred_mod.PredictionError as exc:
                            return err(422, "prediction_error", str(exc))
                        return 201, {"data": out}
                    if len(parts) == 2 and parts[1] == "predictions" and method == "GET":
                        from . import predictive as pred_mod
                        return 200, {"data": {"predictions": pred_mod.list_predictions(conn, user["tenant_id"], pid),
                                              "calibration": pred_mod.calibration(conn, user["tenant_id"], pid)}}
                    if len(parts) == 4 and parts[1] == "predictions" and parts[3] == "actual" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot record actual outcomes")
                        from . import predictive as pred_mod
                        try:
                            out = pred_mod.record_actual(conn, user["tenant_id"], parts[2], data.get("actual"))
                        except pred_mod.PredictionError as exc:
                            return err(422, "prediction_error", str(exc))
                        return 200, {"data": out}
                    if len(parts) == 3 and parts[1] == "knowledge" and parts[2] == "sync" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot sync knowledge")
                        from . import knowledge as kn_mod
                        try:
                            out = kn_mod.sync_to_graph(conn, user["tenant_id"], pid, document_id=data.get("document_id"),
                                                       create_tasks=bool(data.get("create_tasks", False)))
                        except kn_mod.KnowledgeError as exc:
                            return err(422, "knowledge_error", str(exc))
                        return 200, {"data": out}
                    if len(parts) == 2 and parts[1] == "native-tools" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot run native AI tools")
                        from . import ai_tools, native_tools as nt_mod
                        allowed = {"creation.read", "creation.test", "creation.write"}
                        req_grant = data.get("granted")
                        if req_grant is None:
                            grant = ["creation.read", "creation.test"]
                        elif isinstance(req_grant, list) and all(isinstance(x, str) and x in allowed for x in req_grant):
                            grant = req_grant
                        else:
                            return err(422, "invalid_grant", "granted must be subset of creation.read/test/write")
                        reg = ai_tools.build_project_registry(conn, user["tenant_id"], pid)
                        reg.parallel_safe = False
                        try:
                            out = nt_mod.run_native_tool_loop(
                                conn, user["tenant_id"], pid, data.get("prompt") or data.get("messages"),
                                registry=reg, granted=grant, model=data.get("model"),
                                tool_choice=data.get("tool_choice", "auto"),
                                parallel=bool(data.get("parallel", True)),
                                max_steps=data.get("max_steps", 6), max_tokens=data.get("max_tokens", 1200),
                                timeout=min(float(data.get("timeout", 90.0)), 300.0), persist=True)
                        except (nt_mod.NativeToolError, ValueError) as exc:
                            return err(422, "native_tool_error", str(exc)[:300])
                        return 200, {"data": out}
                    if len(parts) == 2 and parts[1] == "ai-tools" and method == "POST":
                        if user["role"] not in WRITE_ROLES:
                            return err(403, "forbidden", "Your role cannot run AI tools")
                        from . import ai_tools
                        allowed = {"creation.read", "creation.test", "creation.write"}
                        req_grant = data.get("granted")
                        if req_grant is None:
                            grant = ["creation.read", "creation.test"]
                        elif isinstance(req_grant, list) and all(isinstance(x, str) and x in allowed for x in req_grant):
                            grant = req_grant
                        else:
                            return err(422, "invalid_grant", "granted must be subset of creation.read/test/write")
                        try:
                            out = ai_tools.run_tool_loop(conn, user["tenant_id"], pid, data.get("prompt"),
                                                         model=data.get("model"), granted=grant,
                                                         max_steps=data.get("max_steps", 4))
                        except ValueError as exc:
                            return err(422, "ai_tool_error", str(exc))
                        return 200, {"data": out}
                    if len(parts) >= 2 and parts[1] == "tasks":
                        from . import graph_executor as gx_mod
                        if len(parts) == 2 and method == "GET":
                            return 200, {"data": gx_mod.list_tasks(conn, user["tenant_id"], pid)}
                        if len(parts) == 2 and method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot enqueue graph tasks")
                            return 200, {"data": gx_mod.enqueue_tasks(conn, user["tenant_id"], pid, data.get("tasks"))}
                        if len(parts) == 3 and parts[2] == "lease" and method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot lease graph tasks")
                            try:
                                task = gx_mod.lease_task(conn, user["tenant_id"], pid, data.get("worker_id"),
                                                         kinds=data.get("kinds"), ttl_seconds=data.get("ttl_seconds", 300))
                            except gx_mod.GraphTaskError as exc:
                                return err(422, "graph_task_error", str(exc))
                            return 200, {"data": task}
                        if len(parts) == 3 and parts[2] == "run-next" and method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot execute graph tasks")
                            try:
                                out = gx_mod.run_next(conn, user["tenant_id"], pid, data.get("worker_id"),
                                                      ttl_seconds=data.get("ttl_seconds", 300))
                            except gx_mod.GraphTaskError as exc:
                                return err(422, "graph_task_error", str(exc))
                            return 200, {"data": out}
                        if len(parts) == 4 and parts[3] == "complete" and method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot complete graph tasks")
                            try:
                                out = gx_mod.complete_task(conn, user["tenant_id"], pid, parts[2], data.get("worker_id"),
                                                           data.get("result") or {}, passed=bool(data.get("passed")),
                                                           error=str(data.get("error") or ""))
                            except gx_mod.GraphTaskError as exc:
                                return err(422, "graph_task_error", str(exc))
                            return 200, {"data": out}
                        if len(parts) == 4 and parts[3] == "cancel" and method == "POST":
                            if user["role"] not in WRITE_ROLES:
                                return err(403, "forbidden", "Your role cannot cancel graph tasks")
                            try:
                                return 200, {"data": gx_mod.cancel_task(conn, user["tenant_id"], pid, parts[2])}
                            except gx_mod.GraphTaskError as exc:
                                return err(422, "graph_task_error", str(exc))
                        return err(404, "not_found", "Unknown graph task route")
                except creation_mod.CreationError as exc:
                    return err(422, "creation_error", str(exc))
                return err(405, "method_not_allowed", "Unsupported creation route")
            if route == "/hive/teams" or route.startswith("/hive/teams/"):
                from . import ai_teams as team_mod
                if route == "/hive/teams" and method == "GET":
                    return 200, {"data": {"runs": team_mod.list_runs(conn, user["tenant_id"]),
                                          "capabilities": team_mod.model_capabilities(conn, user["tenant_id"]),
                                          "roles": sorted(team_mod.ROLES)}}
                if route == "/hive/teams/native" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot run native engineering teams")
                    from . import engineering_teams as eng_mod, ai_tools as a_tools
                    pid = str(data.get("project_id") or "")
                    if not pid:
                        return err(422, "invalid_project", "project_id is required for native engineering teams")
                    conn_factory = None
                    if self.db is not None and getattr(self.db, "path", ":memory:") != ":memory:":
                        conn_factory = self.db.connect
                    try:
                        out = eng_mod.run_native_engineering_team(
                            conn, user["tenant_id"], data.get("goal"), project_id=pid,
                            registry_factory=lambda c: a_tools.build_project_registry(c, user["tenant_id"], pid, slim=False),
                            connection_factory=conn_factory,
                            orchestrator_model=data.get("orchestrator_model"),
                            specialist_models=data.get("specialist_models") or {},
                            verifier_model=data.get("verifier_model"),
                            parallel=bool(data.get("parallel", True)),
                            max_tasks=data.get("max_tasks", 6),
                            max_concurrency=data.get("max_concurrency", 3),
                            max_steps=data.get("max_steps", 5),
                            max_tokens=data.get("max_tokens", 800),
                            timeout=min(float(data.get("timeout", 90.0)), 300.0))
                    except (eng_mod.EngineeringTeamError, ValueError) as exc:
                        return err(422, "team_error", str(exc)[:300])
                    return 201, {"data": out}
                if route == "/hive/teams/run" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot run AI teams")
                    try:
                        out = team_mod.run_team(conn, user["tenant_id"], data.get("goal"),
                                                project_id=data.get("project_id") or "",
                                                orchestrator_model=data.get("orchestrator_model"),
                                                specialist_models=data.get("specialist_models") or {},
                                                parallel=bool(data.get("parallel", False)),
                                                max_tasks=data.get("max_tasks", 5),
                                                independent_verification=bool(data.get("independent_verification", True)))
                    except team_mod.TeamError as exc:
                        return err(422, "team_error", str(exc))
                    return 201, {"data": out}
                if route.startswith("/hive/teams/") and method == "GET":
                    rid = route[len("/hive/teams/"):]
                    try:
                        return 200, {"data": team_mod.get_run(conn, user["tenant_id"], rid)}
                    except team_mod.TeamError as exc:
                        return err(404, "not_found", str(exc))
                return err(405, "method_not_allowed", "Use GET /hive/teams, POST /hive/teams/run or GET /hive/teams/{id}")
            if route == "/hive" and method == "GET":
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return 200, {"data": {"exists": False, "tenant_id": user["tenant_id"]}}
                hid = row["hive_id"]
                st = hive_mod.status(conn, hid)
                return 200, {"data": {"exists": True, **st, "tasks": hive_mod.list_tasks(conn, hid, 100),
                                      "decisions": hive_mod.list_decisions(conn, hid, 50),
                                      "memory": hive_mod.recall(conn, hid, limit=30)}}
            if route == "/hive/init" and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Your role cannot initialise the hive")
                from . import hive as hive_mod
                try:
                    out = hive_mod.identity(conn, user["tenant_id"], data.get("name") or "Ergynth Hive Mind")
                except hive_mod.HiveError as exc:
                    return err(422, "invalid_hive", str(exc))
                return 201, {"data": out}
            if route == "/hive/agents":
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return err(409, "hive_not_initialised", "Initialise the Hive Mind first")
                hid = row["hive_id"]
                if method == "GET":
                    return 200, {"data": hive_mod.discover_agents(conn, hid, include_inactive=True)}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot register agents")
                    caps = data.get("capabilities")
                    if not isinstance(caps, list) or not all(isinstance(c, str) for c in caps):
                        return err(422, "invalid_capabilities", "capabilities must be a list of strings")
                    try:
                        out = hive_mod.register_agent(conn, hid, data.get("name"), data.get("specialist") or "specialist",
                                                      caps, model=self._s(data, "model", 100) or "")
                    except Exception as exc:
                        return err(422, "invalid_agent", str(exc))
                    return 201, {"data": out}
                return err(405, "method_not_allowed", "Use GET or POST")
            if route.startswith("/hive/agents/") and route.endswith("/lifecycle") and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Your role cannot change agent lifecycle")
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return err(409, "hive_not_initialised", "Initialise the Hive Mind first")
                aid = route[len("/hive/agents/"):-len("/lifecycle")].strip("/")
                try:
                    out = hive_mod.lifecycle(conn, row["hive_id"], aid, self._s(data, "status", 20) or "")
                except hive_mod.HiveError as exc:
                    return err(422, "invalid_lifecycle", str(exc))
                return 200, {"data": out}
            if route == "/hive/memory" and method == "GET":
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return 200, {"data": []}
                q = query.get("q", [""])[0]
                kind = query.get("kind", [None])[0]
                try:
                    limit = int(query.get("limit", ["50"])[0])
                except ValueError:
                    limit = 50
                return 200, {"data": hive_mod.recall(conn, row["hive_id"], q, kind=kind, limit=limit)}
            if route == "/hive/tasks":
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return 200, {"data": []}
                hid = row["hive_id"]
                if method == "GET":
                    return 200, {"data": hive_mod.list_tasks(conn, hid, 100)}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot dispatch Hive tasks")
                    capability = self._s(data, "capability", 128)
                    payload = data.get("payload", {})
                    if not capability or not isinstance(payload, dict):
                        return err(422, "invalid_task", "capability and object payload are required")
                    aid = self._s(data, "approval_id", 40) or None
                    est = data.get("estimated_tokens", 0)
                    if isinstance(est, bool) or not isinstance(est, int) or est < 0:
                        return err(422, "invalid_tokens", "estimated_tokens must be a non-negative integer")
                    requester = user["user_id"]
                    if data.get("requester") not in (None, requester):
                        return err(403, "identity_mismatch", "requester must be the authenticated principal")
                    try:
                        out = hive_mod.dispatch_task(conn, hid, capability, payload, requester=requester,
                                                     approval_id=aid, estimated_tokens=est)
                    except hive_mod.HiveError as exc:
                        return err(422, "hive_task_refused", str(exc))
                    return 201, {"data": out}
                return err(405, "method_not_allowed", "Use GET or POST")
            if route == "/hive/decisions" and method == "GET":
                from . import hive as hive_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                if row is None:
                    return 200, {"data": []}
                return 200, {"data": hive_mod.list_decisions(conn, row["hive_id"], 50)}
            if route == "/ecosystem/capabilities" and method == "GET":
                from . import integration as int_mod, mat as mat_mod
                row = conn.execute("SELECT hive_id FROM hive_identities WHERE tenant_id = ?", (user["tenant_id"],)).fetchone()
                fed = None
                if row is not None:
                    from . import federation as fed_mod
                    try:
                        st = fed_mod.status(conn, row["hive_id"])
                        fed = {"peers": len(st["peers"]), "grants": len(st["grants"]),
                               "delegation_counts": st["delegation_counts"]}
                    except Exception:  # noqa: BLE001
                        fed = None
                adapter = mat_mod.default_adapter()
                from . import project_profiles as pp_mod
                pv = pp_mod.validate_manifest()
                return 200, {"data": {"manifests": int_mod.capability_manifests(),
                                      "mat": {"repository": mat_mod.MAT_REPO, "revision": adapter.revision,
                                              "records": len(adapter.records()), "read_only": True},
                                      "project_profiles": {"schema": pp_mod.PROFILE_SCHEMA, "count": pv["profile_count"],
                                                           "valid": pv["ok"]},
                                      "federation": fed, "profiles": ["standalone", "ecosystem", "hybrid", "offline"]}}
            if route == "/native-tools/capabilities" and method == "GET":
                from . import native_tools as nt_mod
                return 200, {"data": {"states": list(nt_mod.CAPABILITY_STATES),
                                       "connections": nt_mod.capability_status(conn, user["tenant_id"])}}
            if route == "/native-tools/runs" and method == "GET":
                from . import native_tools as nt_mod
                limit = min(int(query.get("limit", ["50"])[0] or 50), 200)
                rows = conn.execute("SELECT id,project_id,provider_kind,model,connection_id,native_protocol,tool_choice,status,completed,simulated,steps,tool_calls,usage_json,evidence_digest,error,started_at,finished_at FROM native_tool_runs WHERE tenant_id=? ORDER BY started_at DESC LIMIT ?", (user["tenant_id"], limit)).fetchall()
                return 200, {"data": [dict(r) for r in rows]}
            if route == "/capital" or route.startswith("/capital/"):
                from . import capital as cap_mod
                if route == "/capital/summary" and method == "GET":
                    scope = query.get("scope", ["business"])[0]
                    try:
                        return 200, {"data": cap_mod.summary(conn, user["tenant_id"], scope)}
                    except cap_mod.CapitalError as exc:
                        return err(422, "capital_error", str(exc)[:300])
                if route == "/capital/trades" and method == "GET":
                    scope = query.get("scope", ["business"])[0]
                    try:
                        return 200, {"data": {"trades": cap_mod.list_trades(conn, user["tenant_id"], scope)}}
                    except cap_mod.CapitalError as exc:
                        return err(422, "capital_error", str(exc)[:300])
                if route == "/capital/policy" and method == "GET":
                    scope = query.get("scope", ["business"])[0]
                    try:
                        return 200, {"data": cap_mod.get_policy(conn, user["tenant_id"], scope)}
                    except cap_mod.CapitalError as exc:
                        return err(404 if "no capital policy" in str(exc) else 422, "capital_error", str(exc)[:300])
                if route == "/capital/policy" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot configure capital policy")
                    try:
                        out = cap_mod.set_policy(conn, user["tenant_id"], data.get("scope", "business"),
                                                 allocation=data.get("allocation"), reinvestment=data.get("reinvestment"),
                                                 currency=data.get("currency", "GBP"), enabled=data.get("enabled", True))
                    except cap_mod.CapitalError as exc:
                        return err(422, "capital_error", str(exc)[:300])
                    return 200, {"data": out}
                if route == "/capital/earnings" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot record simulated capital earnings")
                    try:
                        out = cap_mod.record_earnings(conn, user["tenant_id"], data.get("scope", "business"),
                                                      revenue_minor=data.get("revenue_minor"),
                                                      expenses_minor=data.get("expenses_minor", 0),
                                                      tax_minor=data.get("tax_minor", 0),
                                                      protected_reserves_minor=data.get("protected_reserves_minor", 0),
                                                      protected_operating_minor=data.get("protected_operating_minor", 0),
                                                      idempotency_key=data.get("idempotency_key"), memo=str(data.get("memo", "")))
                    except cap_mod.CapitalError as exc:
                        return err(422, "capital_error", str(exc)[:300])
                    return 201, {"data": out}
                if route == "/capital/trade" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot simulate capital trades")
                    try:
                        out = cap_mod.simulate_trade(conn, user["tenant_id"], data.get("scope", "business"),
                                                     asset=data.get("asset"), principal_minor=data.get("principal_minor"),
                                                     gross_gain_minor=data.get("gross_gain_minor"),
                                                     fees_minor=data.get("fees_minor", 0),
                                                     idempotency_key=data.get("idempotency_key"), memo=str(data.get("memo", "")))
                    except cap_mod.CapitalError as exc:
                        return err(422, "capital_error", str(exc)[:300])
                    return 201, {"data": out}
                if route == "/capital/trading/strategies" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot register trading strategies")
                    from . import trading_sim as trade_mod
                    try:
                        out = trade_mod.register_strategy(conn, user["tenant_id"], data.get("scope", "business"),
                                                          data.get("strategy_id"), name=data.get("name"),
                                                          family=data.get("family"), spec=data.get("spec"), version=data.get("version", "1"))
                    except trade_mod.TradingError as exc:
                        return err(422, "trading_error", str(exc)[:300])
                    return 201, {"data": out}
                if route == "/capital/trading/evaluate" and method == "POST":
                    from . import trading_sim as trade_mod
                    try:
                        out = trade_mod.evaluate_opportunity(data.get("quotes") or [], data.get("asset"),
                                                             data.get("capital_minor"), now_ms=data.get("now_ms", 0),
                                                             max_data_age_ms=data.get("max_data_age_ms", 5000),
                                                             risk_limits=data.get("risk_limits"),
                                                             requested_qty=data.get("requested_qty"))
                    except trade_mod.TradingError as exc:
                        return err(422, "trading_error", str(exc)[:300])
                    return 200, {"data": out}
                if route == "/capital/trading/execute" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot execute simulated trading")
                    from . import trading_sim as trade_mod
                    try:
                        out = trade_mod.execute_simulated(conn, user["tenant_id"], data.get("scope", "business"),
                                                          data.get("strategy_id"), data.get("asset"), data.get("quotes") or [],
                                                          data.get("capital_minor"), data.get("idempotency_key"),
                                                          now_ms=data.get("now_ms", 0), max_data_age_ms=data.get("max_data_age_ms", 5000),
                                                          risk_limits=data.get("risk_limits"), requested_qty=data.get("requested_qty"),
                                                          use_capital_accounting=bool(data.get("use_capital_accounting", False)))
                    except trade_mod.TradingError as exc:
                        return err(422, "trading_error", str(exc)[:300])
                    return 201, {"data": out}
                if route == "/capital/trading/report" and method == "GET":
                    from . import trading_sim as trade_mod
                    try:
                        return 200, {"data": trade_mod.report(conn, user["tenant_id"], query.get("scope", ["business"])[0])}
                    except trade_mod.TradingError as exc:
                        return err(422, "trading_error", str(exc)[:300])
                return err(404, "not_found", "Unknown capital route")
            if route == "/requirements/next" and method == "GET":
                from . import requirements_scheduler as sched
                try:
                    limit = min(int(query.get("limit", ["10"])[0] or 10), 50)
                    return 200, {"data": sched.select_candidates(conn, user["tenant_id"], limit=limit, persist=False)}
                except (ValueError, sched.SchedulerError) as exc:
                    return err(422, "scheduler_error", str(exc)[:300])
            if route == "/ecosystem/project-profiles" and method == "GET":
                from . import project_profiles as pp_mod
                return 200, {"data": pp_mod.manifest(), "validation": pp_mod.validate_manifest()}
            if route.startswith("/ecosystem/project-profiles/") and route.endswith("/plan") and method == "GET":
                from . import project_profiles as pp_mod
                pid = route[len("/ecosystem/project-profiles/"):-len("/plan")].strip("/")
                phase = (query.get("phase", ["test"])[0] or "test")
                try:
                    return 200, {"data": pp_mod.plan(pid, phase)}
                except pp_mod.ProfileError as exc:
                    return err(422, "profile_error", str(exc))
            if route == "/requirements/summary" and method == "GET":
                from . import requirements as req_mod
                try:
                    data = req_mod.summary(req_mod.load_registry())
                except Exception:
                    return err(500, "requirements_unavailable", "Requirements registry unavailable")
                return 200, {"data": data}
            if route == "/business" or route.startswith("/business/"):
                from . import business_workflow as biz_mod
                if user["role"] not in WRITE_ROLES and method != "GET":
                    return err(403, "forbidden", "Your role cannot modify business workflows")
                if route == "/business":
                    if method == "GET":
                        return 200, {"data": biz_mod.list_businesses(conn, user["tenant_id"])}
                    if method == "POST":
                        try:
                            out = biz_mod.create_business(conn, user["tenant_id"], data.get("name"),
                                                          data.get("purpose"), actor=user["user_id"])
                        except biz_mod.BusinessError as exc:
                            return err(422, "invalid_business", str(exc))
                        return 201, {"data": out}
                    return err(405, "method_not_allowed", "Use GET or POST")
                parts = [p for p in route[len("/business/"):].split("/") if p]
                bid = parts[0] if parts else ""
                try:
                    if len(parts) == 1 and method == "GET":
                        return 200, {"data": biz_mod.report(conn, user["tenant_id"], bid)}
                    if len(parts) == 2 and parts[1] == "projects":
                        if method == "GET":
                            return 200, {"data": biz_mod.report(conn, user["tenant_id"], bid)["projects"]}
                        if method == "POST":
                            idem = self._s(data, "idempotency_key", 200)
                            if not idem:
                                return err(422, "idempotency_key", "idempotency_key is required")
                            amount = data.get("amount_cents", 25000)
                            out = biz_mod.create_project(
                                conn, user["tenant_id"], bid, data.get("customer_name"), data.get("brief"),
                                amount_cents=amount, currency=data.get("currency", "USD"),
                                idempotency_key=idem, actor=user["user_id"],
                                estimated_tokens=data.get("estimated_tokens", 1000))
                            return 201, {"data": out}
                        return err(405, "method_not_allowed", "Use GET or POST")
                    if len(parts) == 4 and parts[1] == "projects" and parts[3] == "step" and method == "POST":
                        pid = parts[2]
                        step = self._s(data, "step", 60)
                        actor = user["user_id"]
                        if step == "research":
                            out = biz_mod.run_research(conn, user["tenant_id"], bid, pid, actor=actor); code = 200
                        elif step == "analysis":
                            out = biz_mod.produce_deliverable(conn, user["tenant_id"], bid, pid, actor=actor); code = 200
                        elif step == "verification":
                            out = biz_mod.verify_deliverable(conn, user["tenant_id"], bid, pid, actor=actor); code = 200
                        elif step == "quote":
                            out = biz_mod.create_quotation(conn, user["tenant_id"], bid, pid, actor=actor); code = 200
                        elif step == "request_invoice_approval":
                            out = biz_mod.request_invoice_approval(conn, user["tenant_id"], bid, pid, requester=actor); code = 201
                        elif step == "invoice":
                            aid = self._s(data, "approval_id", 40)
                            if not aid:
                                return err(422, "approval_id", "approval_id is required")
                            idem = self._s(data, "idempotency_key", 200) or ("business-invoice:" + pid)
                            out = biz_mod.issue_invoice(conn, user["tenant_id"], bid, pid, approval_id=aid,
                                                        requester=actor, executor=actor, idempotency_key=idem)
                            code = 201
                        elif step == "delivery":
                            out = biz_mod.prepare_delivery(conn, user["tenant_id"], bid, pid, actor=actor); code = 200
                        else:
                            return err(422, "invalid_step", "Unknown business workflow step")
                        return code, {"data": out}
                    return err(404, "not_found", "Unknown business route")
                except biz_mod.BusinessError as exc:
                    return err(422, "business_error", str(exc))
                except approvals_mod.ApprovalError as exc:
                    return err(409, "approval_conflict", str(exc))
            if route == "/providers/connections" or route.startswith("/providers/connections/"):
                from . import provider_manager as pm_mod
                if user["role"] not in WRITE_ROLES and method != "GET":
                    return err(403, "forbidden", "Your role cannot manage provider connections")
                if route == "/providers/connections":
                    if method == "GET":
                        return 200, {"data": pm_mod.list_connections(conn, user["tenant_id"])}
                    if method == "POST":
                        if any(k in data for k in ("key", "api_key", "secret", "token")):
                            return err(422, "secret_rejected", "Raw credentials are not accepted; use key_env reference")
                        try:
                            out = pm_mod.add_connection(
                                conn, user["tenant_id"], name=data.get("name"), kind=data.get("kind"),
                                model=data.get("model"), key_env=data.get("key_env") or "",
                                url=data.get("url") or "", local=bool(data.get("local", False)),
                                priority=data.get("priority", 0))
                        except pm_mod.ProviderManagerError as exc:
                            return err(422, "invalid_provider_connection", str(exc))
                        return 201, {"data": out}
                    return err(405, "method_not_allowed", "Use GET or POST")
                parts = [p for p in route[len("/providers/connections/"):].split("/") if p]
                if not parts or not parts[0].startswith("pc_"):
                    return err(404, "not_found", "Unknown provider connection")
                cid = parts[0]
                try:
                    if len(parts) == 2 and parts[1] == "test" and method == "POST":
                        return 200, {"data": pm_mod.test_connection(conn, user["tenant_id"], cid)}
                    if len(parts) == 2 and parts[1] == "probe" and method == "POST":
                        return 200, {"data": pm_mod.probe_connection(conn, user["tenant_id"], cid,
                                                                       prompt=str(data.get("prompt") or ""))}
                    if len(parts) == 2 and parts[1] == "models" and method == "POST":
                        return 200, {"data": pm_mod.discover_models(conn, user["tenant_id"], cid)}
                    if len(parts) == 2 and parts[1] == "rotate" and method == "POST":
                        return 200, {"data": pm_mod.rotate_reference(conn, user["tenant_id"], cid, data.get("key_env"))}
                    if len(parts) == 2 and parts[1] in ("disable", "enable") and method == "POST":
                        return 200, {"data": pm_mod.set_enabled(conn, user["tenant_id"], cid, parts[1] == "enable")}
                    if len(parts) == 2 and parts[1] == "revoke" and method == "POST":
                        return 200, {"data": pm_mod.revoke(conn, user["tenant_id"], cid)}
                except pm_mod.ProviderManagerError as exc:
                    return err(422, "provider_connection_error", str(exc))
                return err(404, "not_found", "Unknown provider connection route")
            if route == "/execution/containment" and method == "GET":
                from . import containment as c_mod
                return 200, {"data": c_mod.status()}
            if route == "/repositories" or route.startswith("/repositories/"):
                from . import repo_intel as ri_mod
                if route == "/repositories" and method == "GET":
                    return 200, {"data": ri_mod.list_repositories(conn, user["tenant_id"])}
                if route == "/repositories/import" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot import repositories")
                    if any(k in data for k in ("token", "access_token", "api_key")):
                        return err(422, "secret_rejected", "Raw credentials are not accepted; server-side credential reference only")
                    try:
                        out = ri_mod.import_github(conn, user["tenant_id"], data.get("owner"), data.get("repo"),
                                                   ref=data.get("ref"), max_files=int(data.get("max_files", 120)))
                    except ri_mod.RepoError as exc:
                        return err(422, "repository_error", str(exc))
                    return 201, {"data": out}
                if route == "/repositories/import-local" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot import repositories")
                    try:
                        out = ri_mod.import_repository(conn, user["tenant_id"], data.get("name"), data.get("files"),
                                                       provider="local-upload", docs_ingest=bool(data.get("docs_ingest", True)))
                    except ri_mod.RepoError as exc:
                        return err(422, "repository_error", str(exc))
                    return 201, {"data": out}
                if route.startswith("/repositories/") and method == "GET":
                    parts = [p for p in route[len("/repositories/"):].split("/") if p]
                    if len(parts) == 1:
                        try:
                            return 200, {"data": ri_mod.get_repository(conn, user["tenant_id"], parts[0], include_files=query.get("files", ["0"])[0] == "1")}
                        except ri_mod.RepoError as exc:
                            return err(404, "not_found", str(exc))
                if route.startswith("/repositories/") and route.endswith("/contained-tests") and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot execute repository tests")
                    rid = route[len("/repositories/"):-len("/contained-tests")].strip("/")
                    if not rid or "/" in rid:
                        return err(404, "not_found", "Unknown repository route")
                    from . import repo_execution
                    out = repo_execution.run_repository_tests(
                        conn, user["tenant_id"], rid, commit_sha=data.get("commit_sha"),
                        test_files=data.get("test_files"), timeout=min(float(data.get("timeout", 30)), 60.0))
                    return 200, {"data": out}
                if route.startswith("/repositories/") and route.endswith("/graph-sync") and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot sync repository graph")
                    rid = route[len("/repositories/"):-len("/graph-sync")].strip("/")
                    try:
                        out = ri_mod.sync_to_graph(conn, user["tenant_id"], rid, project_id=data.get("project_id"))
                    except ri_mod.RepoError as exc:
                        return err(422, "repository_error", str(exc))
                    return 200, {"data": out}
                return err(404, "not_found", "Unknown repository route")
            if route == "/knowledge" or route.startswith("/knowledge/"):
                from . import knowledge as kn_mod
                if route == "/knowledge/documents" and method == "GET":
                    return 200, {"data": kn_mod.list_documents(conn, user["tenant_id"])}
                if route == "/knowledge/documents" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot ingest documents")
                    import base64 as _b64
                    raw = data.get("content")
                    if data.get("content_base64"):
                        try: raw = _b64.b64decode(str(data.get("content_base64")), validate=True)
                        except Exception: return err(422, "invalid_content", "content_base64 is invalid")
                    try:
                        out = kn_mod.ingest_document(conn, user["tenant_id"], data.get("filename"), raw,
                                                     title=data.get("title"), version=data.get("version"),
                                                     licence=data.get("licence") or "", author=data.get("author") or "",
                                                     metadata=data.get("metadata") if isinstance(data.get("metadata"), dict) else {})
                    except kn_mod.KnowledgeError as exc:
                        return err(422, "knowledge_error", str(exc))
                    return 201, {"data": out}
                if route.startswith("/knowledge/documents/") and method == "GET":
                    try:
                        return 200, {"data": kn_mod.get_document(conn, user["tenant_id"], route[len("/knowledge/documents/"):])}
                    except kn_mod.KnowledgeError as exc:
                        return err(404, "not_found", str(exc))
                if route == "/knowledge/blocks" and method == "GET":
                    return 200, {"data": kn_mod.list_blocks(conn, user["tenant_id"], entity_type=query.get("entity_type", [None])[0],
                                                            document_id=query.get("document_id", [None])[0])}
                if route == "/knowledge/search" and method == "GET":
                    try:
                        return 200, {"data": kn_mod.search(conn, user["tenant_id"], query.get("q", [""])[0],
                                                           entity_type=query.get("entity_type", [None])[0],
                                                           limit=int(query.get("limit", ["20"])[0]))}
                    except Exception as exc:
                        return err(422, "knowledge_error", str(exc))
                if route == "/knowledge/stats" and method == "GET":
                    return 200, {"data": kn_mod.stats(conn, user["tenant_id"])}
                if route == "/knowledge/conflicts" and method == "GET":
                    return 200, {"data": kn_mod.conflicts(conn, user["tenant_id"])}
                return err(404, "not_found", "Unknown knowledge route")
            if route == "/providers/readiness" and method == "GET":
                from . import hive_intelligence as hi_mod
                return 200, {"data": hi_mod.provider_readiness()}
            if route == "/mat/status" and method == "GET":
                from . import mat as mat_mod
                adapter = mat_mod.default_adapter()
                recs = adapter.records()
                return 200, {"data": {"records": len(recs), "revision": adapter.revision,
                                      "repository": mat_mod.MAT_REPO,
                                      "schema_version": mat_mod.MAT_SCHEMA_VERSION,
                                      "classes": sorted({r["record_class"] for r in recs}),
                                      "read_only": True, "offline_snapshot": True}}
            if route == "/mat/records" and method == "GET":
                from . import mat as mat_mod
                adapter = mat_mod.default_adapter()
                q = query.get("q", [None])[0]
                rc = query.get("record_class", [None])[0]
                if q:
                    try:
                        recs = adapter.search(q, record_class=rc, limit=int(query.get("limit", ["25"])[0]))
                    except (mat_mod.MatError, ValueError) as exc:
                        return err(422, "invalid_query", str(exc))
                else:
                    recs = adapter.records()
                    if rc:
                        recs = [r for r in recs if r["record_class"] == rc]
                return 200, {"data": recs, "provenance": {"repository": mat_mod.MAT_REPO,
                                                         "revision": adapter.revision, "read_only": True}}
            if route.startswith("/mat/records/"):
                from . import mat as mat_mod
                adapter = mat_mod.default_adapter()
                parts = [p for p in route[len("/mat/records/"):].split("/") if p]
                if not parts or len(parts[0]) > 20:
                    return err(404, "not_found", "Unknown MAT record")
                try:
                    if len(parts) == 1 and method == "GET":
                        return 200, {"data": adapter.get(parts[0])}
                    if len(parts) == 2 and parts[1] == "properties" and method == "GET":
                        return 200, {"data": adapter.properties(parts[0])}
                    if len(parts) == 2 and parts[1] == "evidence" and method == "GET":
                        return 200, {"data": adapter.evidence_receipt(parts[0])}
                except mat_mod.MatError as exc:
                    return err(404, "not_found", str(exc))
                return err(405, "method_not_allowed", "Unsupported MAT route")
            if route.startswith("/mat/elements/"):
                from . import mat as mat_mod
                if method != "GET":
                    return err(405, "method_not_allowed", "Use GET")
                ident = route[len("/mat/elements/"):].strip("/")
                if not ident or len(ident) > 40:
                    return err(404, "not_found", "Unknown element")
                try:
                    return 200, {"data": mat_mod.default_adapter().element(ident)}
                except mat_mod.MatError as exc:
                    return err(404, "not_found", str(exc))
            if route.startswith("/mat/sources/"):
                from . import mat as mat_mod
                if method != "GET":
                    return err(405, "method_not_allowed", "Use GET")
                sid = route[len("/mat/sources/"):].strip("/")
                if not sid or len(sid) > 80:
                    return err(404, "not_found", "Unknown source")
                try:
                    return 200, {"data": mat_mod.default_adapter().source(sid)}
                except mat_mod.MatError as exc:
                    return err(404, "not_found", str(exc))

            if route == "/companies":
                if method == "GET":
                    page = self._page(query)
                    if page is None:
                        return err(422, "invalid_pagination", "limit 0-%d, offset >= 0" % MAX_LIMIT)
                    sql, limit, offset = page
                    rows = conn.execute(
                        "SELECT id, name, created_at FROM companies WHERE tenant_id = ? ORDER BY created_at, id " + sql,
                        (user["tenant_id"],)).fetchall()
                    return 200, {"data": [dict(r) for r in rows], "page": {"limit": limit or DEFAULT_LIMIT, "offset": offset}}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot create companies")
                    name = self._s(data, "name", 120)
                    if name is False or not name:
                        return err(422, "invalid_name", "name must be a string of 1-120 characters")
                    cid = auth.new_id("co")
                    conn.execute("INSERT INTO companies (id, tenant_id, name, created_at) VALUES (?, ?, ?, ?)",
                                 (cid, user["tenant_id"], name, _now()))
                    conn.commit()
                    return 201, {"data": {"id": cid, "name": name}}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route == "/tasks":
                if method == "GET":
                    page = self._page(query)
                    if page is None:
                        return err(422, "invalid_pagination", "limit 0-%d, offset >= 0" % MAX_LIMIT)
                    sql, limit, offset = page
                    rows = conn.execute(
                        "SELECT id, company_id, title, status, created_at FROM tasks WHERE tenant_id = ? "
                        "ORDER BY created_at, id " + sql, (user["tenant_id"],)).fetchall()
                    return 200, {"data": [dict(r) for r in rows], "page": {"limit": limit or DEFAULT_LIMIT, "offset": offset}}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot create tasks")
                    title = self._s(data, "title", 200)
                    if title is False or not title:
                        return err(422, "invalid_title", "title must be a string of 1-200 characters")
                    company_id = data.get("company_id")
                    if company_id is not None and not isinstance(company_id, str):
                        return err(422, "unknown_company", "company_id must be a string")
                    if company_id is not None:
                        owned = conn.execute("SELECT 1 FROM companies WHERE id = ? AND tenant_id = ?",
                                             (company_id, user["tenant_id"])).fetchone()
                        if owned is None:
                            return err(422, "unknown_company", "company_id does not belong to this tenant")
                    tid = auth.new_id("tk")
                    conn.execute(
                        "INSERT INTO tasks (id, tenant_id, company_id, title, status, created_at) VALUES (?, ?, ?, ?, 'todo', ?)",
                        (tid, user["tenant_id"], company_id, title, _now()))
                    conn.commit()
                    job_id = jobs_mod.enqueue(conn, user["tenant_id"], "task.execute", {"task_id": tid, "title": title})
                    return 201, {"data": {"id": tid, "title": title, "status": "todo", "company_id": company_id, "job_id": job_id}}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route == "/workers" and method == "GET":
                # POL-F088: infrastructure details are admin-only and never expose host/pid
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Worker monitoring is restricted to owner/admin roles")
                rows = conn.execute("SELECT worker_id, kinds, provider, status, started_at, last_heartbeat, processed "
                                    "FROM workers ORDER BY started_at DESC LIMIT 100").fetchall()
                return 200, {"data": [dict(r) for r in rows]}

            if route == "/workers/remote":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Remote worker management is restricted to owner/admin roles")
                if method == "GET":
                    return 200, {"data": remote_workers_mod.list_workers(conn, user["tenant_id"])}
                if method == "POST":
                    name = self._s(data, "name", 120)
                    if not name:
                        return err(422, "invalid_name", "name is required")
                    capabilities = data.get("capabilities")
                    if not isinstance(capabilities, list) or not all(isinstance(c, str) for c in capabilities):
                        return err(422, "invalid_capabilities", "capabilities must be a list of strings")
                    try:
                        out = remote_workers_mod.register(conn, user["tenant_id"], name, capabilities)
                    except Exception as exc:
                        return err(422, "invalid_worker", str(exc))
                    return 201, {"data": out}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route.startswith("/workers/remote/") and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Remote worker management is restricted to owner/admin roles")
                parts = [p for p in route[len("/workers/remote/"):].split("/") if p]
                if len(parts) == 2 and parts[1] == "revoke" and parts[0].startswith("rw_"):
                    if not remote_workers_mod.revoke(conn, user["tenant_id"], parts[0]):
                        return err(404, "not_found", "Unknown or already revoked remote worker")
                    return 200, {"data": {"worker_id": parts[0], "status": "revoked"}}
                return err(404, "not_found", "Unknown remote worker route")

            if route == "/accounts":
                if method == "GET":
                    return 200, {"data": fin_mod.list_accounts(conn, user["tenant_id"])}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot create accounts")
                    try:
                        acc = fin_mod.create_account(conn, user["tenant_id"], data.get("code"), data.get("name"), data.get("kind"))
                    except fin_mod.LedgerError as exc:
                        return err(422, "invalid_account", str(exc))
                    return 201, {"data": acc}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route == "/journal" and method == "POST":
                if user["role"] not in WRITE_ROLES:
                    return err(403, "forbidden", "Your role cannot post journal entries")
                if data.get("approval_id"):
                    aid = self._s(data, "approval_id", 40)
                    idem = self._s(data, "idempotency_key", 200) or ("journal:" + aid)
                    payload = {"memo": data.get("memo", ""), "lines": data.get("lines"),
                               "currency": data.get("currency", "USD")}
                    requester = user["user_id"]
                    if data.get("requester") not in (None, requester):
                        return err(403, "identity_mismatch", "requester must be the authenticated principal")
                    try:
                        entry = fin_mod.post_approved_entry(conn, user["tenant_id"], aid, requester,
                                                            user["user_id"], payload, idem)
                    except approvals_mod.ApprovalError as exc:
                        return err(409, "approval_conflict", str(exc))
                    except fin_mod.LedgerError as exc:
                        return err(422, "invalid_entry", str(exc))
                    return 201, {"data": entry}
                try:
                    entry = fin_mod.post_entry(conn, user["tenant_id"], data.get("memo", ""), data.get("lines"),
                                               idempotency_key=data.get("idempotency_key"),
                                               currency=data.get("currency", "USD"))
                except fin_mod.LedgerError as exc:
                    return err(422, "invalid_entry", str(exc))
                return 201, {"data": entry}

            if route == "/trial-balance" and method == "GET":
                return 200, {"data": fin_mod.trial_balance(conn, user["tenant_id"])}

            if route == "/jobs":
                if method == "GET":
                    page = self._page(query)
                    if page is None:
                        return err(422, "invalid_pagination", "limit 0-%d, offset >= 0" % MAX_LIMIT)
                    _, limit, offset = page
                    return 200, {"data": jobs_mod.listing(conn, user["tenant_id"], limit or DEFAULT_LIMIT, offset),
                                 "page": {"limit": limit or DEFAULT_LIMIT, "offset": offset}}
                if method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot create jobs")
                    kind = self._s(data, "kind", 80)
                    if kind is False or not kind:
                        return err(422, "invalid_kind", "kind must be a string of 1-80 characters")
                    if kind == "plan.step":
                        return err(403, "reserved_kind", "Plan steps can only be created by the approved-plan coordinator")
                    payload = data.get("payload", {})
                    if not isinstance(payload, dict):
                        return err(422, "invalid_payload", "payload must be an object")
                    jid = jobs_mod.enqueue(conn, user["tenant_id"], kind, payload)
                    return 201, {"data": {"id": jid, "kind": kind, "status": "queued"}}
                return err(405, "method_not_allowed", "Use GET or POST")

            if route.startswith("/jobs/"):
                parts = [p for p in route[len("/jobs/"):].split("/") if p]
                if not parts or not parts[0].startswith("jb_") or len(parts[0]) > 40:
                    return err(404, "not_found", "Unknown job")
                job_id = parts[0]
                job = jobs_mod.get(conn, user["tenant_id"], job_id)
                if job is None:
                    return err(404, "not_found", "Unknown job")
                if len(parts) == 1 and method == "GET":
                    return 200, {"data": job}
                if len(parts) == 2 and parts[1] == "events" and method == "GET":
                    return 200, {"data": jobs_mod.events(conn, job_id, user["tenant_id"])}
                if len(parts) == 2 and parts[1] == "cancel" and method == "POST":
                    if user["role"] not in WRITE_ROLES:
                        return err(403, "forbidden", "Your role cannot cancel jobs")
                    if not jobs_mod.cancel(conn, user["tenant_id"], job_id):
                        return err(409, "not_cancellable", "Job is already finished")
                    return 200, {"data": {"id": job_id, "status": "cancelled"}}
                return err(405, "method_not_allowed", "Unsupported job route")

            return err(404, "not_found", "Unknown route")
        except Exception:
            try:
                conn.rollback()
            except Exception:
                pass
            raise
        finally:
            conn.close()

    # ---------- auth ----------
    def _register(self, data):
        email = self._s(data, "email", 254)
        password = data.get("password")
        tenant_name = self._s(data, "tenant_name", 120, ) if data.get("tenant_name") is not None else None
        if tenant_name is False:
            return err(422, "invalid_tenant", "tenant_name must be a string (max 120 characters)")
        if not auth.valid_email((email or "").lower() if isinstance(email, str) else None):
            return err(422, "invalid_email", "A valid email address is required")
        email = email.lower()
        if not isinstance(password, str) or not (auth.MIN_PASSWORD <= len(password) <= auth.MAX_PASSWORD):
            return err(422, "weak_password", "Password must be a string of %d-%d characters" % (auth.MIN_PASSWORD, auth.MAX_PASSWORD))
        tenant_name = tenant_name or (email.split("@")[0] + "'s workspace")
        conn = self.db.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone():
                conn.execute("ROLLBACK")
                return err(409, "email_taken", "An account with that email already exists")
            tenant_id, user_id, now = auth.new_id("tn"), auth.new_id("us"), _now()
            conn.execute("INSERT INTO tenants (id, name, created_at) VALUES (?, ?, ?)", (tenant_id, tenant_name, now))
            conn.execute(
                "INSERT INTO users (id, tenant_id, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, 'owner', ?)",
                (user_id, tenant_id, email, auth.hash_password(password), now))
            conn.commit()
        except Exception:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()
        conn = self.db.connect()
        try:
            token = auth.new_session(conn, user_id)
        finally:
            conn.close()
        return 201, {"data": {"token": token, "user": {"id": user_id, "email": email, "role": "owner", "tenant_id": tenant_id}}}

    def _login(self, data):
        email = self._s(data, "email", 254)
        password = data.get("password")
        if not isinstance(email, str) or not isinstance(password, str):
            return err(401, "invalid_credentials", "Email or password is incorrect")
        email = email.lower()
        conn = self.db.connect()
        try:
            row = conn.execute("SELECT id, tenant_id, password_hash, role FROM users WHERE email = ?", (email,)).fetchone()
            if row is None:
                return err(401, "invalid_credentials", "Email or password is incorrect")
            ok, needs_rehash = auth.verify_password(password, row["password_hash"])
            if not ok:
                return err(401, "invalid_credentials", "Email or password is incorrect")
            if needs_rehash:  # transparent upgrade of weaker stored hashes (POL-F009)
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (auth.hash_password(password), row["id"]))
                conn.commit()
            token = auth.new_session(conn, row["id"])
        finally:
            conn.close()
        return 200, {"data": {"token": token, "user": {"id": row["id"], "email": email, "role": row["role"], "tenant_id": row["tenant_id"]}}}
