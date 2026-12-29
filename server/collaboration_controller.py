"""Durable autonomous collaboration controller (Stage 124D foundation).

Reuses ai_collaboration, collaboration_hardening, worker leases/fencing,
authenticated checkpoints and budget reservations. Does not create a second task
authority; all state is in the collaboration tables plus a transactional outbox.
"""
from __future__ import annotations
import json, secrets, time
from . import ai_collaboration as collab, collaboration_hardening as hard

OUTCOMES = {
    "ACCEPTED", "CHANGES_REQUIRED", "REJECTED", "INSUFFICIENT_EVIDENCE",
    "BLOCKED_CREDENTIAL", "BLOCKED_PROVIDER", "RATE_LIMITED", "INVALID_RESPONSE",
    "EXECUTION_UNAVAILABLE", "TIMED_OUT", "CANCELLED",
}
DECISION_OUTCOMES = {"ACCEPTED": "approve", "CHANGES_REQUIRED": "revise",
                     "REJECTED": "reject", "INSUFFICIENT_EVIDENCE": "revise"}
BLOCKED_OUTCOMES = {"BLOCKED_CREDENTIAL", "BLOCKED_PROVIDER", "RATE_LIMITED",
                    "EXECUTION_UNAVAILABLE", "TIMED_OUT", "CANCELLED"}
ALLOWED_TRANSITIONS = {
    "planned": {"running", "paused", "emergency_stopped"},
    "running": {"review_requested", "executing", "paused", "failed", "emergency_stopped"},
    "review_requested": {"review_received", "paused", "failed", "emergency_stopped"},
    "review_received": {"executing", "completed", "rejected", "paused", "failed", "emergency_stopped"},
    "executing": {"review_requested", "completed", "paused", "failed", "emergency_stopped"},
    "paused": {"running", "emergency_stopped"},
    "failed": {"running", "emergency_stopped"},
    "completed": set(), "rejected": set(), "emergency_stopped": {"running"},
}


class ControllerError(collab.CollaborationError):
    pass


def _now(delta=0):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + delta))


def _cycle(conn, tenant_id, cycle_id):
    return collab._require_cycle(conn, tenant_id, cycle_id)


def enqueue_outbox(conn, tenant_id, cycle_id, event_type, payload, idempotency_key):
    out = _enqueue_outbox_in_tx(conn, tenant_id, cycle_id, event_type, payload, idempotency_key)
    if not out["duplicate"]:
        conn.commit()
    return out


def _enqueue_outbox_in_tx(conn, tenant_id, cycle_id, event_type, payload, idempotency_key):
    _cycle(conn, tenant_id, cycle_id)
    if not isinstance(event_type, str) or not event_type.strip(): raise ControllerError("event_type required")
    if not isinstance(idempotency_key, str) or not idempotency_key.strip(): raise ControllerError("idempotency key required")
    existing = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND idempotency_key=?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing:
        d = dict(existing); d["duplicate"] = True; return d
    oid = "outbox_" + secrets.token_hex(12); now = _now()
    conn.execute("INSERT INTO collaboration_outbox (id,tenant_id,cycle_id,event_type,payload_json,idempotency_key,status,attempts,available_at,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (oid, tenant_id, cycle_id, event_type, json.dumps(payload or {}, sort_keys=True), idempotency_key, "pending", 0, now, now, now))
    collab._event(conn, tenant_id, cycle_id, "outbox_enqueued", {"outbox_id": oid, "event_type": event_type, "idempotency_key": idempotency_key})
    d = dict(conn.execute("SELECT * FROM collaboration_outbox WHERE id=?", (oid,)).fetchone()); d["duplicate"] = False; return d


def dispatch_outbox(conn, tenant_id, cycle_id, *, limit=10, event_type=None):
    _cycle(conn, tenant_id, cycle_id)
    now = _now()
    if event_type:
        rows = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND cycle_id=? AND status='pending' AND event_type=? AND available_at<=? ORDER BY created_at,id LIMIT ?",
                            (tenant_id, cycle_id, event_type, now, max(1, min(int(limit), 100)))).fetchall()
    else:
        rows = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND cycle_id=? AND status='pending' AND available_at<=? ORDER BY created_at,id LIMIT ?",
                            (tenant_id, cycle_id, now, max(1, min(int(limit), 100)))).fetchall()
    out = []
    for r in rows:
        cur = conn.execute("UPDATE collaboration_outbox SET status='dispatched', attempts=attempts+1, updated_at=? WHERE id=? AND status='pending'", (now, r["id"]))
        if cur.rowcount != 1:
            continue
        d = dict(r); d["status"] = "dispatched"; d["attempts"] = int(d["attempts"]) + 1; d["payload"] = json.loads(d["payload_json"]); out.append(d)
    if out:
        collab._event(conn, tenant_id, cycle_id, "outbox_dispatched", {"count": len(out), "ids": [x["id"] for x in out]})
    conn.commit()
    return out


