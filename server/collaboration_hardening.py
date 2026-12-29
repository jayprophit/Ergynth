"""Stage 121 security, concurrency and recovery hardening for collaboration.

Adds authenticated checkpoints (HMAC key stored separately from the DB),
durable work leases, atomic budget reservations and effective emergency stop.
This module reuses ai_collaboration tables rather than creating another authority.
"""
from __future__ import annotations

import datetime, hashlib, hmac, json, os, re, secrets, time
from pathlib import Path
from . import ai_collaboration as collab, ai_tools

ALLOWED_CAPABILITIES = collab.ALLOWED_CAPABILITIES if hasattr(collab, "ALLOWED_CAPABILITIES") else {
    "engineering", "research", "testing", "verification", "security", "business", "finance",
    "operations", "education", "science", "manufacturing", "marketing", "support",
    "infrastructure", "learning", "planning"}
UNSAFE = re.compile(r"(?i)(rm\s+-rf|sudo\b|chmod\s+[0-7]|chown\b|curl\b[^\n]*\|\s*(sh|bash)|wget\b[^\n]*\|\s*(sh|bash)|os\.system|subprocess\.|eval\s*\(|exec\s*\(|drop\s+table|delete\s+from|disable\s+(security|auth)|bypass\s+(approval|security)|grant\s+admin|export\s+(secret|credential)|read\s+credential|/etc/shadow|\.\./)")


class HardeningError(collab.CollaborationError):
    pass


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _require_cycle(conn, tenant_id, cycle_id):
    return collab._require_cycle(conn, tenant_id, cycle_id)


def _actor(value, field):
    if not isinstance(value, str) or not value.strip() or len(value) > 300:
        raise HardeningError(field + " invalid")
    if not re.fullmatch(r"[A-Za-z0-9_.:@/\-]{1,300}", value.strip()) or ".." in value:
        raise HardeningError(field + " contains unsupported characters")
    return value.strip()


def validate_evidence_refs(refs):
    if refs is None:
        return []
    if not isinstance(refs, list) or len(refs) > 100:
        raise HardeningError("evidence_refs must be a bounded list")
    out = []
    for r in refs:
        if not isinstance(r, str) or not r.strip() or len(r) > 1000:
            raise HardeningError("evidence reference invalid")
        if ".." in r or r.startswith("/") or "\x00" in r or ai_tools.SECRET_RE.search(r):
            raise HardeningError("evidence reference unsafe")
        out.append(r.strip())
    return out


def validate_instruction(content):
    """Strict untrusted reviewer schema plus capability/command safety checks."""
    parsed = collab.parse_review_instruction(content)
    for item in parsed["instructions"]:
        if UNSAFE.search(item):
            raise HardeningError("unsafe operational instruction rejected")
    for task in parsed["next_tasks"]:
        if task["capability"] not in ALLOWED_CAPABILITIES:
            raise HardeningError("capability not allowlisted")
        if UNSAFE.search(task["instruction"]):
            raise HardeningError("unsafe operational instruction rejected")
        for rid in task["requirement_ids"]:
            if not re.fullmatch(r"[A-Za-z0-9_.:\-]{1,120}", rid):
                raise HardeningError("requirement id invalid")
    if parsed["decision"] in ("approve", "revise") and not parsed["instructions"] and not parsed["next_tasks"]:
        raise HardeningError("approve/revise requires instructions or next_tasks")
    return parsed


def _key_file(conn):
    row = conn.execute("PRAGMA database_list").fetchone()
    path = row[2] if row and len(row) > 2 else ""
    if path:
        return Path(path + ".collab.key")
    env = os.environ.get("ERGYNTH_CHECKPOINT_KEY_FILE")
    if env:
        return Path(env)
    raise HardeningError("checkpoint key file unavailable for in-memory database")


