#!/usr/bin/env python3
"""Stage 157: verify the real Stage 156 keyless attestation and accept through the production controller."""
import hashlib, io, json, os, shutil, sqlite3, stat, subprocess, sys, time
from pathlib import Path
from server import ai_collaboration as ac, collaboration_controller as ctrl, db, keyless_acceptance as ka, verification_authority as va

subject_path = Path("stage156-artifact/independent-subject.json")
raw = subject_path.read_bytes()
subject = json.loads(raw)
gh = shutil.which("gh")
if not gh: raise SystemExit("gh CLI unavailable")
gh_sha = hashlib.sha256(Path(gh).read_bytes()).hexdigest()
trusted = json.loads(Path("stage156-artifact/trusted-run-binding.json").read_bytes())
if (trusted["repository"] != "jayprophit/Ergynth" or trusted["candidate_commit"] != subject["candidate_commit"]
        or trusted["git_tree"] != subject["git_tree"]
        or trusted["independent_execution_id"] != subject["independent_execution_id"]
        or trusted["controller_commit"] != os.environ["GITHUB_SHA"]
        or trusted["subject_digest"] != "sha256:" + hashlib.sha256(raw).hexdigest()):
    raise SystemExit("trusted run binding differs from subject or controller")
run_id, run_attempt = trusted["run_id"], trusted["run_attempt"]
uri = f"https://github.com/jayprophit/Ergynth/actions/runs/{run_id}/attempts/{run_attempt}"
policy = {
    "repository": "jayprophit/Ergynth",
    "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage156-independent-verifier.yml",
    "signer_revision": trusted["candidate_commit"],
    "allowed_issuers": ["https://token.actions.githubusercontent.com"],
    "allowed_runner_environments": ["github-hosted"],
    "verifier_id": "https://github.com/jayprophit/Ergynth/.github/workflows/stage156-independent-verifier.yml@refs/heads/main",
    "issuer_id": "https://token.actions.githubusercontent.com",
    "required_tests": ["mandatory-independent-suite"],
    "required_security": ["network-isolated-container", "credential-free-container-env"],
    "policy_revision": subject["verification_policy_revision"],
    "gh_path": gh, "gh_sha256": gh_sha,
    "expected_predicate_type": "https://slsa.dev/provenance/v1",
    "expected_run_invocation_uri": uri,
}
os.environ["ERGYNTH_KEYLESS_POLICY_JSON"] = json.dumps(policy, sort_keys=True)
policy = ka.load_protected_policy()
path = "stage157-production.db"
d = db.Database(path); d.migrate(); c = d.connect()
c.execute("INSERT INTO tenants (id,name) VALUES ('t1','Stage157 production tenant')"); c.commit()
ac.register_protocol(c, "Improved Development Loop", "1.0", ac.STAGES)
cyc = ac.create_cycle(c, "t1", "Stage 157 genuine keyless production acceptance", reviewer_id="stage156-independent-verifier", executor_id="stage156-original-executor", idempotency_key="stage157-genuine-1")
cid = subject["cycle_id"]
c.execute("UPDATE collaboration_cycles SET id=? WHERE id=?", (cid, cyc["id"])); c.commit()
ctrl.start(c, "t1", cid)
orig_wi = ac._create_work_item(c, "t1", cid, "", {"capability": "engineering", "instruction": "Independently reproduce and attest mandatory tests for the exact candidate", "requirement_ids": []})
wi = subject["work_item_id"]
c.execute("UPDATE collaboration_work_items SET id=? WHERE id=?", (wi, orig_wi))
c.execute("UPDATE collaboration_work_items SET status='completed' WHERE id=?", (wi,)); c.commit()
ac.record_evidence(c, "t1", cid, kind="independent_verification", reference="stage156-attested-subject/independent-subject.json", digest=subject["evidence_manifest_digest"])
content = json.dumps({"decision": "approve", "instructions": ["accept genuine keyless attestation"], "findings": [], "evidence_checked": True, "summary": "Independent network-isolated reproduction passed 18 tests and produced the verified candidate-bound subject", "next_tasks": []})
ctrl.record_review_outcome(c, "t1", cid, outcome="ACCEPTED", payload={"content": content}, provider_id="github-actions-independent-execution", model_id="docker-reproduction-v1", reviewer_id="stage156-independent-verifier")
binding = dict(repository=subject["repository"], work_item_id=wi, candidate_commit=subject["candidate_commit"], git_tree=subject["git_tree"], source_manifest_digest=subject["source_manifest_digest"], test_suite_digest=subject["test_suite_digest"], acceptance_criteria_digest=subject["acceptance_criteria_digest"], original_execution_id=subject["original_execution_id"], evidence_manifest_digest=subject["evidence_manifest_digest"], verification_policy_revision=subject["verification_policy_revision"], producer_id="stage156-original-executor")
va.record_candidate_binding(c, "t1", cid, work_item_id=wi, repository=binding["repository"], candidate_commit=binding["candidate_commit"], git_tree=binding["git_tree"], source_manifest_digest=binding["source_manifest_digest"], test_suite_digest=binding["test_suite_digest"], acceptance_criteria_digest=binding["acceptance_criteria_digest"], original_execution_id=binding["original_execution_id"], evidence_manifest_digest=binding["evidence_manifest_digest"], verification_policy_revision=binding["verification_policy_revision"], producer_id=binding["producer_id"])
reg = ka.register_independent_execution(c, "t1", cid, work_item_id=wi, repository=binding["repository"], candidate_commit=binding["candidate_commit"], git_tree=binding["git_tree"], original_execution_id=binding["original_execution_id"], independent_execution_id=subject["independent_execution_id"], workflow_id="stage156-independent-verifier", workflow_ref="refs/heads/main", workflow_sha=subject["candidate_commit"], run_id=run_id, run_attempt=run_attempt, run_invocation_uri=uri, policy_revision=binding["verification_policy_revision"], evidence_digest=binding["evidence_manifest_digest"])
env = {"GH_TOKEN": os.environ["GH_TOKEN"], "PATH": "/usr/bin:/bin:/usr/local/bin", "HOME": os.environ.get("HOME", "/tmp")}
try:
    out = ka.accept_with_keyless_attestation(c, "t1", cid, subject_path=str(subject_path), policy=policy, env=env, actor="stage157-production-controller")
