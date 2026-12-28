"""Signed independent-verification receipt validation and controller acceptance (Stage 133)."""
from __future__ import annotations
import datetime, hashlib, hmac, json, secrets, time
from . import ai_collaboration as collab, collaboration_controller as ctrl

REQUIRED = ("schema", "receipt_id", "repository", "tenant_id", "cycle_id", "work_item_id",
            "candidate_commit", "git_tree", "source_manifest_digest", "test_suite_digest",
            "acceptance_criteria_digest", "original_execution_id", "evidence_manifest_digest",
            "independent_execution_id", "verification_policy_revision", "verifier_id", "issuer_id",
            "outcome", "issued_at", "nonce")
OUTCOMES = {"passed", "failed", "blocked"}
BINDINGS = ("repository", "tenant_id", "cycle_id", "work_item_id", "candidate_commit", "git_tree",
            "source_manifest_digest", "test_suite_digest", "acceptance_criteria_digest",
            "original_execution_id", "evidence_manifest_digest", "verification_policy_revision")
MAX_LIFETIME = 86400
CLOCK_SKEW = 300


def _parse_ts(value):
    if not isinstance(value, str) or not value.strip(): raise VerificationError("timestamp required")
    try:
        dt = datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if dt.tzinfo is None: raise ValueError()
        return dt.astimezone(datetime.timezone.utc)
    except Exception:
        raise VerificationError("invalid timestamp")


class VerificationError(collab.CollaborationError):
    pass


def canonical_payload(receipt):
    return json.dumps({k: v for k, v in receipt.items() if k != "signature"}, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign_payload(secret, payload: bytes):
    if isinstance(secret, str): secret = secret.encode()
    if not isinstance(secret, (bytes, bytearray)) or len(secret) < 16:
        raise VerificationError("verifier signing secret unavailable or too weak")
    return "hmac-sha256:" + hmac.new(bytes(secret), payload, hashlib.sha256).hexdigest()


def issue_receipt(secret, *, repository, tenant_id, cycle_id, work_item_id, candidate_commit, git_tree,
                  source_manifest_digest, test_suite_digest, acceptance_criteria_digest,
                  original_execution_id, evidence_manifest_digest, independent_execution_id,
                  verification_policy_revision, verifier_id, issuer_id, outcome, expires_at=""):
    if outcome not in OUTCOMES: raise VerificationError("invalid outcome")
    if not expires_at:
        expires_at = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(seconds=3600)).strftime("%Y-%m-%dT%H:%M:%SZ")
    receipt = {"schema": "ergynth.verification-receipt/v1", "receipt_id": "vr_" + secrets.token_hex(12),
               "repository": repository, "tenant_id": tenant_id, "cycle_id": cycle_id, "work_item_id": work_item_id,
               "candidate_commit": candidate_commit, "git_tree": git_tree,
               "source_manifest_digest": source_manifest_digest, "test_suite_digest": test_suite_digest,
               "acceptance_criteria_digest": acceptance_criteria_digest,
               "original_execution_id": original_execution_id, "evidence_manifest_digest": evidence_manifest_digest,
               "independent_execution_id": independent_execution_id,
               "verification_policy_revision": verification_policy_revision,
               "verifier_id": verifier_id, "issuer_id": issuer_id, "outcome": outcome,
               "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "expires_at": expires_at,
               "nonce": secrets.token_hex(12)}
    receipt["signature"] = sign_payload(secret, canonical_payload(receipt))
    return receipt