def acknowledge_outbox(conn, tenant_id, outbox_id, *, status="acknowledged", retry_seconds=0):
    if status not in ("acknowledged", "dead", "pending"):
        raise ControllerError("invalid outbox acknowledgement")
    row = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND id=?", (tenant_id, outbox_id)).fetchone()
    if row is None:
        raise LookupError("outbox event not found")
    if row["status"] == "acknowledged":
        return {"id": outbox_id, "status": "acknowledged", "changed": False}
    conn.execute("UPDATE collaboration_outbox SET status=?, available_at=?, updated_at=? WHERE tenant_id=? AND id=?",
                 (status, _now(retry_seconds), _now(), tenant_id, outbox_id))
    collab._event(conn, tenant_id, row["cycle_id"], "outbox_" + status, {"outbox_id": outbox_id, "attempts": row["attempts"]})
    conn.commit()
    return {"id": outbox_id, "status": status, "changed": True}


def transition(conn, tenant_id, cycle_id, to_status, *, stage=None, allowed_from=None):
    cyc = _cycle(conn, tenant_id, cycle_id)
    current = cyc["status"]
    allowed = ALLOWED_TRANSITIONS.get(current, set())
    if allowed_from is not None and current not in set(allowed_from):
        raise ControllerError("transition source not allowed")
    if to_status not in allowed:
        raise ControllerError("invalid transition %s -> %s" % (current, to_status))
    collab._set_cycle(conn, tenant_id, cycle_id, status=to_status, **({"current_stage": stage} if stage else {}))
    collab._event(conn, tenant_id, cycle_id, "state_transition", {"from": current, "to": to_status, "stage": stage or cyc["current_stage"]})
    conn.commit()
    return collab.get_cycle(conn, tenant_id, cycle_id)


def start(conn, tenant_id, cycle_id):
    started = transition(conn, tenant_id, cycle_id, "running", stage="discover")
    chk = hard.authenticated_checkpoint(conn, tenant_id, cycle_id, note="controller_start")
    enqueue_outbox(conn, tenant_id, cycle_id, "cycle_started", {"cycle_id": cycle_id, "checkpoint_seq": chk["seq"]}, "cycle_started:" + cycle_id)
    return {"cycle": started, "checkpoint": chk}


def dispatch_work(conn, tenant_id, cycle_id, worker_id, *, lease_seconds=60, budget_amount=0, work_item_id=None):
    owned = not conn.in_transaction
    if owned:
        conn.execute("BEGIN IMMEDIATE")
    conn.execute("SAVEPOINT collaboration_dispatch")
    try:
        out = _dispatch_work_in_tx(conn, tenant_id, cycle_id, worker_id, lease_seconds=lease_seconds,
                                   budget_amount=budget_amount, work_item_id=work_item_id)
    except Exception:
        conn.execute("ROLLBACK TO SAVEPOINT collaboration_dispatch")
        conn.execute("RELEASE SAVEPOINT collaboration_dispatch")
        if owned:
            conn.rollback()
        raise
    conn.execute("RELEASE SAVEPOINT collaboration_dispatch")
    if owned or out.get("dispatched"):
        try:
            conn.commit()
        except Exception:
            conn.rollback()
            raise
    return out


