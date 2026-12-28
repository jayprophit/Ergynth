"""Production integration of keyless GitHub attestation into atomic controller acceptance.

Stage 151B hardening:
* expected independent execution identity and expected run invocation identity are persisted by the controller
  (``request_independent_verification``) and retrieved from authoritative DB state at acceptance time;
* the subject is read with pre-allocation bounds and the exact parsed bytes are the bytes attested;
* verifier and issuer identities must equal the identities derived from authenticated certificate claims;
* protected policy fields are loaded only from protected server configuration and cannot be overridden by callers;
* receipt + cycle transition + request consumption happen in one atomic transaction.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import stat
import time
from pathlib import Path

from . import ai_collaboration as collab
from . import attestation_verifier as av
from . import collaboration_controller as ctrl
from . import verification_authority as va

MAX_POLICY_BYTES = 1024 * 1024

REQUIRED_SUBJECT = ("repository", "tenant_id", "cycle_id", "work_item_id", "candidate_commit", "git_tree",
    "source_manifest_digest", "test_suite_digest", "acceptance_criteria_digest", "original_execution_id",
    "evidence_manifest_digest", "independent_execution_id", "verification_policy_revision",
    "verifier_id", "issuer_id", "outcome", "issued_at", "nonce", "tests", "security")

POLICY_KEYS = av.PROTECTED_POLICY_FIELDS

_EXEC_ID_RE = re.compile(r"[A-Za-z0-9_.:/@\-]{1,200}\Z")
_RUN_URI_RE = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/actions/runs/[0-9]+/attempts/[0-9]+\Z")


def _strict_json(raw):
    return av.strict_json_loads(raw)


def _read_protected_policy_source(env):
    raw = env.get("ERGYNTH_KEYLESS_POLICY_JSON", "")
    path = env.get("ERGYNTH_KEYLESS_POLICY_FILE", "")
    if not raw and path:
        try:
            lst = os.lstat(path)
        except OSError:
            raise va.VerificationError("protected trust policy file unavailable")
        if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode):
            raise va.VerificationError("protected trust policy file unsafe")
        if lst.st_uid not in (0, os.geteuid()):
            raise va.VerificationError("protected trust policy file owner unsafe")
        if lst.st_mode & 0o022:
            raise va.VerificationError("protected trust policy file is group/other writable")
        if lst.st_size <= 0 or lst.st_size > MAX_POLICY_BYTES:
            raise va.VerificationError("protected trust policy file size invalid")
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
        try:
            fd = os.open(path, flags)
        except OSError:
            raise va.VerificationError("protected trust policy file unavailable")
        try:
            st = os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                raise va.VerificationError("protected trust policy file unsafe")
            chunks = []
            remaining = int(st.st_size)
            while remaining > 0:
                chunk = os.read(fd, min(65536, remaining))
                if not chunk:
                    raise va.VerificationError("protected trust policy file truncated")
                chunks.append(chunk)
                remaining -= len(chunk)
            if os.read(fd, 1):
                raise va.VerificationError("protected trust policy file changed during read")
            raw = b"".join(chunks).decode("utf-8")
        except UnicodeDecodeError:
            raise va.VerificationError("protected trust policy invalid")
        finally:
            os.close(fd)
    if not raw:
        raise va.VerificationError("protected trust policy unavailable")
    return raw


def load_protected_policy(env=None):
    """Load and validate the protected trust policy from protected server configuration only."""
    env = os.environ if env is None else env
    raw = _read_protected_policy_source(env)
    try:
        policy = _strict_json(raw)
    except Exception:
        raise va.VerificationError("protected trust policy invalid")
    if not isinstance(policy, dict):
        raise va.VerificationError("protected trust policy must be object")
    try:
        av.validate_protected_policy(policy)
    except av.AttestationError as exc:
        raise va.VerificationError("protected trust policy invalid: " + str(exc))
    return policy


def request_independent_verification(conn, tenant_id, cycle_id, *, expected_independent_execution_id,
                                     expected_run_invocation_uri, actor="controller"):
    """Persist the authoritative expected execution identity for an independent verification run."""
    if not isinstance(expected_independent_execution_id, str) or not _EXEC_ID_RE.match(expected_independent_execution_id):
        raise va.VerificationError("malformed expected independent execution id")
    if not isinstance(expected_run_invocation_uri, str):
        raise va.VerificationError("expected run invocation identity required")
    binding = va.load_latest_binding(conn, tenant_id, cycle_id)
    match = _RUN_URI_RE.match(expected_run_invocation_uri)
    if not match or match.group(1) != binding["repository"]:
        raise va.VerificationError("expected run invocation URI not bound to repository")
    if expected_independent_execution_id == binding["original_execution_id"]:
        raise va.VerificationError("independent execution must be distinct from original execution")
    cyc = collab.get_cycle(conn, tenant_id, cycle_id)
    if cyc["acceptance_status"] == "independently_verified":
        raise va.VerificationError("cycle already accepted")
    if cyc["status"] in ("emergency_stopped", "rejected", "failed", "paused"):
        raise va.VerificationError("cycle not verifiable in current state")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    request_id = "vreq_" + secrets.token_hex(12)
    binding_id = _latest_binding_id(conn, tenant_id, cycle_id)
    conn.execute("UPDATE collaboration_verification_requests SET status='superseded' "
                 "WHERE tenant_id=? AND cycle_id=? AND status='pending'", (tenant_id, cycle_id))
    conn.execute("INSERT INTO collaboration_verification_requests "
                 "(id,tenant_id,cycle_id,binding_id,expected_independent_execution_id,expected_run_invocation_uri,"
                 "status,created_at,created_by,consumed_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (request_id, tenant_id, cycle_id, binding_id,
                  expected_independent_execution_id, expected_run_invocation_uri, "pending", now, actor, ""))
    conn.commit()
    return {"request_id": request_id, "tenant_id": tenant_id, "cycle_id": cycle_id, "binding_id": binding_id,
            "expected_independent_execution_id": expected_independent_execution_id,
            "expected_run_invocation_uri": expected_run_invocation_uri, "status": "pending"}


def _latest_binding_id(conn, tenant_id, cycle_id):
    row = conn.execute("SELECT id FROM collaboration_candidate_bindings WHERE tenant_id=? AND cycle_id=? "
                       "ORDER BY created_at DESC, rowid DESC LIMIT 1", (tenant_id, cycle_id)).fetchone()
    if row is None:
        raise LookupError("no persisted candidate binding")
    return row["id"]


def load_pending_verification_request(conn, tenant_id, cycle_id):
    row = conn.execute("SELECT * FROM collaboration_verification_requests WHERE tenant_id=? AND cycle_id=? AND status='pending' "
                       "ORDER BY created_at DESC, rowid DESC LIMIT 1", (tenant_id, cycle_id)).fetchone()
    if row is None:
        raise va.VerificationError("persisted independent verification request required")
    return dict(row)


def accept_with_keyless_attestation(conn, tenant_id, cycle_id, *, subject_path, policy, runner=None,
                                    env=None, actor="controller"):
    # Protected policy must be validated before any external work.
    try:
        av.validate_protected_policy(policy)
    except av.AttestationError as exc:
        raise va.VerificationError("protected trust policy invalid: " + str(exc))
    # Bounded read of exact subject bytes (F004); the parsed bytes are the attested bytes (F002).
    try:
        raw = av.read_subject_bounded(subject_path)
    except av.AttestationError as exc:
        raise va.VerificationError(str(exc))
    subject = _strict_json(raw)
    if not isinstance(subject, dict):
        raise va.VerificationError("subject must be object")
    for k in REQUIRED_SUBJECT:
        if k not in subject or subject[k] in (None, ""):
            raise va.VerificationError("subject missing binding: " + k)
    if subject.get("outcome") != "passed":
        raise va.VerificationError("subject acceptance outcome not passed")
    for k in ("tests", "security"):
        items = subject.get(k)
        if not isinstance(items, list) or not items:
            raise va.VerificationError("mandatory " + k + " results missing")
        for item in items:
            if (not isinstance(item, dict) or item.get("status") not in ("passed", "pass", True)
                    or not isinstance(item.get("id"), str) or not item.get("id")):
                raise va.VerificationError("mandatory " + k + " outcome not passed")
    if subject["repository"] != policy["repository"]:
        raise va.VerificationError("subject repository mismatch")
    if not isinstance(subject.get("independent_execution_id"), str) or not subject["independent_execution_id"]:
        raise va.VerificationError("subject independent execution identity required")
    if subject["independent_execution_id"] == subject["original_execution_id"]:
        raise va.VerificationError("independent execution must be distinct from original execution")
    required_tests = policy.get("required_tests")
    required_security = policy.get("required_security")
    if not isinstance(required_tests, list) or not required_tests or not isinstance(required_security, list) or not required_security:
        raise va.VerificationError("policy mandatory test/security inventory required")
    got_tests = {x.get("id") for x in subject["tests"] if isinstance(x, dict) and x.get("status") in ("passed", "pass", True)}
    got_sec = {x.get("id") for x in subject["security"] if isinstance(x, dict) and x.get("status") in ("passed", "pass", True)}
    if not set(required_tests) <= got_tests:
        raise va.VerificationError("mandatory tests missing from independent result")
    if not set(required_security) <= got_sec:
        raise va.VerificationError("mandatory security checks missing from independent result")

    # F005: expected identities come from authoritative persisted state, never from the request.
    binding_before = va.load_latest_binding(conn, tenant_id, cycle_id)
    request = load_pending_verification_request(conn, tenant_id, cycle_id)
    latest_binding_id = _latest_binding_id(conn, tenant_id, cycle_id)
    if request["binding_id"] != latest_binding_id:
        raise va.VerificationError("verification request not bound to latest candidate binding")
    if subject["independent_execution_id"] != request["expected_independent_execution_id"]:
        raise va.VerificationError("independent execution identity does not match authoritative verification request")
    if subject["independent_execution_id"] == binding_before["original_execution_id"]:
        raise va.VerificationError("independent execution must be distinct from original execution")

    subject_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    pol = dict(policy)
    pol["subject_digest"] = subject_digest
    try:
        verified = av.verify_attestation(subject_path, policy=pol, runner=runner, env=env or os.environ,
                                         expected_run_invocation_uri=request["expected_run_invocation_uri"],
                                         subject_bytes=raw)
    except av.AttestationError as exc:
        raise va.VerificationError(str(exc))
    if not (verified.get("verified") and verified.get("policy_verified")
            and verified.get("subject_digest") == subject_digest
            and verified.get("identities_certificate_derived") is True):
        raise va.VerificationError("attestation verification failed")
    # F011: identities are derived from authenticated certificate claims and bound into the receipt.
    derived_verifier = verified.get("verifier_id")
    derived_issuer = verified.get("issuer_id")
    if not derived_verifier or not derived_issuer:
        raise va.VerificationError("certificate-derived verifier/issuer identity unavailable")
    if subject.get("verifier_id") != derived_verifier or subject.get("issuer_id") != derived_issuer:
        raise va.VerificationError("subject verifier/issuer identity does not match authenticated certificate identity")
    if policy["verifier_id"] != derived_verifier or policy["issuer_id"] != derived_issuer:
        raise va.VerificationError("protected verifier/issuer identity does not match authenticated certificate identity")

    if conn.in_transaction:
        raise va.VerificationError("acceptance requires clean transaction boundary")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if subject["tenant_id"] != tenant_id or subject["cycle_id"] != cycle_id:
            raise va.VerificationError("subject tenant/cycle mismatch")
        binding = va.load_latest_binding(conn, tenant_id, cycle_id)
        for k in ("repository", "work_item_id", "candidate_commit", "git_tree", "source_manifest_digest",
                  "test_suite_digest", "acceptance_criteria_digest", "original_execution_id",
                  "evidence_manifest_digest", "verification_policy_revision"):
            if subject.get(k) != binding.get(k):
                raise va.VerificationError("subject binding mismatch: " + k)
        if binding != binding_before:
            raise va.VerificationError("candidate binding changed during verification")
        cyc = collab.get_cycle(conn, tenant_id, cycle_id)
        if cyc["acceptance_status"] == "independently_verified":
            raise va.VerificationError("cycle already accepted")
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
        cur = conn.execute("UPDATE collaboration_verification_requests SET status='consumed', consumed_at=? "
                           "WHERE id=? AND tenant_id=? AND cycle_id=? AND status='pending' AND binding_id=?",
                           (now, request["id"], tenant_id, cycle_id, latest_binding_id))
        if cur.rowcount != 1:
            raise va.VerificationError("verification request already consumed or superseded")
        receipt_id = "keyless_" + secrets.token_hex(12)
        receipt_payload = {"subject": subject, "verification": verified,
                           "verification_request_id": request["id"],
                           "identity_source": "certificate", "verifier_id": derived_verifier,
                           "issuer_id": derived_issuer}
        try:
            conn.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (receipt_id, tenant_id, cycle_id, subject["work_item_id"], derived_verifier, derived_issuer,
                 "passed", json.dumps(receipt_payload, sort_keys=True), subject_digest,
                 "github-keyless-attestation", subject["issued_at"], subject.get("expires_at", ""), now, subject["nonce"]))
            cur = conn.execute("UPDATE collaboration_cycles SET status='completed', current_stage='completed', acceptance_status='independently_verified', updated_at=? WHERE tenant_id=? AND id=? AND acceptance_status!='independently_verified' AND status NOT IN ('emergency_stopped','rejected','failed','paused')", (now, tenant_id, cycle_id))
            if cur.rowcount != 1:
                raise va.VerificationError("concurrent acceptance or invalid state")
            collab._event(conn, tenant_id, cycle_id, "keyless_independent_acceptance",
                {"receipt_id": receipt_id, "verifier_id": derived_verifier, "issuer_id": derived_issuer,
                 "subject_digest": subject_digest, "signer_revision": verified.get("signer_revision"),
                 "run_invocation_uri": verified.get("run_invocation_uri"),
                 "verification_request_id": request["id"], "actor": actor})
        except Exception:
            conn.rollback()
            raise
        conn.commit()
        return {"accepted": True, "receipt_id": receipt_id, "subject_digest": subject_digest,
                "verification_request_id": request["id"],
                "verifier_id": derived_verifier, "issuer_id": derived_issuer,
                "identity_source": "certificate",
                "verification": verified, "cycle": collab.get_cycle(conn, tenant_id, cycle_id)}
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
        raise