def verify_receipt(receipt, secret, *, expected, trusted_issuers, trusted_verifiers, now_iso=None):
    if not isinstance(receipt, dict): raise VerificationError("receipt must be object")
    for k in REQUIRED:
        if k not in receipt: raise VerificationError("receipt missing " + k)
    if receipt.get("schema") != "ergynth.verification-receipt/v1": raise VerificationError("unsupported schema")
    if receipt.get("outcome") != "passed": raise VerificationError("verification outcome not passed")
    if not isinstance(expected, dict): raise VerificationError("authoritative expected state required")
    for k in BINDINGS:
        if not isinstance(expected.get(k), str) or not expected.get(k).strip():
            raise VerificationError("missing mandatory expected binding: " + k)
        if not isinstance(receipt.get(k), str) or not receipt.get(k).strip():
            raise VerificationError("missing mandatory receipt binding: " + k)
    if not isinstance(expected.get("producer_id"), str) or not expected.get("producer_id"):
        raise VerificationError("missing evidence producer identity")
    if not isinstance(receipt.get("signature"), str): raise VerificationError("missing signature")
    expected_sig = sign_payload(secret, canonical_payload(receipt))
    if not hmac.compare_digest(receipt["signature"], expected_sig): raise VerificationError("invalid receipt signature")
    if receipt["issuer_id"] not in set(trusted_issuers or []): raise VerificationError("untrusted issuer")
    if receipt["verifier_id"] not in set(trusted_verifiers or []): raise VerificationError("untrusted verifier")
    if receipt["verifier_id"] == expected.get("producer_id") or receipt["issuer_id"] == expected.get("producer_id"):
        raise VerificationError("self verification rejected")
    if receipt["verifier_id"] == receipt["issuer_id"]:
        raise VerificationError("verifier and issuer must be separate authorities")
    if receipt["original_execution_id"] == receipt["independent_execution_id"]:
        raise VerificationError("independent execution must be distinct")
    import re as _re
    for k in ("candidate_commit", "git_tree"):
        if not _re.fullmatch(r"[0-9a-f]{64}", str(receipt.get(k, ""))):
            raise VerificationError("malformed commit/tree identity: " + k)
    for k in ("source_manifest_digest", "test_suite_digest", "acceptance_criteria_digest", "evidence_manifest_digest"):
        if not _re.fullmatch(r"sha256:[0-9a-f]{64}", str(receipt.get(k, ""))):
            raise VerificationError("malformed digest binding: " + k)
    for k in ("original_execution_id", "independent_execution_id", "verification_policy_revision", "receipt_id"):
        if not _re.fullmatch(r"[A-Za-z0-9_.:/@\-]{1,200}", str(receipt.get(k, ""))):
            raise VerificationError("malformed identity field: " + k)
    if not _re.fullmatch(r"[0-9a-f]{16,128}", str(receipt.get("nonce", ""))):
        raise VerificationError("malformed nonce")
    for k in BINDINGS:
        if receipt.get(k) != expected.get(k):
            raise VerificationError("receipt binding mismatch: " + k)
    now = _parse_ts(now_iso) if now_iso else datetime.datetime.now(datetime.timezone.utc)
    issued = _parse_ts(receipt.get("issued_at"))
    expires = _parse_ts(receipt.get("expires_at"))
    if issued > now + datetime.timedelta(seconds=CLOCK_SKEW): raise VerificationError("future-dated receipt")
    if now > expires + datetime.timedelta(seconds=CLOCK_SKEW): raise VerificationError("receipt expired")
    if expires <= issued or (expires - issued).total_seconds() > MAX_LIFETIME:
        raise VerificationError("receipt lifetime invalid")
    return receipt