def _key(conn):
    kp = _key_file(conn)
    if kp.exists():
        raw = kp.read_text(encoding="utf-8").strip()
        if raw:
            return raw.encode()
    key = secrets.token_hex(32)
    try:
        fd = os.open(str(kp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(key)
        return key.encode()
    except FileExistsError:
        raw = kp.read_text(encoding="utf-8").strip()
        if not raw:
            raise HardeningError("checkpoint key file empty")
        return raw.encode()


def _sign(conn, tenant_id, cycle_id, seq, state_json):
    msg = ("%s|%s|%s|%s" % (tenant_id, cycle_id, seq, state_json)).encode()
    return "hmac-sha256:" + hmac.new(_key(conn), msg, hashlib.sha256).hexdigest()


def authenticated_checkpoint(conn, tenant_id, cycle_id, note=""):
    out = collab.checkpoint_cycle(conn, tenant_id, cycle_id, note=note)
    row = conn.execute("SELECT state_json FROM collaboration_checkpoints WHERE id=?", (out["checkpoint_id"],)).fetchone()
    sig = _sign(conn, tenant_id, cycle_id, out["seq"], row["state_json"])
    conn.execute("UPDATE collaboration_checkpoints SET signature=? WHERE id=?", (sig, out["checkpoint_id"]))
    conn.commit()
    out["signature"] = sig
    out["authenticated"] = True
    return out


def recover_authenticated(conn, tenant_id, cycle_id):
    _require_cycle(conn, tenant_id, cycle_id)
    row = conn.execute(
        "SELECT * FROM collaboration_checkpoints WHERE tenant_id=? AND cycle_id=? ORDER BY seq DESC LIMIT 1",
        (tenant_id, cycle_id)).fetchone()
    if row is None:
        raise HardeningError("no authenticated checkpoint")
    state_json = row["state_json"]
    actual = "sha256:" + hashlib.sha256(state_json.encode()).hexdigest()
    if actual != row["digest"]:
        raise HardeningError("checkpoint digest mismatch")
    expected = _sign(conn, tenant_id, cycle_id, row["seq"], state_json)
    if not isinstance(row["signature"], str) or not hmac.compare_digest(row["signature"], expected):
        raise HardeningError("checkpoint authentication failed")
    rec = collab.recover_cycle(conn, tenant_id, cycle_id)
    rec["authenticated"] = True
    return rec


def reserve_budget(conn, tenant_id, cycle_id, amount_minor, idempotency_key):
    if isinstance(idempotency_key, str) and idempotency_key.startswith("dispatch:"):
        raise HardeningError("dispatch reservation namespace is controller-owned")
    try:
        out = _reserve_budget_in_tx(conn, tenant_id, cycle_id, amount_minor, idempotency_key)
    except Exception:
        conn.rollback()
        raise
    if not out["duplicate"]:
        conn.commit()
    return out


def _reserve_budget_in_tx(conn, tenant_id, cycle_id, amount_minor, idempotency_key):
    cyc = _require_cycle(conn, tenant_id, cycle_id)
    if isinstance(amount_minor, bool) or not isinstance(amount_minor, int) or amount_minor < 0:
        raise HardeningError("amount_minor must be non-negative integer")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip():
        raise HardeningError("budget idempotency key required")
    existing = conn.execute("SELECT * FROM collaboration_budget_reservations WHERE tenant_id=? AND idempotency_key=?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing:
        d = dict(existing); d["duplicate"] = True; return d
    if int(cyc["budget_minor"]) > 0:
        cur = conn.execute("UPDATE collaboration_cycles SET spent_minor=spent_minor+? WHERE tenant_id=? AND id=? AND spent_minor+?<=budget_minor",
                           (amount_minor, tenant_id, cycle_id, amount_minor))
    else:
        cur = conn.execute("UPDATE collaboration_cycles SET spent_minor=spent_minor+? WHERE tenant_id=? AND id=?",
                           (amount_minor, tenant_id, cycle_id))
    if cur.rowcount != 1:
        raise HardeningError("budget exceeded")
    rid = collab._id("bud"); now = _now()
    conn.execute("INSERT INTO collaboration_budget_reservations (id,tenant_id,cycle_id,amount_minor,status,idempotency_key,created_at) VALUES (?,?,?,?,?,?,?)",
                 (rid, tenant_id, cycle_id, amount_minor, "held", idempotency_key, now))
    collab._event(conn, tenant_id, cycle_id, "budget_reserved", {"reservation_id": rid, "amount_minor": amount_minor})
    d = dict(conn.execute("SELECT * FROM collaboration_budget_reservations WHERE id=?", (rid,)).fetchone()); d["duplicate"] = False; return d


def settle_budget(conn, tenant_id, reservation_id, *, status="settled", message_id=""):
    row = conn.execute("SELECT idempotency_key FROM collaboration_budget_reservations WHERE tenant_id=? AND id=?",
                       (tenant_id, reservation_id)).fetchone()
    if row is not None and row["idempotency_key"].startswith("dispatch:"):
        raise HardeningError("dispatch reservation settles only with fenced work outcome")
    out = _settle_budget_in_tx(conn, tenant_id, reservation_id, status=status, message_id=message_id)
    if out["changed"]:
        conn.commit()
    return out


def _settle_budget_in_tx(conn, tenant_id, reservation_id, *, status="settled", message_id=""):
    if status not in ("settled", "released"):
        raise HardeningError("invalid settlement status")
    row = conn.execute("SELECT * FROM collaboration_budget_reservations WHERE tenant_id=? AND id=?",
                       (tenant_id, reservation_id)).fetchone()
    if row is None:
        raise LookupError("budget reservation not found")
    if row["status"] != "held":
        d = dict(row); d["changed"] = False; return d
    conn.execute("UPDATE collaboration_budget_reservations SET status=?, settled_at=?, message_id=? WHERE tenant_id=? AND id=?",
                 (status, _now(), message_id, tenant_id, reservation_id))
    if status == "released" and row["amount_minor"]:
        conn.execute("UPDATE collaboration_cycles SET spent_minor=spent_minor-? WHERE tenant_id=? AND id=?",
                     (row["amount_minor"], tenant_id, row["cycle_id"]))
    collab._event(conn, tenant_id, row["cycle_id"], "budget_" + status,
                  {"reservation_id": reservation_id, "amount_minor": row["amount_minor"]})
    d = dict(conn.execute("SELECT * FROM collaboration_budget_reservations WHERE id=?", (reservation_id,)).fetchone())
    d["changed"] = True; return d


def register_worker(conn, tenant_id, worker_id, capabilities, *, token=None):
    worker_id = _actor(worker_id, "worker_id")
    if not isinstance(capabilities, list) or not capabilities or any(c not in ALLOWED_CAPABILITIES for c in capabilities):
        raise HardeningError("worker capabilities invalid or not allowlisted")
    existing = conn.execute("SELECT * FROM collaboration_workers WHERE tenant_id=? AND worker_id=?", (tenant_id, worker_id)).fetchone()
    if existing and existing["status"] == "active":
        raise HardeningError("worker already registered")
    raw_token = token or secrets.token_hex(24)
    token_hash = hashlib.sha256(raw_token.encode()).hexdigest(); now = _now()
    wid = collab._id("worker")
    if existing:
        conn.execute("UPDATE collaboration_workers SET token_hash=?,capabilities_json=?,status='active',updated_at=? WHERE id=?",
                     (token_hash, json.dumps(sorted(set(capabilities))), now, existing["id"]))
        wid = existing["id"]
    else:
        conn.execute("INSERT INTO collaboration_workers (id,tenant_id,worker_id,token_hash,capabilities_json,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                     (wid, tenant_id, worker_id, token_hash, json.dumps(sorted(set(capabilities))), "active", now, now))
    conn.commit()
    return {"id": wid, "worker_id": worker_id, "capabilities": sorted(set(capabilities)), "token": raw_token, "status": "active"}


def authenticate_worker(conn, tenant_id, worker_id, token):
    if not isinstance(token, str) or not token:
        raise HardeningError("worker token required")
    row = conn.execute("SELECT * FROM collaboration_workers WHERE tenant_id=? AND worker_id=?", (tenant_id, worker_id)).fetchone()
    if row is None or row["status"] != "active":
        raise HardeningError("worker not active")
    if not hmac.compare_digest(row["token_hash"], hashlib.sha256(token.encode()).hexdigest()):
        raise HardeningError("worker authentication failed")
    return {"id": row["id"], "worker_id": worker_id, "capabilities": json.loads(row["capabilities_json"]), "status": row["status"]}


def worker_heartbeat(conn, tenant_id, worker_id, token):
    authenticate_worker(conn, tenant_id, worker_id, token)
    now = _now()
    conn.execute("UPDATE collaboration_workers SET last_heartbeat_at=?, updated_at=? WHERE tenant_id=? AND worker_id=?",
                 (now, now, tenant_id, worker_id))
    conn.commit()
    return {"worker_id": worker_id, "last_heartbeat_at": now, "healthy": True}


def _require_active_worker(conn, tenant_id, worker_id):
    row = conn.execute("SELECT * FROM collaboration_workers WHERE tenant_id=? AND worker_id=?", (tenant_id, worker_id)).fetchone()
    if row is None or row["status"] != "active":
        raise HardeningError("worker not active")
    return row


def _lease_row(conn, tenant_id, lease_id):
    row = conn.execute("SELECT * FROM collaboration_leases WHERE tenant_id=? AND id=?", (tenant_id, lease_id)).fetchone()
    if row is None:
        raise LookupError("lease not found")
    return row


def acquire_lease(conn, tenant_id, cycle_id, work_item_id, worker_id, *, lease_seconds=60):
    owns_transaction = not conn.in_transaction
    if owns_transaction:
        conn.execute("BEGIN IMMEDIATE")
    try:
        out = _acquire_lease_in_tx(conn, tenant_id, cycle_id, work_item_id, worker_id, lease_seconds=lease_seconds)
        conn.commit()
        return out
    except Exception:
        if owns_transaction:
            conn.rollback()
        raise


def _acquire_lease_in_tx(conn, tenant_id, cycle_id, work_item_id, worker_id, *, lease_seconds=60):
    cyc = _require_cycle(conn, tenant_id, cycle_id)
    if cyc["status"] in ("emergency_stopped", "paused", "completed", "rejected", "failed"):
        raise HardeningError("cycle not dispatchable")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
        raise HardeningError("lease_seconds must be 5..3600")
    worker_id = _actor(worker_id, "worker_id")
    worker = _require_active_worker(conn, tenant_id, worker_id)
    wi = conn.execute("SELECT * FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND id=?",
                      (tenant_id, cycle_id, work_item_id)).fetchone()
    if wi is None:
        raise LookupError("work item not found")
    if wi["capability"] not in json.loads(worker["capabilities_json"]):
        raise HardeningError("worker capability not authorised")
    if wi["status"] != "queued":
        raise HardeningError("work item not queued")
    if conn.execute("SELECT id FROM collaboration_leases WHERE tenant_id=? AND work_item_id=? AND status='active'",
                    (tenant_id, work_item_id)).fetchone():
        raise HardeningError("work item already leased")
    expires = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lid = collab._id("lease"); tok = secrets.token_hex(16); now = _now()
    fence = conn.execute("SELECT COALESCE(MAX(fencing_token),0)+1 FROM collaboration_leases WHERE tenant_id=? AND work_item_id=?",
                         (tenant_id, work_item_id)).fetchone()[0]
    conn.execute("INSERT INTO collaboration_leases (id,tenant_id,cycle_id,work_item_id,worker_id,lease_token,status,expires_at,created_at,updated_at,fencing_token) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (lid, tenant_id, cycle_id, work_item_id, worker_id, tok, "active", expires, now, now, fence))
    conn.execute("UPDATE collaboration_work_items SET status='in_progress', assigned_agent_id=?, updated_at=? WHERE tenant_id=? AND id=?",
                 (worker_id, now, tenant_id, work_item_id))
    collab._event(conn, tenant_id, cycle_id, "work_lease_acquired", {"work_item_id": work_item_id, "worker_id": worker_id, "lease_id": lid, "fencing_token": fence})
    return {"lease_id": lid, "lease_token": tok, "fencing_token": fence, "work_item_id": work_item_id, "worker_id": worker_id, "expires_at": expires}


def release_lease(conn, tenant_id, lease_id, lease_token, *, status="released"):
    if status not in ("released", "revoked", "expired"):
        raise HardeningError("invalid lease close status")
    row = conn.execute("SELECT * FROM collaboration_leases WHERE tenant_id=? AND id=? AND lease_token=?",
                       (tenant_id, lease_id, lease_token)).fetchone()
    if row is None:
        raise HardeningError("lease token mismatch")
    if row["status"] != "active":
        return {"lease_id": lease_id, "status": row["status"], "changed": False}
    conn.execute("UPDATE collaboration_leases SET status=?, updated_at=? WHERE tenant_id=? AND id=?",
                 (status, _now(), tenant_id, lease_id))
    if status == "released":
        conn.execute("UPDATE collaboration_work_items SET status='queued', assigned_agent_id='', updated_at=? WHERE tenant_id=? AND id=?",
                     (_now(), tenant_id, row["work_item_id"]))
    collab._event(conn, tenant_id, row["cycle_id"], "work_lease_" + status,
                  {"lease_id": lease_id, "work_item_id": row["work_item_id"]})
    conn.commit()
    return {"lease_id": lease_id, "status": status, "changed": True}


def validate_lease(conn, tenant_id, lease_id, lease_token, fencing_token, *, worker_id=None):
    row = _lease_row(conn, tenant_id, lease_id)
    if row["status"] != "active":
        raise HardeningError("lease not active")
    if not hmac.compare_digest(row["lease_token"], str(lease_token or "")):
        raise HardeningError("lease token mismatch")
    if isinstance(fencing_token, bool) or not isinstance(fencing_token, int) or fencing_token != row["fencing_token"]:
        raise HardeningError("stale fencing token")
    if worker_id is not None and row["worker_id"] != worker_id:
        raise HardeningError("worker identity mismatch")
    if row["expires_at"] <= _now():
        raise HardeningError("lease expired")
    _require_active_worker(conn, tenant_id, row["worker_id"])
    cyc = _require_cycle(conn, tenant_id, row["cycle_id"])
    if cyc["status"] in ("emergency_stopped", "paused", "completed", "rejected", "failed"):
        raise HardeningError("cycle not dispatchable")
    return row


def renew_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id, *, lease_seconds=60):
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
        raise HardeningError("lease_seconds must be 5..3600")
    row = validate_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id=worker_id)
    expires = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    conn.execute("UPDATE collaboration_leases SET expires_at=?, updated_at=? WHERE tenant_id=? AND id=?", (expires, _now(), tenant_id, lease_id))
    conn.execute("UPDATE collaboration_workers SET last_heartbeat_at=?, updated_at=? WHERE tenant_id=? AND worker_id=?", (_now(), _now(), tenant_id, worker_id))
    collab._event(conn, tenant_id, row["cycle_id"], "work_lease_renewed", {"lease_id": lease_id, "fencing_token": fencing_token, "expires_at": expires})
    conn.commit()
    return {"lease_id": lease_id, "fencing_token": fencing_token, "expires_at": expires}


def _current_work_for_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id):
    row = validate_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id=worker_id)
    work = conn.execute("SELECT * FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND id=?",
                        (tenant_id, row["cycle_id"], row["work_item_id"])).fetchone()
    generations = conn.execute("SELECT MAX(fencing_token),SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) "
                               "FROM collaboration_leases WHERE tenant_id=? AND work_item_id=?",
                               (tenant_id, row["work_item_id"])).fetchone()
    worker = _require_active_worker(conn, tenant_id, worker_id)
    if (work is None or work["status"] != "in_progress" or work["assigned_agent_id"] != worker_id
            or work["capability"] not in json.loads(worker["capabilities_json"])
            or generations[0] != fencing_token or generations[1] != 1):
        raise HardeningError("work assignment or lease generation is no longer current")
    return row


def _dispatch_reservation(conn, tenant_id, row):
    """Resolve controller-owned budget from the exact lease dispatch receipt.

    Historical held reservations used a work/worker key without a generation;
    those cannot be inferred as this lease's budget and must be reconciled.
    """
    receipt = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND idempotency_key=?",
                           (tenant_id, "work_dispatched:" + row["id"])).fetchone()
    reservation = conn.execute("SELECT * FROM collaboration_budget_reservations WHERE tenant_id=? AND idempotency_key=?",
                               (tenant_id, "dispatch:" + row["id"])).fetchone()
    legacy = conn.execute("SELECT id,status FROM collaboration_budget_reservations WHERE tenant_id=? AND idempotency_key=?",
                          (tenant_id, "dispatch:" + row["work_item_id"] + ":" + row["worker_id"])).fetchone()
    if legacy is not None and legacy["status"] == "held":
        raise HardeningError("legacy dispatch reservation requires explicit reconciliation")
    if receipt is None:
        if reservation is not None:
            raise HardeningError("dispatch reservation lacks dispatch receipt")
        return None
    payload = json.loads(receipt["payload_json"])
    if (receipt["cycle_id"] != row["cycle_id"] or receipt["event_type"] != "work_dispatched"
            or payload.get("lease_id") != row["id"] or payload.get("work_item_id") != row["work_item_id"]
            or payload.get("worker_id") != row["worker_id"] or payload.get("fencing_token") != row["fencing_token"]):
        raise HardeningError("dispatch receipt does not bind current lease")
    if legacy is not None and "budget_reservation_id" not in payload:
        raise HardeningError("legacy dispatch reservation requires explicit reconciliation")
    expected = payload.get("budget_reservation_id")
    amount = payload.get("budget_amount", 0)
    if type(amount) is not int or amount < 0:
        raise HardeningError("dispatch amount invalid")
    if expected is None and amount == 0 and reservation is None:
        return None
    if (reservation is None or reservation["id"] != expected or reservation["cycle_id"] != row["cycle_id"]
            or reservation["amount_minor"] != amount or reservation["status"] != "held"):
        raise HardeningError("dispatch reservation does not bind current lease")
    return reservation


