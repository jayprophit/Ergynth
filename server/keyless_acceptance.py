"""Production integration of keyless GitHub attestation into atomic controller acceptance."""
from __future__ import annotations
import hashlib, json, os, secrets, time
from pathlib import Path
from . import ai_collaboration as collab, collaboration_controller as ctrl, attestation_verifier as av, verification_authority as va

REQUIRED_SUBJECT = ("repository", "tenant_id", "cycle_id", "work_item_id", "candidate_commit", "git_tree",
    "source_manifest_digest", "test_suite_digest", "acceptance_criteria_digest", "original_execution_id",
    "evidence_manifest_digest", "independent_execution_id", "verification_policy_revision",
    "verifier_id", "issuer_id", "outcome", "issued_at", "nonce", "tests", "security")


def _strict_json(raw):
    def pairs(p):
        d = {}
        for k, v in p:
            if k in d: raise ValueError("duplicate JSON key: " + str(k))
            d[k] = v
        return d
    return json.loads(raw, object_pairs_hook=pairs)


def accept_with_keyless_attestation(conn, tenant_id, cycle_id, *, subject_path, policy, runner=__import__("subprocess").run,
                                    env=None, actor="controller"):
    # External cryptographic verification happens before opening the write transaction.
    p = Path(subject_path)
    if p.is_symlink() or not p.is_file(): raise va.VerificationError("subject missing or unsafe")
    raw = p.read_bytes()
    if len(raw) > 16 * 1024 * 1024: raise va.VerificationError("subject too large")
    subject = _strict_json(raw)
    if not isinstance(subject, dict): raise va.VerificationError("subject must be object")
    for k in REQUIRED_SUBJECT:
        if k not in subject or subject[k] in (None, ""): raise va.VerificationError("subject missing binding: " + k)
    if subject.get("outcome") != "passed": raise va.VerificationError("subject acceptance outcome not passed")
    for k in ("tests", "security"):
        items = subject.get(k)
        if not isinstance(items, list) or not items: raise va.VerificationError("mandatory " + k + " results missing")
        for item in items:
            if not isinstance(item, dict) or item.get("status") not in ("passed", "pass", True) or not item.get("id"):
                raise va.VerificationError("mandatory " + k + " outcome not passed")
    if subject["repository"] != policy.get("repository"):
        raise va.VerificationError("subject repository mismatch")
    subject_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    pol = dict(policy); pol["subject_digest"] = subject_digest
    # Delegate cryptography to established gh CLI adapter with protected policy.
    verified = av.verify_attestation(str(p), policy=pol, runner=runner, env=env or os.environ)
    if not (verified.get("verified") and verified.get("policy_verified") and verified.get("subject_digest") == subject_digest):
        raise va.VerificationError("attestation verification failed")
    if conn.in_transaction: raise va.VerificationError("acceptance requires clean transaction boundary")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if subject["tenant_id"] != tenant_id or subject["cycle_id"] != cycle_id:
            raise va.VerificationError("subject tenant/cycle mismatch")
        binding = va.load_latest_binding(conn, tenant_id, cycle_id)
        for k in ("repository", "work_item_id", "candidate_commit", "git_tree", "source_manifest_digest",
                  "test_suite_digest", "acceptance_criteria_digest", "original_execution_id",
                  "evidence_manifest_digest", "verification_policy_revision"):
            if subject.get(k) != binding.get(k): raise va.VerificationError("subject binding mismatch: " + k)
        cyc = collab.get_cycle(conn, tenant_id, cycle_id)
        if cyc["acceptance_status"] == "independently_verified": raise va.VerificationError("cycle already accepted")
        if cyc["status"] in ("emergency_stopped", "rejected", "failed", "paused"):
            raise va.VerificationError("cycle not acceptable in current state")
        outcome = conn.execute("SELECT * FROM collaboration_review_outcomes WHERE tenant_id=? AND cycle_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (tenant_id, cycle_id)).fetchone()
        if outcome is None or outcome["outcome"] != "ACCEPTED" or not outcome["provider_id"] or not outcome["model_id"]:
            raise va.VerificationError("genuine ACCEPTED review required")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status!='completed'", (tenant_id, cycle_id)).fetchone()[0]:
            raise va.VerificationError("unfinished work items remain")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status='completed'", (tenant_id, cycle_id)).fetchone()[0] < 1:
            raise va.VerificationError("no completed work item")
        if not conn.execute("SELECT 1 FROM collaboration_evidence WHERE tenant_id=? AND cycle_id=? AND digest=?", (tenant_id, cycle_id, subject["evidence_manifest_digest"])).fetchone():
            raise va.VerificationError("matching persisted evidence missing")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        receipt_id = "keyless_" + secrets.token_hex(12)
        try:
            conn.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (receipt_id, tenant_id, cycle_id, subject["work_item_id"], subject["verifier_id"], subject["issuer_id"],
                 "passed", json.dumps({"subject": subject, "verification": verified}, sort_keys=True), subject_digest,
                 "github-keyless-attestation", subject["issued_at"], subject.get("expires_at", ""), now, subject["nonce"]))
            cur = conn.execute("UPDATE collaboration_cycles SET status='completed', current_stage='completed', acceptance_status='independently_verified', updated_at=? WHERE tenant_id=? AND id=? AND acceptance_status!='independently_verified' AND status NOT IN ('emergency_stopped','rejected','failed','paused')", (now, tenant_id, cycle_id))
            if cur.rowcount != 1: raise va.VerificationError("concurrent acceptance or invalid state")
            collab._event(conn, tenant_id, cycle_id, "keyless_independent_acceptance",
                {"receipt_id": receipt_id, "verifier_id": subject["verifier_id"], "issuer_id": subject["issuer_id"],
                 "subject_digest": subject_digest, "signer_revision": verified.get("signer_revision"), "actor": actor})
        except Exception:
            conn.rollback(); raise
        conn.commit()
        return {"accepted": True, "receipt_id": receipt_id, "subject_digest": subject_digest,
                "verification": verified, "cycle": collab.get_cycle(conn, tenant_id, cycle_id)}
    except Exception:
        try: conn.rollback()
        except Exception: pass
        raise
