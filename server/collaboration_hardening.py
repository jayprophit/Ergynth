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
        conn.rollback(); raise HardeningError("budget exceeded")
    rid = collab._id("bud"); now = _now()
    conn.execute("INSERT INTO collaboration_budget_reservations (id,tenant_id,cycle_id,amount_minor,status,idempotency_key,created_at) VALUES (?,?,?,?,?,?,?)",
                 (rid, tenant_id, cycle_id, amount_minor, "held", idempotency_key, now))
    collab._event(conn, tenant_id, cycle_id, "budget_reserved", {"reservation_id": rid, "amount_minor": amount_minor})
    conn.commit()
    d = dict(conn.execute("SELECT * FROM collaboration_budget_reservations WHERE id=?", (rid,)).fetchone()); d["duplicate"] = False; return d


def settle_budget(conn, tenant_id, reservation_id, *, status="settled", message_id=""):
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
    conn.commit()
    d = dict(conn.execute("SELECT * FROM collaboration_budget_reservations WHERE id=?", (reservation_id,)).fetchone())
    d["changed"] = True; return d


def acquire_lease(conn, tenant_id, cycle_id, work_item_id, worker_id, *, lease_seconds=60):
    cyc = _require_cycle(conn, tenant_id, cycle_id)
    if cyc["status"] in ("emergency_stopped", "paused", "completed", "rejected", "failed"):
        raise HardeningError("cycle not dispatchable")
    if isinstance(lease_seconds, bool) or not isinstance(lease_seconds, int) or not 5 <= lease_seconds <= 3600:
        raise HardeningError("lease_seconds must be 5..3600")
    worker_id = _actor(worker_id, "worker_id")
    wi = conn.execute("SELECT * FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND id=?",
                      (tenant_id, cycle_id, work_item_id)).fetchone()
    if wi is None:
        raise LookupError("work item not found")
    if wi["status"] != "queued":
        raise HardeningError("work item not queued")
    if conn.execute("SELECT id FROM collaboration_leases WHERE tenant_id=? AND work_item_id=? AND status='active'",
                    (tenant_id, work_item_id)).fetchone():
        raise HardeningError("work item already leased")
    expires = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=lease_seconds)).strftime("%Y-%m-%dT%H:%M:%SZ")
    lid = collab._id("lease"); tok = secrets.token_hex(16); now = _now()
    conn.execute("INSERT INTO collaboration_leases (id,tenant_id,cycle_id,work_item_id,worker_id,lease_token,status,expires_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (lid, tenant_id, cycle_id, work_item_id, worker_id, tok, "active", expires, now, now))
    conn.execute("UPDATE collaboration_work_items SET status='in_progress', assigned_agent_id=?, updated_at=? WHERE tenant_id=? AND id=?",
                 (worker_id, now, tenant_id, work_item_id))
    collab._event(conn, tenant_id, cycle_id, "work_lease_acquired", {"work_item_id": work_item_id, "worker_id": worker_id, "lease_id": lid})
    conn.commit()
    return {"lease_id": lid, "lease_token": tok, "work_item_id": work_item_id, "worker_id": worker_id, "expires_at": expires}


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