def _complete_work_in_tx(conn, tenant_id, row, evidence_digest):
    now = _now()
    cur = conn.execute("UPDATE collaboration_work_items SET status='completed', evidence_digest=?, updated_at=? "
                       "WHERE tenant_id=? AND cycle_id=? AND id=? AND status='in_progress' AND assigned_agent_id=?",
                       (str(evidence_digest)[:300], now, tenant_id, row["cycle_id"], row["work_item_id"], row["worker_id"]))
    if cur.rowcount != 1:
        raise HardeningError("work completion transition lost")
    cur = conn.execute("UPDATE collaboration_leases SET status='released', updated_at=? "
                       "WHERE tenant_id=? AND id=? AND status='active' AND fencing_token=? AND worker_id=?",
                       (now, tenant_id, row["id"], row["fencing_token"], row["worker_id"]))
    if cur.rowcount != 1:
        raise HardeningError("lease completion transition lost")
    collab._event(conn, tenant_id, row["cycle_id"], "work_completed",
                  {"lease_id": row["id"], "work_item_id": row["work_item_id"], "fencing_token": row["fencing_token"]})
    return {"work_item_id": row["work_item_id"], "status": "completed",
            "fencing_token": row["fencing_token"], "completed_at": now}


def complete_work(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id, evidence_digest="", *, evidence_reference=None):
    """Compatibility entrypoint; there is no state-only completion operation."""
    if not isinstance(evidence_reference, str) or not evidence_reference.strip():
        raise HardeningError("complete_work requires explicit evidence_reference")
    # Local import avoids a module-level controller/hardening dependency cycle.
    from . import collaboration_controller as controller
    out = controller.record_worker_completion(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id,
                                              evidence_digest, evidence_reference)
    return out["completion"]


