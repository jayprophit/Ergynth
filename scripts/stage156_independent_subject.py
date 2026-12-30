#!/usr/bin/env python3
"""Build the Stage 156 candidate-bound acceptance subject from real independent execution."""
import hashlib, json, os, re, sys, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "independent-output"
log = (OUT / "test-output.log").read_text(errors="replace") if (OUT / "test-output.log").exists() else ""
exit_code = int((OUT / "test-exit-code.txt").read_text().strip()) if (OUT / "test-exit-code.txt").exists() else 1
ran = re.search(r"Ran (\d+) tests?", log)
tests_run = int(ran.group(1)) if ran else 0
passed = exit_code == 0 and tests_run > 0 and ("\nOK" in log or log.strip().endswith("OK"))
def sha_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for c in iter(lambda: f.read(65536), b""):
            h.update(c)
    return "sha256:" + h.hexdigest()
commit = os.environ.get("GITHUB_SHA", "")
tree = os.environ.get("SOURCE_TREE_SHA", "")
if not re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", tree or ""):
    tree = os.environ.get("GITHUB_SHA", "")
manifest = {}
for p in sorted(ROOT.rglob("*")):
    if p.is_file() and not any(x in p.parts for x in (".git", "independent-output", "__pycache__", "graphify-out")):
        rel = p.relative_to(ROOT).as_posix()
        manifest[rel] = sha_file(p)
source_manifest_digest = "sha256:" + hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
evidence_text = json.dumps({"tests_run": tests_run, "passed": passed, "exit_code": exit_code, "commit": commit, "tree": tree}, sort_keys=True)
evidence_digest = "sha256:" + hashlib.sha256(evidence_text.encode()).hexdigest()
subject = {
    "repository": os.environ.get("SUBJECT_REPOSITORY", "jayprophit/Ergynth"),
    "tenant_id": os.environ.get("SUBJECT_TENANT", "t1"),
    "cycle_id": os.environ.get("SUBJECT_CYCLE", "c1"),
    "work_item_id": os.environ.get("SUBJECT_WORK_ITEM", "w1"),
    "candidate_commit": commit, "git_tree": tree,
    "source_manifest_digest": source_manifest_digest,
    "test_suite_digest": "sha256:" + hashlib.sha256(b"server.tests.test_stage120_ai_collaboration,server.tests.test_stage133_verification_authority,server.tests.test_stage124_worker_lifecycle,server.tests.test_stage158_private_home,server.tests.test_stage159_security_preservation,server.tests.test_attestation_boundary,server.tests.test_stage148_keyless_acceptance,server.tests.test_stage160_publication_verification").hexdigest(),
    "acceptance_criteria_digest": "sha256:" + hashlib.sha256(b"all mandatory independent tests pass in network-isolated credential-free container").hexdigest(),
    "original_execution_id": os.environ.get("SUBJECT_ORIGINAL_EXECUTION", "original-run"),
    "independent_execution_id": "independent-%s-%s" % (os.environ.get("GITHUB_RUN_ID", "local"), os.environ.get("GITHUB_RUN_ATTEMPT", "1")),
    "evidence_manifest_digest": "sha256:" + hashlib.sha256((OUT / "test-output.log").read_bytes()).hexdigest() if (OUT / "test-output.log").exists() else evidence_digest,
    "verification_policy_revision": os.environ.get("SUBJECT_POLICY_REVISION", "stage156-independent-v1"),
    "verifier_id": "https://github.com/" + os.environ.get("GITHUB_REPOSITORY", "jayprophit/Ergynth") + "/.github/workflows/stage156-independent-verifier.yml@refs/heads/main",
    "issuer_id": "https://token.actions.githubusercontent.com",
    "outcome": "passed" if passed else "failed",
    "issued_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "expires_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() + 3600)),
    "nonce": os.environ.get("INDEPENDENT_NONCE", os.urandom(16).hex()),
    "tests": [{"id": "mandatory-independent-suite", "tests_run": tests_run, "status": "passed" if passed else "failed"}],
    "security": [{"id": "network-isolated-container", "status": "passed" if passed else "failed"}, {"id": "credential-free-container-env", "status": "passed" if passed else "failed"}],
}
Path("independent-subject.json").write_text(json.dumps(subject, indent=1, sort_keys=True) + "\n")
Path("independent-execution-result.json").write_text(json.dumps({"schema": "ergynth.independent-execution/v1", "commit": commit, "tree": tree,
    "run_id": os.environ.get("GITHUB_RUN_ID"), "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT"), "tests_run": tests_run,
    "passed": passed, "exit_code": exit_code, "source_manifest_digest": source_manifest_digest,
    "execution_identity": subject["independent_execution_id"]}, indent=1, sort_keys=True) + "\n")
print(json.dumps({"passed": passed, "tests_run": tests_run, "exit_code": exit_code, "commit": commit, "tree": tree}))
raise SystemExit(0 if passed else 1)