def accept_cycle_with_receipt(conn, tenant_id, cycle_id, receipt, secret, *, expected, trusted_issuers,
                              trusted_verifiers, actor="controller"):
    cyc = collab.get_cycle(conn, tenant_id, cycle_id)
    if cyc["acceptance_status"] == "independently_verified":
        raise VerificationError("cycle already accepted")
    if cyc["status"] in ("emergency_stopped", "rejected", "failed", "paused"):
        raise VerificationError("cycle not acceptable in current state")
    outcome = conn.execute("SELECT outcome FROM collaboration_review_outcomes WHERE tenant_id=? AND cycle_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                           (tenant_id, cycle_id)).fetchone()
    if outcome is None or outcome["outcome"] != "ACCEPTED":
        raise VerificationError("genuine reviewer ACCEPTED outcome required")
    if not isinstance(expected, dict): raise VerificationError("authoritative state required")
    exp = dict(expected); exp.update({"tenant_id": tenant_id, "cycle_id": cycle_id})
    verify_receipt(receipt, secret, expected=exp, trusted_issuers=trusted_issuers, trusted_verifiers=trusted_verifiers)
    payload_digest = "sha256:" + hashlib.sha256(canonical_payload(receipt)).hexdigest()
    if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE tenant_id=? AND payload_digest=? AND accepted_at!=''",
                    (tenant_id, payload_digest)).fetchone():
        raise VerificationError("receipt replay rejected")
    if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE receipt_id=?", (receipt["receipt_id"],)).fetchone():
        raise VerificationError("receipt id replay rejected")
    # Mandatory work and evidence gates.
    bad = conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status!='completed'", (tenant_id, cycle_id)).fetchone()[0]
    if bad: raise VerificationError("unfinished work items remain")
    done = conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status='completed'", (tenant_id, cycle_id)).fetchone()[0]
    if done < 1: raise VerificationError("no completed work item evidence")
    if conn.execute("SELECT COUNT(*) FROM collaboration_evidence WHERE tenant_id=? AND cycle_id=?", (tenant_id, cycle_id)).fetchone()[0] < 1:
        raise VerificationError("persisted evidence required")
    # Bind latest review to provider/model identity and no unresolved later blocks.
    rev = conn.execute("SELECT provider_id,model_id FROM collaboration_review_outcomes WHERE tenant_id=? AND cycle_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (tenant_id, cycle_id)).fetchone()
    if rev is None or not (rev["provider_id"] or "").strip() or not (rev["model_id"] or "").strip():
        raise VerificationError("review provider/model identity required")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    cur = conn.execute("UPDATE collaboration_cycles SET status='completed', current_stage='completed', acceptance_status='independently_verified', updated_at=? "
                       "WHERE tenant_id=? AND id=? AND acceptance_status!='independently_verified' AND status NOT IN ('emergency_stopped','rejected','failed','paused')",
                       (now, tenant_id, cycle_id))
    if cur.rowcount != 1:
        conn.rollback(); raise VerificationError("duplicate or invalid acceptance transition")
    if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE tenant_id=? AND issuer_id=? AND nonce=?",
                    (tenant_id, receipt["issuer_id"], receipt["nonce"])).fetchone():
        raise VerificationError("receipt nonce replay rejected")
    conn.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (receipt["receipt_id"], tenant_id, cycle_id, receipt.get("work_item_id", ""), receipt["verifier_id"],
                  receipt["issuer_id"], receipt["outcome"], json.dumps(receipt, sort_keys=True), payload_digest,
                  receipt["signature"], receipt["issued_at"], receipt.get("expires_at", ""), now, receipt["nonce"]))
    collab._event(conn, tenant_id, cycle_id, "independent_acceptance", {"receipt_id": receipt["receipt_id"],
                  "verifier_id": receipt["verifier_id"], "issuer_id": receipt["issuer_id"], "actor": actor,
                  "payload_digest": payload_digest})
    conn.commit()
    return {"accepted": True, "receipt_id": receipt["receipt_id"], "cycle": collab.get_cycle(conn, tenant_id, cycle_id),
            "payload_digest": payload_digest}