def fail_work(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id, *, work_item_id, max_attempts, reservation_id=None):
    """Close only the current authorised lease generation after handler failure.

    Never let a late failure overwrite a newer work assignment or a terminal
    cancellation. The failure transition and its optional local reservation
    release are committed together under the SQLite write lock.
    """
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or not 1 <= max_attempts <= 10:
        raise HardeningError("max_attempts must be 1..10")
    if conn.in_transaction:
        raise HardeningError("failure cleanup requires its own transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        try:
            row = validate_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id=worker_id)
        except (HardeningError, LookupError):
            conn.rollback()
            return {"changed": False, "status": "stale_lease"}
        if row["work_item_id"] != work_item_id:
            conn.rollback()
            return {"changed": False, "status": "stale_work"}
        work = conn.execute("SELECT status,assigned_agent_id FROM collaboration_work_items "
                            "WHERE tenant_id=? AND cycle_id=? AND id=?",
                            (tenant_id, row["cycle_id"], row["work_item_id"])).fetchone()
        generations = conn.execute("SELECT COUNT(*),MAX(fencing_token),SUM(CASE WHEN status='active' THEN 1 ELSE 0 END) "
                                   "FROM collaboration_leases WHERE tenant_id=? AND work_item_id=?",
                                   (tenant_id, row["work_item_id"])).fetchone()
        if (work is None or work["status"] != "in_progress" or work["assigned_agent_id"] != worker_id
                or generations[1] != fencing_token or generations[2] != 1):
            conn.rollback()
            return {"changed": False, "status": "stale_work"}
        reservation = _dispatch_reservation(conn, tenant_id, row)
        if reservation_id is not None and (reservation is None or reservation["id"] != reservation_id):
            raise HardeningError("reservation does not belong to failed dispatch")
        blocked = generations[0] >= max_attempts
        work_status, lease_status = ("blocked", "revoked") if blocked else ("queued", "released")
        now = _now()
        cur = conn.execute("UPDATE collaboration_leases SET status=?,updated_at=? "
                           "WHERE tenant_id=? AND id=? AND status='active' AND fencing_token=? AND worker_id=?",
                           (lease_status, now, tenant_id, lease_id, fencing_token, worker_id))
        if cur.rowcount != 1:
            raise HardeningError("lease failure transition lost")
        cur = conn.execute("UPDATE collaboration_work_items SET status=?,assigned_agent_id='',updated_at=? "
                           "WHERE tenant_id=? AND cycle_id=? AND id=? AND status='in_progress' AND assigned_agent_id=?",
                           (work_status, now, tenant_id, row["cycle_id"], row["work_item_id"], worker_id))
        if cur.rowcount != 1:
            raise HardeningError("work failure transition lost")
        collab._event(conn, tenant_id, row["cycle_id"], "work_lease_" + lease_status,
                      {"lease_id": lease_id, "work_item_id": row["work_item_id"], "fencing_token": fencing_token})
        if reservation is not None:
            _settle_budget_in_tx(conn, tenant_id, reservation["id"], status="released")
        conn.commit()
        return {"changed": True, "status": work_status, "work_item_id": row["work_item_id"]}
    except Exception:
        conn.rollback()
        raise