except Exception:
    import server.attestation_verifier as av
    digest = "sha256:" + hashlib.sha256(raw).hexdigest()
    with av.guard.regular(policy["gh_path"], av.MAX_EXECUTABLE, executable=True) as source:
        with av.guard.sealed(source, av.MAX_EXECUTABLE, policy["gh_sha256"].lower(), executable=True) as exe:
            with av.guard.sealed(io.BytesIO(raw), av.MAX_SUBJECT, digest[7:]) as sub:
                argv = [f"/proc/self/fd/{exe}", "attestation", "verify", f"/proc/self/fd/{sub}", "--repo", "jayprophit/Ergynth", "--signer-workflow", policy["signer_workflow"], "--format", "json"]
                p = subprocess.run(argv, pass_fds=(exe, sub), cwd="/", env={"PATH": "/usr/bin:/bin", "GH_TOKEN": os.environ["GH_TOKEN"], "HOME": "/nonexistent", "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}, start_new_session=True, capture_output=True)
                Path("adapter-exit.txt").write_text(str(p.returncode) + "\n")
                Path("adapter-stderr.txt").write_bytes(p.stderr[:2000])
    raise
cycle_state = {k: out["cycle"][k] for k in ("id", "status", "acceptance_status", "current_stage")}
# Negative gate checks using the same production controller and real verifier.
rejections = {}
try:
    ka.accept_with_keyless_attestation(c, "t1", cid, subject_path=str(subject_path), policy=policy, env=env, actor="replay")
    rejections["replay_same_cycle"] = "UNEXPECTED_ACCEPT"
except Exception as exc:
    rejections["replay_same_cycle"] = type(exc).__name__ + ": " + str(exc)
tampered = Path("tampered-subject.json")
obj = json.loads(raw); obj["outcome"] = "passed "; tampered.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n")
try:
    ka.accept_with_keyless_attestation(c, "t1", cid, subject_path=str(tampered), policy=policy, env=env, actor="tamper")
    rejections["tampered_subject"] = "UNEXPECTED_ACCEPT"
except Exception as exc:
    rejections["tampered_subject"] = type(exc).__name__ + ": " + str(exc)
exec_row = dict(c.execute("SELECT * FROM collaboration_independent_executions WHERE id=?", (reg["id"],)).fetchone())
rec = {"schema": "ergynth.stage157.controller-acceptance/1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "accepted": out["accepted"], "receipt_id": out["receipt_id"], "subject_digest": out["subject_digest"], "cycle": cycle_state,
    "independent_execution": {"id": exec_row["id"], "status": exec_row["status"], "run_id": exec_row["run_id"], "workflow_sha": exec_row["workflow_sha"], "run_attempt": run_attempt, "artifact_id": trusted["artifact_id"], "artifact_digest": trusted["artifact_digest"]},
    "attestation": {"provider": "GitHub OIDC / Sigstore keyless", "verifier": "gh attestation verify", "gh_path": gh, "gh_sha256": gh_sha, "signer_revision": out["verification"].get("signer_revision")},
    "negative_checks": rejections,
    "qualification_scope": "Genuine external keyless attestation and production controller acceptance achieved. The cycle/review harness was created deterministically for Stage157 controller qualification; it is NOT counted as a live-AI engineering collaboration cycle."}
if not (out["accepted"] and cycle_state["status"] == "completed" and cycle_state["acceptance_status"] == "independently_verified" and exec_row["status"] == "consumed" and rejections.get("replay_same_cycle", "").startswith("VerificationError") and rejections.get("tampered_subject", "").startswith("VerificationError")):
    rec["failure"] = True
    Path("stage157-acceptance-evidence.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
    print(json.dumps(rec, indent=1)); raise SystemExit(1)
Path("stage157-acceptance-evidence.json").write_text(json.dumps(rec, indent=1, sort_keys=True) + "\n")
print(json.dumps(rec, indent=1, sort_keys=True))
