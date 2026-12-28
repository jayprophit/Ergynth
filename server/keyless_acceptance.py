"""Production integration of keyless GitHub attestation into atomic controller acceptance."""
from __future__ import annotations
import hashlib, json, os, secrets, time
from pathlib import Path
from . import ai_collaboration as collab, collaboration_controller as ctrl, attestation_verifier as av, verification_authority as va

REQUIRED_SUBJECT = ("repository", "tenant_id", "cycle_id", "work_item_id", "candidate_commit", "git_tree",
    "source_manifest_digest", "test_suite_digest", "acceptance_criteria_digest", "original_execution_id",
    "evidence_manifest_digest", "independent_execution_id", "verification_policy_revision",
    "verifier_id", "issuer_id", "outcome", "issued_at", "expires_at", "nonce", "tests", "security")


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
    try:
        raw = av.guard.read_subject(subject_path, av.MAX_SUBJECT)
    except (OSError, AttributeError, ValueError) as exc:
        raise va.VerificationError("unsafe or oversized subject") from exc
    subject = _strict_json(raw)
    if not isinstance(subject, dict): raise va.VerificationError("subject must be object")
    for k in REQUIRED_SUBJECT:
        if k not in subject or subject[k] in (None, ""): raise va.VerificationError("subject missing binding: " + k)
    if any(not isinstance(subject[k], str) or not subject[k].strip()
           for k in REQUIRED_SUBJECT if k not in ("tests", "security")):
        raise va.VerificationError("invalid binding type")
    if subject["tenant_id"] != tenant_id or subject["cycle_id"] != cycle_id:
        raise va.VerificationError("subject tenant/cycle mismatch")
    if subject["independent_execution_id"] == subject["original_execution_id"]:
        raise va.VerificationError("independent execution required")
    if subject.get("outcome") != "passed": raise va.VerificationError("subject acceptance outcome not passed")
    for k in ("tests", "security"):
        items = subject.get(k)
        if not isinstance(items, list) or not items: raise va.VerificationError("mandatory " + k + " results missing")
        seen = set()
        for item in items:
            if not isinstance(item, dict) or item.get("status") != "passed" or not isinstance(item.get("id"), str) or not item.get("id").strip():
                raise va.VerificationError("mandatory " + k + " outcome not passed or malformed")
            if item["id"] in seen: raise va.VerificationError("duplicate mandatory result id: " + item["id"])
            seen.add(item["id"])
    if subject["repository"] != policy.get("repository"):
        raise va.VerificationError("subject repository mismatch")
    if not isinstance(policy.get("policy_revision"), str) or subject.get("verification_policy_revision") != policy["policy_revision"]:
        raise va.VerificationError("protected policy revision mismatch")
    import datetime as _dt
    def _ts(v):
        try:
            d = _dt.datetime.fromisoformat(str(v).replace("Z", "+00:00"));
            if d.tzinfo is None: raise ValueError()
            return d.astimezone(_dt.timezone.utc)
        except Exception: raise va.VerificationError("invalid subject timestamp")
    now_dt = _dt.datetime.now(_dt.timezone.utc)
    issued = _ts(subject["issued_at"]); expires = _ts(subject["expires_at"])
    if issued > now_dt + _dt.timedelta(seconds=300): raise va.VerificationError("receipt future-dated")
    if expires <= issued or (expires - issued).total_seconds() > 86400: raise va.VerificationError("receipt lifetime invalid")
    if now_dt >= expires: raise va.VerificationError("receipt expired")
    for k in ("verifier_id", "issuer_id"):
        if not isinstance(policy.get(k), str) or not policy.get(k):
            raise va.VerificationError("policy missing " + k)
    if subject.get("verifier_id") != policy["verifier_id"] or subject.get("issuer_id") != policy["issuer_id"]:
        raise va.VerificationError("subject verifier/issuer identity mismatch")
    required_tests = policy.get("required_tests")
    required_security = policy.get("required_security")
    if not isinstance(required_tests, list) or not required_tests or not isinstance(required_security, list) or not required_security:
        raise va.VerificationError("policy mandatory test/security inventory required")
    got_tests = {x.get("id") for x in subject["tests"] if isinstance(x, dict) and x.get("status") in ("passed", "pass", True)}
    got_sec = {x.get("id") for x in subject["security"] if isinstance(x, dict) and x.get("status") in ("passed", "pass", True)}
    if not set(required_tests) <= got_tests: raise va.VerificationError("mandatory tests missing from independent result")
    if not set(required_security) <= got_sec: raise va.VerificationError("mandatory security checks missing from independent result")
    subject_digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    exec_row = conn.execute("SELECT * FROM collaboration_independent_executions WHERE tenant_id=? AND cycle_id=? AND independent_execution_id=?",
                            (tenant_id, cycle_id, subject["independent_execution_id"])).fetchone()
    if exec_row is None: raise va.VerificationError("independent execution not registered by controller")
    exec_rec = dict(exec_row)
    if exec_rec["status"] not in ("registered", "running"): raise va.VerificationError("independent execution not active")
    if exec_rec["policy_revision"] != policy.get("policy_revision"): raise va.VerificationError("execution policy revision mismatch")
    if exec_rec["evidence_digest"] != subject["evidence_manifest_digest"]: raise va.VerificationError("execution evidence binding mismatch")
    for k in ("repository", "candidate_commit", "git_tree", "work_item_id", "original_execution_id"):
        if exec_rec[k] != subject[k]: raise va.VerificationError("execution record binding mismatch: " + k)
    pol = dict(policy); pol["subject_digest"] = subject_digest; pol["expected_run_invocation_uri"] = exec_rec["run_invocation_uri"]
    uri = f"https://github.com/{exec_rec['repository']}/actions/runs/{exec_rec['run_id']}/attempts/{exec_rec['run_attempt']}"
    if (exec_rec["run_invocation_uri"] != uri or
            exec_rec["workflow_id"] != Path(policy["signer_workflow"]).stem or
            policy["verifier_id"] != f"https://github.com/{policy['signer_workflow']}@{exec_rec['workflow_ref']}" or
            exec_rec["original_execution_id"] in (uri, exec_rec["run_id"])):
        raise va.VerificationError("execution provenance mismatch")
    verified = av.verify_attestation(raw, policy=pol, runner=runner, env=env)
    if not (verified.get("verified") and verified.get("policy_verified") and verified.get("subject_digest") == subject_digest):
        raise va.VerificationError("attestation verification failed")
    if verified.get("signer_revision") != exec_rec["workflow_sha"]:
        raise va.VerificationError("execution workflow revision mismatch")
    entries = verified.get("entries")
    if not isinstance(entries, list) or len(entries) != 1 or not isinstance(entries[0], dict):
        raise va.VerificationError("verified certificate claims missing")
    if entries[0].get("run_invocation_uri") != uri:
        raise va.VerificationError("certificate execution mismatch")
    cert_issuer = entries[0].get("issuer"); cert_verifier = entries[0].get("signer_workflow_uri")
    if subject.get("issuer_id") != cert_issuer or subject.get("verifier_id") != cert_verifier:
        raise va.VerificationError("subject identity does not match verified certificate claims")
    if policy.get("issuer_id") != cert_issuer or policy.get("verifier_id") != cert_verifier:
        raise va.VerificationError("protected policy identity does not match verified certificate claims")
    if conn.in_transaction: raise va.VerificationError("acceptance requires clean transaction boundary")
    conn.execute("BEGIN IMMEDIATE")
    try:
        if subject["tenant_id"] != tenant_id or subject["cycle_id"] != cycle_id:
            raise va.VerificationError("subject tenant/cycle mismatch")
        current = conn.execute("SELECT * FROM collaboration_independent_executions WHERE id=? AND tenant_id=? AND cycle_id=?",
                               (exec_rec["id"], tenant_id, cycle_id)).fetchone()
        if current is None or dict(current) != exec_rec:
            raise va.VerificationError("execution changed during verification")
        if _dt.datetime.now(_dt.timezone.utc) >= expires:
            raise va.VerificationError("receipt expired during verification")
        if conn.execute("SELECT 1 FROM collaboration_independent_executions WHERE run_invocation_uri=? AND status='consumed'", (uri,)).fetchone():
            raise va.VerificationError("workflow attempt already consumed")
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
        if not outcome["reviewer_id"] or outcome["reviewer_id"] == binding.get("producer_id"):
            raise va.VerificationError("reviewer independence from producer required")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status!='completed'", (tenant_id, cycle_id)).fetchone()[0]:
            raise va.VerificationError("unfinished work items remain")
        if conn.execute("SELECT COUNT(*) FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND status='completed'", (tenant_id, cycle_id)).fetchone()[0] < 1:
            raise va.VerificationError("no completed work item")
        if not conn.execute("SELECT 1 FROM collaboration_evidence WHERE tenant_id=? AND cycle_id=? AND digest=?", (tenant_id, cycle_id, subject["evidence_manifest_digest"])).fetchone():
            raise va.VerificationError("matching persisted evidence missing")
        cur_exec = conn.execute("UPDATE collaboration_independent_executions SET status='consumed', updated_at=? WHERE tenant_id=? AND id=? AND status IN ('registered','running')",
                                (time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), tenant_id, exec_rec["id"]))
        if cur_exec.rowcount != 1: raise va.VerificationError("independent execution already consumed or inactive")
        now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        receipt_id = "keyless_" + secrets.token_hex(12)
        try:
            conn.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (receipt_id, tenant_id, cycle_id, subject["work_item_id"], policy["verifier_id"], policy["issuer_id"],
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


POLICY_KEYS = ("repository", "signer_workflow", "signer_revision", "allowed_issuers", "allowed_runner_environments", "verifier_id", "issuer_id",
               "required_tests", "required_security", "policy_revision", "gh_path", "gh_sha256", "expected_predicate_type")


def load_protected_policy(env=None):
    env = os.environ if env is None else env
    raw = env.get("ERGYNTH_KEYLESS_POLICY_JSON", "")
    path = env.get("ERGYNTH_KEYLESS_POLICY_FILE", "")
    if not raw and path:
        try: raw = Path(path).read_text(encoding="utf-8")
        except Exception: raise va.VerificationError("protected trust policy file unavailable")
    if not raw:
        raise va.VerificationError("protected trust policy unavailable")
    try: policy = _strict_json(raw)
    except Exception: raise va.VerificationError("protected trust policy invalid")
    if not isinstance(policy, dict): raise va.VerificationError("protected trust policy must be object")
    for k in POLICY_KEYS:
        if k not in policy or policy[k] in (None, "", []): raise va.VerificationError("protected policy missing " + k)
    if not isinstance(policy["allowed_issuers"], list) or not isinstance(policy["required_tests"], list) or not isinstance(policy["required_security"], list):
        raise va.VerificationError("protected policy list fields invalid")
    for key in POLICY_KEYS:
        value = policy[key]
        if key in ("allowed_issuers", "allowed_runner_environments", "required_tests", "required_security"):
            if (not isinstance(value, list) or any(not isinstance(v, str) or not v.strip() for v in value)
                    or len(set(value)) != len(value)):
                raise va.VerificationError("invalid policy inventory")
        elif not isinstance(value, str) or not value.strip():
            raise va.VerificationError("invalid policy field")
    policy.pop("expected_run_invocation_uri", None)  # only the execution record supplies this
    return policy


def register_independent_execution(conn, tenant_id, cycle_id, *, work_item_id, repository, candidate_commit, git_tree,
                                   original_execution_id, independent_execution_id, workflow_id, workflow_ref, workflow_sha,
                                   run_id, run_attempt, run_invocation_uri, policy_revision, evidence_digest):
    collab._require_cycle(conn, tenant_id, cycle_id)
    if not conn.execute("SELECT 1 FROM collaboration_work_items WHERE tenant_id=? AND cycle_id=? AND id=?", (tenant_id, cycle_id, work_item_id)).fetchone():
        raise LookupError("work item not in cycle")
    bid = "iexec_" + secrets.token_hex(12); now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    conn.execute("INSERT INTO collaboration_independent_executions (id,tenant_id,cycle_id,work_item_id,repository,candidate_commit,git_tree,original_execution_id,independent_execution_id,workflow_id,workflow_ref,workflow_sha,run_id,run_attempt,run_invocation_uri,policy_revision,evidence_digest,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (bid, tenant_id, cycle_id, work_item_id, repository, candidate_commit, git_tree, original_execution_id, independent_execution_id, workflow_id, workflow_ref, workflow_sha, str(run_id), str(run_attempt), run_invocation_uri, policy_revision, evidence_digest, "registered", now, now))
    conn.commit()
    return {"id": bid, "status": "registered"}