def expire_leases(conn, tenant_id, cycle_id=None):
    now = _now()
    q = "SELECT * FROM collaboration_leases WHERE tenant_id=? AND status='active' AND expires_at<=?"
    args = [tenant_id, now]
    if cycle_id:
        q += " AND cycle_id=?"; args.append(cycle_id)
    rows = conn.execute(q, args).fetchall()
    expired = []
    for r in rows:
        conn.execute("UPDATE collaboration_leases SET status='expired', updated_at=? WHERE id=?", (now, r["id"]))
        conn.execute("UPDATE collaboration_work_items SET status='queued', assigned_agent_id='', updated_at=? WHERE tenant_id=? AND id=? AND status='in_progress'",
                     (now, tenant_id, r["work_item_id"]))
        collab._event(conn, tenant_id, r["cycle_id"], "work_lease_expired", {"lease_id": r["id"], "work_item_id": r["work_item_id"], "fencing_token": r["fencing_token"]})
        expired.append(r["id"])
    conn.commit()
    return {"expired": len(expired), "lease_ids": expired}


def revoke_worker(conn, tenant_id, worker_id):
    row = _require_active_worker(conn, tenant_id, worker_id)
    now = _now()
    conn.execute("UPDATE collaboration_workers SET status='revoked', updated_at=? WHERE tenant_id=? AND worker_id=?", (now, tenant_id, worker_id))
    cur = conn.execute("UPDATE collaboration_leases SET status='revoked', updated_at=? WHERE tenant_id=? AND worker_id=? AND status='active'", (now, tenant_id, worker_id))
    conn.commit()
    return {"worker_id": worker_id, "status": "revoked", "revoked_leases": cur.rowcount}