def _dispatch_work_in_tx(conn, tenant_id, cycle_id, worker_id, *, lease_seconds, budget_amount, work_item_id):
    cyc = _cycle(conn, tenant_id, cycle_id)
    if cyc["status"] != "running":
        # executing is allowed for additional queued items; planned/paused/terminal rejected
        if cyc["status"] != "executing":
            raise ControllerError("cycle not dispatchable")
    worker = hard._require_active_worker(conn, tenant_id, worker_id)
    capabilities = json.loads(worker["capabilities_json"])
    if not capabilities:
        return {"dispatched": False, "reason": "no_eligible_work"}
    sql = ("SELECT * FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status='queued'"
           " AND capability IN (" + ",".join("?" for _ in capabilities) + ")")
    params = [tenant_id, cycle_id, *capabilities]
    if work_item_id is not None:
        sql += " AND id=?"
        params.append(work_item_id)
    row = conn.execute(sql + " ORDER BY created_at,id LIMIT 1", params).fetchone()
    if row is None:
        return {"dispatched": False, "reason": "selected_work_unavailable" if work_item_id is not None else "no_queued_work"}
    if isinstance(budget_amount, bool) or not isinstance(budget_amount, int) or budget_amount < 0:
        raise ControllerError("budget_amount must be a non-negative integer")
    lease = hard._acquire_lease_in_tx(conn, tenant_id, cycle_id, row["id"], worker_id, lease_seconds=lease_seconds)
    reservation = None
    if budget_amount:
        reservation = hard._reserve_budget_in_tx(conn, tenant_id, cycle_id, budget_amount,
                                                 "dispatch:" + lease["lease_id"])
        if reservation["duplicate"]:
            raise ControllerError("dispatch reservation already exists")
    receipt = _enqueue_outbox_in_tx(conn, tenant_id, cycle_id, "work_dispatched",
                   {"work_item_id": row["id"], "lease_id": lease["lease_id"], "fencing_token": lease["fencing_token"],
                    "worker_id": worker_id, "budget_reservation_id": reservation["id"] if reservation else None,
                    "budget_amount": budget_amount}, "work_dispatched:" + lease["lease_id"])
    if receipt["duplicate"]:
        raise ControllerError("dispatch receipt already exists")
    return {"dispatched": True, "work_item_id": row["id"], "lease": lease, "budget_reservation": reservation}


def record_worker_completion(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id,
                             evidence_digest, evidence_reference, *, expected_cycle_id=None, expected_work_item_id=None):
    """Commit current lease outcome, evidence, review request and budget together."""
    if conn.in_transaction:
        raise ControllerError("completion requires its own transaction")
    collab._safe_text(evidence_digest, "evidence_digest", 300)
    collab._safe_text(evidence_reference, "evidence_reference", 1000)
    conn.execute("BEGIN IMMEDIATE")
    try:
        row = hard._current_work_for_lease(conn, tenant_id, lease_id, lease_token, fencing_token, worker_id)
        if ((expected_cycle_id is not None and row["cycle_id"] != expected_cycle_id)
                or (expected_work_item_id is not None and row["work_item_id"] != expected_work_item_id)):
            raise hard.HardeningError("completion does not bind requested cycle/work")
        reservation = hard._dispatch_reservation(conn, tenant_id, row)
        done = hard._complete_work_in_tx(conn, tenant_id, row, evidence_digest)
        ev = collab._record_evidence_in_tx(conn, tenant_id, row["cycle_id"], kind="worker_result",
                                         reference=evidence_reference, digest=evidence_digest, verified=False, message_id="")
        outbox = _enqueue_outbox_in_tx(conn, tenant_id, row["cycle_id"], "review_requested",
                         {"work_item_id": row["work_item_id"], "evidence_id": ev["id"],
                          "fencing_token": fencing_token, "lease_id": lease_id},
                         "review_requested:" + row["work_item_id"])
        if outbox["duplicate"]:
            raise ControllerError("review request already exists for active work")
        settled = None
        if reservation is not None:
            settled = hard._settle_budget_in_tx(conn, tenant_id, reservation["id"], status="settled")
            if not settled["changed"]:
                raise hard.HardeningError("dispatch reservation settlement lost")
        conn.commit()
        return {"completion": done, "evidence": ev, "budget_reservation": settled}
    except Exception:
        conn.rollback()
        raise