def accept_cycle_with_receipt(conn, tenant_id, cycle_id, receipt, secret, *, expected, trusted_issuers,
                              trusted_verifiers, actor="controller"):
    """Atomic production acceptance: BEGIN IMMEDIATE, full validation, rollback on any failure."""
    if conn.in_transaction:
        raise VerificationError("acceptance requires a clean transaction boundary")
    conn.execute("BEGIN IMMEDIATE")
    try:
        cyc = collab.get_cycle(conn, tenant_id, cycle_id)
        if cyc["acceptance_status"] == "independently_verified":
            raise VerificationError("cycle already accepted")
        if cyc["status"] in ("emergency_stopped", "rejected", "failed", "paused"):
            raise VerificationError("cycle not acceptable in current state")
        outcome = conn.execute("SELECT * FROM collaboration_review_outcomes WHERE tenant_id=? AND cycle_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1",
                               (tenant_id, cycle_id)).fetchone()
        if outcome is None or outcome["outcome"] != "ACCEPTED":
            raise VerificationError("genuine reviewer ACCEPTED outcome required")
        if not (outcome["provider_id"] or "").strip() or not (outcome["model_id"] or "").strip() or not (outcome["reviewer_id"] or "").strip():
            raise VerificationError("review provider/model/reviewer identity required")
        # Genuine inference evidence: corresponding review response message must carry provider/model and processed/accepted status.
        msgs = collab.list_messages(conn, tenant_id, cycle_id, limit=1000)
        review_msgs = [m for m in msgs if m.get("role") == "review_response" and m.get("status") == "processed"
                       and m.get("provider_id") == outcome["provider_id"] and m.get("model_id") == outcome["model_id"]]
        if not review_msgs:
            raise VerificationError("no processed provider-bound review message matches latest ACCEPTED outcome")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status!='completed'", (tenant_id, cycle_id)).fetchone()[0]:
            raise VerificationError("unfinished work items remain")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status='completed'", (tenant_id, cycle_id)).fetchone()[0] < 1:
            raise VerificationError("no completed work item evidence")
        ev_rows = conn.execute("SELECT digest,reference FROM collaboration_evidence WHERE tenant_id=? AND cycle_id=?", (tenant_id, cycle_id)).fetchall()
        if not ev_rows:
            raise VerificationError("persisted evidence required")
        if not any(r["digest"] == expected.get("evidence_manifest_digest") for r in ev_rows):
            raise VerificationError("evidence digest does not match accepted candidate evidence")
        if not isinstance(expected, dict):
            raise VerificationError("authoritative state required")
        exp = dict(expected); exp.update({"tenant_id": tenant_id, "cycle_id": cycle_id})
        verify_receipt(receipt, secret, expected=exp, trusted_issuers=trusted_issuers, trusted_verifiers=trusted_verifiers)
        payload_digest = "sha256:" + hashlib.sha256(canonical_payload(receipt)).hexdigest()
        if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE tenant_id=? AND payload_digest=? AND accepted_at!=''", (tenant_id, payload_digest)).fetchone():
            raise VerificationError("receipt replay rejected")
        if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE receipt_id=?", (receipt["receipt_id"],)).fetchone():
            raise VerificationError("receipt id replay rejected")
        if conn.execute("SELECT receipt_id FROM collaboration_verification_receipts WHERE tenant_id=? AND issuer_id=? AND nonce=?",
                        (tenant_id, receipt["issuer_id"], receipt["nonce"])).fetchone():
            raise VerificationError("receipt nonce replay rejected")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        try:
            conn.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (receipt["receipt_id"], tenant_id, cycle_id, receipt.get("work_item_id", ""), receipt["verifier_id"],
                          receipt["issuer_id"], receipt["outcome"], json.dumps(receipt, sort_keys=True), payload_digest,
                          receipt["signature"], receipt["issued_at"], receipt.get("expires_at", ""), now, receipt["nonce"]))
            cur = conn.execute("UPDATE collaboration_cycles SET status='completed', current_stage='completed', acceptance_status='independently_verified', updated_at=? "
                               "WHERE tenant_id=? AND id=? AND acceptance_status!='independently_verified' AND status NOT IN ('emergency_stopped','rejected','failed','paused')",
                               (now, tenant_id, cycle_id))
            if cur.rowcount != 1:
                raise VerificationError("duplicate or invalid acceptance transition")
            collab._event(conn, tenant_id, cycle_id, "independent_acceptance", {"receipt_id": receipt["receipt_id"],
                          "verifier_id": receipt["verifier_id"], "issuer_id": receipt["issuer_id"], "actor": actor,
                          "payload_digest": payload_digest})
        except Exception:
            conn.rollback()
            raise
        conn.commit()
        return {"accepted": True, "receipt_id": receipt["receipt_id"], "cycle": collab.get_cycle(conn, tenant_id, cycle_id),
                "payload_digest": payload_digest}
    except Exception:
        try: conn.rollback()
        except Exception: pass
        raise