def settle_budget_for_lease(conn, tenant_id, reservation_id, lease_id, lease_token, fencing_token, worker_id, *, status="settled"):
    validate_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id=worker_id)
    return settle_budget(conn, tenant_id, reservation_id, status=status)


def effective_emergency_stop(conn, tenant_id, cycle_id, *, actor="", reason=""):
    cyc = _require_cycle(conn, tenant_id, cycle_id)
    if cyc["status"] in ("completed", "rejected"):
        raise HardeningError("cannot emergency-stop completed/rejected cycle")
    now = _now()
    collab._set_cycle(conn, tenant_id, cycle_id, status="emergency_stopped", current_stage="emergency_stop")
    m = conn.execute("UPDATE collaboration_messages SET status='failed', execution_status='cancelled' WHERE tenant_id=? AND cycle_id=? AND status IN ('queued','delivered','acknowledged')", (tenant_id, cycle_id))
    w = conn.execute("UPDATE collaboration_work_items SET status='cancelled', updated_at=? WHERE tenant_id=? AND cycle_id=? AND status IN ('queued','in_progress')", (now, tenant_id, cycle_id))
    l = conn.execute("UPDATE collaboration_leases SET status='revoked', updated_at=? WHERE tenant_id=? AND cycle_id=? AND status='active'", (now, tenant_id, cycle_id))
    collab._event(conn, tenant_id, cycle_id, "emergency_stop", {
        "actor": actor, "reason": (reason or "")[:500], "cancelled_messages": m.rowcount,
        "cancelled_work": w.rowcount, "revoked_leases": l.rowcount})
    conn.commit()
    out = collab.get_cycle(conn, tenant_id, cycle_id)
    out["effective_cancellation"] = {"cancelled_messages": m.rowcount, "cancelled_work": w.rowcount, "revoked_leases": l.rowcount}
    return out
