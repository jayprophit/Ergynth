"""Optional authenticated two-peer Hive Mind federation (Workstream D).

Peers are paired with a shared federation secret (rotatable by re-pairing).
Hello/result envelopes are canonical-JSON HMAC-SHA256 signed, nonce-replay
protected and expiry-bound. Grants are capability-scoped, expiring and
revocable. Delegated tasks never bypass local governance: the receiver still
enforces its own Hive approval and budget rules and executes inside its own
Hive Mind. Delegation ids are unique per peer/idempotency key so repeated
acceptance or result delivery cannot create duplicate execution.

This is a genuine two-independent-database protocol; qualification across
separate deployed hosts/projects requires a deployed peer endpoint and is
reported separately.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from . import approvals, budgets, hive

FEDERATION_SCHEMA = "ergynth.federation/1"
DIGEST_RE = __import__("re").compile(r"^sha256:[0-9a-f]{64}$")


class FederationError(ValueError):
    pass


def _now(delta: float = 0.0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=delta)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _canon(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf8")


def _sign(secret: str, payload: dict) -> str:
    return hmac.new(secret.encode("utf8"), _canon(payload), hashlib.sha256).hexdigest()


def _seal(secret: str, payload: dict) -> dict:
    return {"payload": payload, "signature": _sign(secret, payload)}


def _verify_sealed(secret: str, envelope: dict, *, check_expiry: bool = True) -> dict:
    if not isinstance(envelope, dict) or not isinstance(envelope.get("payload"), dict) or not isinstance(envelope.get("signature"), str):
        raise FederationError("invalid federation envelope")
    payload = envelope["payload"]
    expected = _sign(secret, payload)
    if not hmac.compare_digest(expected, envelope["signature"]):
        raise FederationError("federation signature verification failed")
    if check_expiry:
        exp = payload.get("expires_at")
        if not isinstance(exp, str) or exp <= _now():
            raise FederationError("federation envelope expired")
    return payload


@contextmanager
def _write(conn):
    owns = not conn.in_transaction
    if owns:
        conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        if owns:
            conn.commit()
    except BaseException:
        if owns:
            conn.rollback()
        raise


def _peer(conn, peer_id: str):
    row = conn.execute("SELECT * FROM federation_peers WHERE peer_id = ?", (peer_id,)).fetchone()
    if row is None:
        raise FederationError("unknown federation peer")
    if row["status"] != "active":
        raise FederationError("federation peer is not active")
    return row


def local_capabilities(conn, local_hive_id: str) -> list[str]:
    hive._identity_row(conn, local_hive_id)
    caps = {"hive.task", "hive.intelligence", "mat.read"}
    for a in hive.discover_agents(conn, local_hive_id):
        caps.update(a["capabilities"])
    return sorted(caps)


def pair_peer(conn, local_hive_id: str, remote_hive_id: str, name: str, shared_secret: str,
              capabilities=None) -> dict:
    hive._identity_row(conn, local_hive_id)
    if not isinstance(remote_hive_id, str) or not remote_hive_id or len(remote_hive_id) > 80:
        raise FederationError("remote_hive_id required")
    if remote_hive_id == local_hive_id:
        raise FederationError("cannot pair a hive with itself")
    if not isinstance(shared_secret, str) or len(shared_secret) < 32:
        raise FederationError("shared_secret must be at least 32 characters")
    caps = sorted({str(c) for c in (capabilities or [])})
    peer_id = "fp_" + secrets.token_hex(8)
    with _write(conn):
        if conn.execute("SELECT 1 FROM federation_peers WHERE local_hive_id = ? AND remote_hive_id = ?",
                        (local_hive_id, remote_hive_id)).fetchone():
            raise FederationError("peer already paired")
        conn.execute("INSERT INTO federation_peers (peer_id, local_hive_id, remote_hive_id, name, shared_secret, "
                     "capabilities, manifest_version, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)",
                     (peer_id, local_hive_id, remote_hive_id, str(name)[:120], shared_secret,
                      json.dumps(caps), FEDERATION_SCHEMA, _now()))
    return {"peer_id": peer_id, "local_hive_id": local_hive_id, "remote_hive_id": remote_hive_id,
            "name": str(name)[:120], "status": "active",
            "shared_secret_fingerprint": "sha256:" + hashlib.sha256(shared_secret.encode()).hexdigest()[:16],
            "manifest_version": FEDERATION_SCHEMA}


def set_peer_status(conn, peer_id: str, status: str) -> dict:
    if status not in ("active", "suspended"):
        raise FederationError("status must be active or suspended")
    with _write(conn):
        cur = conn.execute("UPDATE federation_peers SET status = ? WHERE peer_id = ?", (status, peer_id))
        if cur.rowcount != 1:
            raise FederationError("unknown federation peer")
    return {"peer_id": peer_id, "status": status}


def issue_hello(conn, local_hive_id: str, peer_id: str, nonce: str | None = None, ttl_seconds: int = 120) -> dict:
    row = _peer(conn, peer_id)
    if row["local_hive_id"] != local_hive_id:
        raise FederationError("peer does not belong to this local hive")
    nonce = nonce or secrets.token_hex(16)
    now = _now()
    payload = {"schema": FEDERATION_SCHEMA, "from_hive": local_hive_id, "to_hive": row["remote_hive_id"],
               "nonce": nonce, "issued_at": now, "expires_at": _now(float(ttl_seconds)),
               "capabilities": local_capabilities(conn, local_hive_id),
               "manifest_version": FEDERATION_SCHEMA}
    return _seal(row["shared_secret"], payload)


def verify_hello(conn, peer_id: str, envelope: dict) -> dict:
    row = _peer(conn, peer_id)
    payload = _verify_sealed(row["shared_secret"], envelope)
    if payload.get("from_hive") != row["remote_hive_id"] or payload.get("to_hive") != row["local_hive_id"]:
        raise FederationError("hello identity does not match paired peer")
    if payload.get("schema") != FEDERATION_SCHEMA:
        raise FederationError("unsupported federation schema")
    caps = payload.get("capabilities")
    if not isinstance(caps, list) or any(not isinstance(c, str) for c in caps):
        raise FederationError("invalid capabilities manifest")
    with _write(conn):
        try:
            conn.execute("INSERT INTO federation_nonces (peer_id, nonce, expires_at, created_at) VALUES (?, ?, ?, ?)",
                         (peer_id, str(payload["nonce"])[:200], payload.get("expires_at"), _now()))
        except Exception as exc:  # noqa: BLE001
            raise FederationError("replayed federation nonce") from exc
        conn.execute("UPDATE federation_peers SET last_seen = ?, capabilities = ? WHERE peer_id = ?",
                     (_now(), json.dumps(sorted(set(caps))), peer_id))
    return payload


def exchange_capabilities(conn, peer_id: str, hello_envelope: dict) -> dict:
    payload = verify_hello(conn, peer_id, hello_envelope)
    row = _peer(conn, peer_id)
    local = set(local_capabilities(conn, row["local_hive_id"]))
    remote = set(payload["capabilities"])
    return {"peer_id": peer_id, "remote_hive_id": row["remote_hive_id"],
            "local_capabilities": sorted(local), "remote_capabilities": sorted(remote),
            "common": sorted(local & remote), "manifest_version": FEDERATION_SCHEMA}


def grant(conn, local_hive_id: str, peer_id: str, capabilities, *, ttl_seconds: int = 3600,
          max_tasks: int = 10) -> dict:
    row = _peer(conn, peer_id)
    if row["local_hive_id"] != local_hive_id:
        raise FederationError("peer does not belong to this local hive")
    caps = sorted({str(c) for c in (capabilities or []) if isinstance(c, str) and c})
    if not caps:
        raise FederationError("at least one capability is required")
    if type(max_tasks) is not int or not (1 <= max_tasks <= 10000):
        raise FederationError("max_tasks must be 1..10000")
    if not (60 <= int(ttl_seconds) <= 30 * 86400):
        raise FederationError("ttl_seconds out of range")
    gid = "fg_" + secrets.token_hex(8)
    expires = _now(float(ttl_seconds))
    with _write(conn):
        conn.execute("INSERT INTO federation_grants (id, local_hive_id, peer_id, capabilities, max_tasks, expires_at, created_at) "
                     "VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (gid, local_hive_id, peer_id, json.dumps(caps), max_tasks, expires, _now()))
    return {"grant_id": gid, "peer_id": peer_id, "capabilities": caps, "max_tasks": max_tasks,
            "expires_at": expires, "status": "active"}


def revoke_grant(conn, local_hive_id: str, grant_id: str, *, cancel_pending: bool = True) -> dict:
    with _write(conn):
        row = conn.execute("SELECT * FROM federation_grants WHERE id = ? AND local_hive_id = ?",
                           (grant_id, local_hive_id)).fetchone()
        if row is None or row["revoked_at"]:
            raise FederationError("grant missing or already revoked")
        conn.execute("UPDATE federation_grants SET revoked_at = ? WHERE id = ?", (_now(), grant_id))
        pending = conn.execute("SELECT id, budget_reservation_id FROM federation_delegations "
                               "WHERE grant_id = ? AND direction = 'out' AND status IN ('pending','reconcile_required')",
                               (grant_id,)).fetchall()
        cancelled = []
        if cancel_pending:
            for d in pending:
                conn.execute("UPDATE federation_delegations SET status = 'cancelled', error = 'grant_revoked', updated_at = ? WHERE id = ?",
                             (_now(), d["id"]))
                cancelled.append(d["id"])
    if cancel_pending:
        for d in pending:
            if d["budget_reservation_id"]:
                budgets.cancel(conn, d["budget_reservation_id"], "federation_grant_revoked")
    return {"grant_id": grant_id, "status": "revoked", "cancelled_delegations": cancelled}


def _active_grant(conn, local_hive_id: str, peer_id: str, grant_id: str, capability: str):
    g = conn.execute("SELECT * FROM federation_grants WHERE id = ? AND local_hive_id = ? AND peer_id = ?",
                     (grant_id, local_hive_id, peer_id)).fetchone()
    if g is None:
        raise FederationError("federation grant not found")
    if g["revoked_at"]:
        raise FederationError("federation grant revoked")
    if g["expires_at"] <= _now():
        raise FederationError("federation grant expired")
    if capability not in json.loads(g["capabilities"]):
        raise FederationError("capability not authorised by federation grant")
    used = conn.execute("SELECT COUNT(*) FROM federation_delegations WHERE grant_id = ? AND direction = 'out' "
                        "AND status != 'cancelled'", (grant_id,)).fetchone()[0]
    if used >= g["max_tasks"]:
        raise FederationError("federation grant task limit reached")
    return g


def _delegation_row(conn, delegation_id: str):
    row = conn.execute("SELECT * FROM federation_delegations WHERE id = ?", (delegation_id,)).fetchone()
    if row is None:
        raise FederationError("federation delegation not found")
    return row


def _out_envelope(conn, row) -> dict:
    peer = conn.execute("SELECT * FROM federation_peers WHERE peer_id = ?", (row["peer_id"],)).fetchone()
    if peer is None:
        raise FederationError("peer missing for delegation")
    payload = {"schema": FEDERATION_SCHEMA, "delegation_id": row["id"], "from_hive": row["local_hive_id"],
               "to_hive": peer["remote_hive_id"], "capability": row["capability"],
               "payload": json.loads(row["payload"]), "idempotency_key": row["idempotency_key"],
               "requester": row["requester"], "estimated_tokens": row["estimated_tokens"],
               "issued_at": row["created_at"], "expires_at": row["expires_at"]}
    return _seal(peer["shared_secret"], payload)


def delegate_task(conn, local_hive_id: str, peer_id: str, capability: str, payload: dict, *,
                  idempotency_key: str, grant_id: str, requester: str = "federation",
                  local_approval_id: str | None = None, estimated_tokens: int = 0,
                  ttl_seconds: int = 600) -> dict:
    row = _peer(conn, peer_id)
    if row["local_hive_id"] != local_hive_id:
        raise FederationError("peer does not belong to this local hive")
    if not isinstance(capability, str) or not capability or len(capability) > 128:
        raise FederationError("capability required")
    if not isinstance(payload, dict):
        raise FederationError("payload must be an object")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise FederationError("idempotency_key required")
    if not isinstance(estimated_tokens, int) or isinstance(estimated_tokens, bool) or estimated_tokens < 0:
        raise FederationError("estimated_tokens must be a non-negative integer")
    existing = conn.execute("SELECT * FROM federation_delegations WHERE local_hive_id = ? AND peer_id = ? "
                            "AND direction = 'out' AND idempotency_key = ?",
                            (local_hive_id, peer_id, idempotency_key)).fetchone()
    if existing is not None:
        if existing["capability"] != capability or json.loads(existing["payload"]) != payload:
            raise FederationError("idempotency key already bound to a different delegation")
        return {"duplicate": True, "delegation_id": existing["id"], "status": existing["status"],
                "envelope": _out_envelope(conn, existing)}
    _active_grant(conn, local_hive_id, peer_id, grant_id, capability)
    peer_caps = set(json.loads(row["capabilities"] or "[]"))
    if peer_caps and capability not in peer_caps:
        raise FederationError("capability not advertised by peer manifest")
    tenant = hive._identity_row(conn, local_hive_id)["tenant_id"]
    approval_required = approvals.classify(capability) == "high"
    approval_payload = {"local_hive_id": local_hive_id, "peer_id": peer_id, "capability": capability,
                        "payload": payload, "idempotency_key": idempotency_key}
    action = "federation.delegate:" + capability
    if approval_required:
        if not local_approval_id:
            raise FederationError("consequential federation delegation requires a local approval")
        try:
            if not approvals.check(conn, tenant, local_approval_id, action, approval_payload):
                raise FederationError("local approval missing, expired, revoked or not bound to this delegation")
        except approvals.ApprovalError as exc:
            raise FederationError("local approval invalid: " + str(exc)) from exc
    reservation_id = None
    if estimated_tokens:
        reservation_id = budgets.reserve(conn, tenant, estimated_tokens, 0.0, owner=requester,
                                         task_id=None)
        if reservation_id is None:
            raise FederationError("local budget enforcement denied the federation delegation")
    delegation_id = "fd_" + secrets.token_hex(8)
    now = _now()
    expires = _now(float(ttl_seconds))
    try:
        with _write(conn):
            if approval_required:
                approvals._consume_in_tx(conn, tenant, local_approval_id, action,
                                         approval_payload, requester, "federation:" + local_hive_id,
                                         delegation_id)
            conn.execute(
                "INSERT INTO federation_delegations (id, local_hive_id, peer_id, direction, grant_id, capability, "
                "payload, idempotency_key, requester, status, approval_id, budget_reservation_id, estimated_tokens, "
                "expires_at, created_at, updated_at) VALUES (?, ?, ?, 'out', ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)",
                (delegation_id, local_hive_id, peer_id, grant_id, capability, json.dumps(payload, sort_keys=True),
                 idempotency_key, requester, local_approval_id, reservation_id, estimated_tokens,
                 expires, now, now))
    except Exception:
        if reservation_id:
            budgets.cancel(conn, reservation_id, "federation_delegation_failed")
        raise
    out = _delegation_row(conn, delegation_id)
    return {"duplicate": False, "delegation_id": delegation_id, "status": "pending",
            "expires_at": expires, "envelope": _out_envelope(conn, out)}


def accept_delegation(conn, peer_id: str, envelope: dict, *, receiver_approval_id: str | None = None) -> dict:
    row = _peer(conn, peer_id)
    payload = _verify_sealed(row["shared_secret"], envelope)
    if payload.get("schema") != FEDERATION_SCHEMA:
        raise FederationError("unsupported federation schema")
    if payload.get("from_hive") != row["remote_hive_id"] or payload.get("to_hive") != row["local_hive_id"]:
        raise FederationError("delegation identity does not match paired peer")
    delegation_id = payload.get("delegation_id")
    capability = payload.get("capability")
    task_payload = payload.get("payload")
    if not isinstance(delegation_id, str) or not isinstance(capability, str) or not isinstance(task_payload, dict):
        raise FederationError("invalid delegation envelope")
    local_hive = row["local_hive_id"]
    existing = conn.execute("SELECT * FROM federation_delegations WHERE local_hive_id = ? AND peer_id = ? "
                            "AND direction = 'in' AND remote_delegation_id = ?",
                            (local_hive, peer_id, delegation_id)).fetchone()
    if existing is not None:
        return {"duplicate": True, "delegation_id": existing["id"], "task_id": existing["task_id"],
                "status": existing["status"]}
    try:
        dispatched = hive.dispatch_task(conn, local_hive, capability, task_payload,
                                        requester="federation:" + row["remote_hive_id"],
                                        approval_id=receiver_approval_id,
                                        estimated_tokens=int(payload.get("estimated_tokens") or 0))
    except hive.HiveError as exc:
        raise FederationError("local hive refused delegated task: " + str(exc)) from exc
    local_id = "fd_" + secrets.token_hex(8)
    now = _now()
    try:
        with _write(conn):
            conn.execute(
                "INSERT INTO federation_delegations (id, local_hive_id, peer_id, direction, remote_delegation_id, "
                "capability, payload, idempotency_key, requester, status, task_id, approval_id, estimated_tokens, "
                "expires_at, created_at, updated_at) VALUES (?, ?, ?, 'in', ?, ?, ?, ?, ?, 'pending', ?, ?, ?, ?, ?, ?)",
                (local_id, local_hive, peer_id, delegation_id, capability, json.dumps(task_payload, sort_keys=True),
                 payload.get("idempotency_key"), str(payload.get("requester") or ""), dispatched["task_id"],
                 receiver_approval_id, int(payload.get("estimated_tokens") or 0), payload.get("expires_at"),
                 now, now))
    except Exception:
        # dispatch_task committed a stage; fail closed by cancelling its job/task reservation
        if dispatched.get("budget_reservation_id"):
            budgets.cancel(conn, dispatched["budget_reservation_id"], "federation_duplicate_conflict")
        raise
    return {"duplicate": False, "delegation_id": local_id, "task_id": dispatched["task_id"],
            "status": "pending"}


def seal_result(conn, local_hive_id: str, peer_id: str, inbound_delegation_id: str, *,
                tokens_used: int = 0, usd_used: float = 0.0) -> dict:
    row = _delegation_row(conn, inbound_delegation_id)
    if row["direction"] != "in" or row["local_hive_id"] != local_hive_id or row["peer_id"] != peer_id:
        raise FederationError("inbound delegation not found for this hive/peer")
    task = hive.task_record(conn, local_hive_id, row["task_id"])
    if task["status"] != "completed" or not task["evidence_digest"]:
        raise FederationError("delegated task is not completed with evidence")
    peer = _peer(conn, peer_id)
    result_obj = json.loads(task["result"] or "{}")
    payload = {"schema": FEDERATION_SCHEMA, "delegation_id": row["remote_delegation_id"],
               "from_hive": local_hive_id, "to_hive": peer["remote_hive_id"],
               "task_id": task["id"], "capability": row["capability"],
               "evidence_digest": task["evidence_digest"], "result": result_obj,
               "tokens_used": int(tokens_used), "usd_used": float(usd_used),
               "completed_at": _now(), "expires_at": _now(3600)}
    with _write(conn):
        conn.execute("UPDATE federation_delegations SET status = 'completed', evidence_digest = ?, result = ?, "
                     "updated_at = ? WHERE id = ?", (task["evidence_digest"], json.dumps(result_obj, sort_keys=True),
                                                     _now(), inbound_delegation_id))
    return _seal(peer["shared_secret"], payload)


def verify_result(conn, peer_id: str, result_envelope: dict) -> dict:
    row_peer = _peer(conn, peer_id)
    payload = _verify_sealed(row_peer["shared_secret"], result_envelope)
    if payload.get("from_hive") != row_peer["remote_hive_id"] or payload.get("to_hive") != row_peer["local_hive_id"]:
        raise FederationError("result identity does not match paired peer")
    delegation_id = payload.get("delegation_id")
    out = conn.execute("SELECT * FROM federation_delegations WHERE id = ? AND peer_id = ? AND direction = 'out'",
                       (delegation_id, peer_id)).fetchone()
    if out is None:
        raise FederationError("unknown outbound delegation for result")
    if out["capability"] != payload.get("capability"):
        raise FederationError("result capability does not match delegation")
    digest = payload.get("evidence_digest")
    if not isinstance(digest, str) or not DIGEST_RE.match(digest):
        raise FederationError("result evidence digest invalid")
    if out["status"] == "completed":
        return {"duplicate": True, "delegation_id": delegation_id, "status": "completed",
                "evidence_digest": out["evidence_digest"]}
    if out["status"] == "cancelled":
        raise FederationError("delegation was cancelled/revoked")
    result_obj = payload.get("result")
    with _write(conn):
        conn.execute("UPDATE federation_delegations SET status = 'completed', evidence_digest = ?, result = ?, "
                     "updated_at = ? WHERE id = ? AND direction = 'out'",
                     (digest, json.dumps(result_obj, sort_keys=True), _now(), delegation_id))
    if out["budget_reservation_id"]:
        budgets.settle(conn, out["budget_reservation_id"], int(payload.get("tokens_used") or 0),
                       float(payload.get("usd_used") or 0.0))
    try:
        hive.remember(conn, out["local_hive_id"], "federation_evidence", "delegation:" + delegation_id,
                      {"peer_id": peer_id, "capability": out["capability"], "evidence_digest": digest,
                       "task_id": payload.get("task_id"), "result": result_obj}, confidence=0.8)
    except hive.HiveError:
        pass
    return {"duplicate": False, "delegation_id": delegation_id, "status": "completed",
            "evidence_digest": digest, "task_id": payload.get("task_id")}


def reconcile_delegations(conn, local_hive_id: str, peer_id: str | None = None) -> dict:
    now = _now()
    sql = ("SELECT id, peer_id FROM federation_delegations WHERE local_hive_id = ? AND direction = 'out' "
           "AND status = 'pending' AND expires_at IS NOT NULL AND expires_at <= ?")
    params = [local_hive_id, now]
    if peer_id:
        sql += " AND peer_id = ?"; params.append(peer_id)
    with _write(conn):
        rows = conn.execute(sql, params).fetchall()
        for r in rows:
            conn.execute("UPDATE federation_delegations SET status = 'reconcile_required', updated_at = ? WHERE id = ?",
                         (now, r["id"]))
    return {"reconcile_required": [r["id"] for r in rows]}


def reissue_envelope(conn, delegation_id: str, extend_seconds: int = 600) -> dict:
    row = _delegation_row(conn, delegation_id)
    if row["direction"] != "out":
        raise FederationError("only outbound delegations can be reissued")
    if row["status"] not in ("pending", "reconcile_required"):
        raise FederationError("delegation is not reissuable (status=%s)" % row["status"])
    if not (1 <= int(extend_seconds) <= 86400):
        raise FederationError("extend_seconds out of range")
    with _write(conn):
        conn.execute("UPDATE federation_delegations SET expires_at = ?, status = 'pending', updated_at = ? WHERE id = ?",
                     (_now(float(extend_seconds)), _now(), delegation_id))
    return _out_envelope(conn, _delegation_row(conn, delegation_id))


def abandon_delegation(conn, delegation_id: str, reason: str = "abandoned") -> dict:
    row = _delegation_row(conn, delegation_id)
    if row["status"] == "completed":
        raise FederationError("cannot abandon a completed delegation")
    with _write(conn):
        conn.execute("UPDATE federation_delegations SET status = 'failed', error = ?, updated_at = ? WHERE id = ?",
                     (str(reason)[:200], _now(), delegation_id))
    if row["budget_reservation_id"]:
        budgets.cancel(conn, row["budget_reservation_id"], "federation_delegation_abandoned")
    return {"delegation_id": delegation_id, "status": "failed"}


def status(conn, local_hive_id: str) -> dict:
    hive._identity_row(conn, local_hive_id)
    peers = []
    for p in conn.execute("SELECT peer_id, remote_hive_id, name, capabilities, manifest_version, status, created_at, "
                          "last_seen FROM federation_peers WHERE local_hive_id = ? ORDER BY created_at",
                          (local_hive_id,)).fetchall():
        d = dict(p); d["capabilities"] = json.loads(d["capabilities"] or "[]"); peers.append(d)
    grants = []
    for g in conn.execute("SELECT id, peer_id, capabilities, max_tasks, expires_at, revoked_at FROM federation_grants "
                          "WHERE local_hive_id = ? ORDER BY created_at", (local_hive_id,)).fetchall():
        d = dict(g); d["capabilities"] = json.loads(d["capabilities"] or "[]"); grants.append(d)
    counts = {r["status"]: r["n"] for r in conn.execute(
        "SELECT status, COUNT(*) AS n FROM federation_delegations WHERE local_hive_id = ? GROUP BY status",
        (local_hive_id,)).fetchall()}
    return {"hive_id": local_hive_id, "schema": FEDERATION_SCHEMA, "peers": peers,
            "grants": grants, "delegation_counts": counts}