def record_review_outcome(conn, tenant_id, cycle_id, *, outcome, payload, parent_message_id="", provider_id="",
                          model_id="", reviewer_id="", review_id=None):
    _cycle(conn, tenant_id, cycle_id)
    if outcome not in OUTCOMES:
        raise ControllerError("unsupported review outcome")
    if not isinstance(payload, dict):
        raise ControllerError("payload must be an object")
    rid = review_id or ("review_" + secrets.token_hex(10)); now = _now()
    conn.execute("INSERT INTO collaboration_review_outcomes (id,tenant_id,cycle_id,parent_message_id,outcome,payload_json,provider_id,model_id,reviewer_id,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (rid, tenant_id, cycle_id, parent_message_id, outcome, json.dumps(payload, sort_keys=True), provider_id, model_id, reviewer_id, now))
    collab._event(conn, tenant_id, cycle_id, "review_outcome_recorded",
                  {"review_id": rid, "outcome": outcome, "provider_id": provider_id, "model_id": model_id})
    conn.commit()
    if outcome in DECISION_OUTCOMES:
        content = payload.get("content")
        if not isinstance(content, str):
            raise ControllerError("review outcome requires structured content")
        hard.validate_instruction(content)
        res = collab.record_review_response(conn, tenant_id, cycle_id, parent_message_id=parent_message_id,
            content=content, provider_id=provider_id, model_id=model_id, sender_id=reviewer_id or None,
            idempotency_key="outcome-response:" + rid)
        enqueue_outbox(conn, tenant_id, cycle_id, "review_processed", {"review_id": rid, "outcome": outcome, "cycle_status": res["cycle_status"]},
                       "review_processed:" + rid)
        return {"review_id": rid, "outcome": outcome, "response": res}
    if outcome in BLOCKED_OUTCOMES:
        cyc = _cycle(conn, tenant_id, cycle_id)
        if cyc["status"] not in ("completed", "rejected", "emergency_stopped"):
            collab._set_cycle(conn, tenant_id, cycle_id, status="paused", current_stage="blocked_" + outcome.lower())
            conn.commit()
        enqueue_outbox(conn, tenant_id, cycle_id, "review_blocked", {"review_id": rid, "outcome": outcome}, "review_blocked:" + rid)
        return {"review_id": rid, "outcome": outcome, "paused": True}
    # INVALID_RESPONSE
    cyc = _cycle(conn, tenant_id, cycle_id)
    if cyc["status"] not in ("emergency_stopped", "completed", "rejected"):
        collab._set_cycle(conn, tenant_id, cycle_id, status="failed", current_stage="invalid_response")
        conn.commit()
    enqueue_outbox(conn, tenant_id, cycle_id, "review_failed", {"review_id": rid, "outcome": outcome}, "review_failed:" + rid)
    return {"review_id": rid, "outcome": outcome, "failed": True}


def recover(conn, tenant_id, cycle_id):
    _cycle(conn, tenant_id, cycle_id)
    expired = hard.expire_leases(conn, tenant_id, cycle_id)
    rec = hard.recover_authenticated(conn, tenant_id, cycle_id)
    enqueue_outbox(conn, tenant_id, cycle_id, "cycle_recovered", {"expired_leases": expired["expired"]},
                   "recovered:" + cycle_id + ":" + str(rec.get("seq", 0)))
    collab._event(conn, tenant_id, cycle_id, "controller_recovered", {"expired_leases": expired["expired"], "checkpoint_seq": rec.get("seq")})
    conn.commit()
    return {"recovery": rec, "expired_leases": expired}


def pending_outbox(conn, tenant_id, cycle_id):
    _cycle(conn, tenant_id, cycle_id)
    rows = conn.execute("SELECT * FROM collaboration_outbox WHERE tenant_id=? AND cycle_id=? AND status IN ('pending','dispatched','dead') ORDER BY created_at,id",
                        (tenant_id, cycle_id)).fetchall()
    out = []
    for r in rows:
        d = dict(r); d["payload"] = json.loads(d.pop("payload_json")); out.append(d)
    return out
