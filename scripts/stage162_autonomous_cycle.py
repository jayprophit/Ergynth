#!/usr/bin/env python3
"""Stage 162 autonomous engineering cycle 2: trust-boundary helper, tests, scan, native publication and CI."""
import hashlib, importlib, json, os, re, subprocess, time
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter
from server.publication_verification import verify_published_blob

REPO = "jayprophit/Ergynth"
run_id = os.environ.get("GITHUB_RUN_ID", "local")
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
base = client.get_head(REPO, "main")
wp_text = Path("docs/work-packages/stage162-cycle-2.json").read_text()
wp = json.loads(wp_text)
for key in ("id", "repository", "title", "discovery", "plan", "design", "security_requirements", "acceptance_criteria"):
    if key not in wp:
        raise SystemExit("work package missing " + key)
if wp["repository"] != REPO or wp["id"] != "stage162-cycle-2" or wp["design"].get("module") != "server/trust_boundary.py":
    raise SystemExit("work package identity/design mismatch")
if not adapter.verify_repository(REPO, base):
    raise SystemExit("repository verification failed")
branch = "ergynth-autonomous-cycle-2-" + run_id
if not adapter.create_branch(REPO, branch, base):
    raise SystemExit("branch creation failed")

module_text = '''"""Fail-closed controller/verifier trust-boundary checks."""
import hashlib, re

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class TrustBoundaryError(RuntimeError):
    pass


def verify_protected_digest(data, expected_sha256):
    if not isinstance(data, bytes):
        raise TrustBoundaryError("protected data must be bytes")
    if not isinstance(expected_sha256, str) or not _HEX64.fullmatch(expected_sha256):
        raise TrustBoundaryError("expected digest must be canonical lowercase SHA-256")
    actual = hashlib.sha256(bytes(data)).hexdigest()
    if actual != expected_sha256:
        raise TrustBoundaryError("protected bytes do not match expected digest")
    return {"verified": True, "sha256": actual, "bytes": len(data)}


def verify_identity_separation(controller_id, verifier_id):
    for name, value in (("controller_id", controller_id), ("verifier_id", verifier_id)):
        if not isinstance(value, str) or not value.strip():
            raise TrustBoundaryError(name + " must be a non-empty string")
    controller_id = controller_id.strip()
    verifier_id = verifier_id.strip()
    if controller_id == verifier_id:
        raise TrustBoundaryError("controller and verifier identities must be distinct")
    return {"separated": True, "controller_id": controller_id, "verifier_id": verifier_id}
'''
tests_text = '''import hashlib, unittest
from server import trust_boundary as tb


class TrustBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.data = b"protected-policy-v1\\n"
        self.digest = hashlib.sha256(self.data).hexdigest()

    def test_valid_digest_verified(self):
        out = tb.verify_protected_digest(self.data, self.digest)
        self.assertTrue(out["verified"])
        self.assertEqual(out["sha256"], self.digest)
        self.assertEqual(out["bytes"], len(self.data))

    def test_content_mismatch_rejected(self):
        with self.assertRaises(tb.TrustBoundaryError):
            tb.verify_protected_digest(self.data + b"x", self.digest)

    def test_noncanonical_or_malformed_digest_rejected(self):
        for bad in (self.digest.upper(), self.digest[:63], "z" * 64, "", None):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_protected_digest(self.data, bad)

    def test_non_bytes_rejected(self):
        for bad in ("text", bytearray(b"x"), memoryview(b"x"), 123, None):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_protected_digest(bad, self.digest)

    def test_identity_collision_rejected(self):
        with self.assertRaises(tb.TrustBoundaryError):
            tb.verify_identity_separation("controller-1", "controller-1")

    def test_empty_identity_rejected(self):
        for args in (("", "verifier"), ("controller", ""), ("   ", "v"), (None, "v")):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_identity_separation(*args)

    def test_valid_identity_separation_returned(self):
        out = tb.verify_identity_separation("controller-1", "verifier-1")
        self.assertTrue(out["separated"])
        self.assertEqual(out["controller_id"], "controller-1")
        self.assertEqual(out["verifier_id"], "verifier-1")


if __name__ == "__main__":
    unittest.main()
'''
Path("server/trust_boundary.py").write_text(module_text)
Path("server/tests/test_stage162_trust_boundary.py").write_text(tests_text)
tr = subprocess.run(["python3", "-m", "unittest", "server.tests.test_stage162_trust_boundary", "server.tests.test_stage160_publication_verification"], capture_output=True, text=True, timeout=180)
if tr.returncode != 0:
    raise SystemExit("local tests failed: " + (tr.stderr or tr.stdout)[-1000:])
staged = {"server/trust_boundary.py": module_text.encode(), "server/tests/test_stage162_trust_boundary.py": tests_text.encode()}
secret_re = re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
for p, data in staged.items():
    if secret_re.search(data.decode("utf-8", errors="ignore")):
        raise SystemExit("security scan failed: credential pattern in " + p)
scan_result = {"files_scanned": len(staged), "credential_patterns": "none", "status": "passed"}
commit = adapter.commit_files(REPO, branch, staged, "Stage 162 autonomous cycle 2: add controller/verifier trust-boundary checks with regression tests")
head = adapter.get_branch_head(REPO, branch)
if head != commit["sha"]:
    raise SystemExit("published branch head does not equal controller commit")
manifest = adapter.get_remote_tree_manifest(REPO, head)
verified = [verify_published_blob(client, REPO, manifest, p, d) for p, d in sorted(staged.items())]
client.request("POST", "/repos/" + REPO + "/actions/workflows/ci.yml/dispatches", {"ref": branch}, allow=(201, 204, 200))
deadline = time.time() + 900
run = None
while time.time() < deadline:
    _s, data = client.request("GET", "/repos/" + REPO + "/actions/runs?branch=" + branch + "&event=workflow_dispatch&per_page=30")
    run = next((r for r in (data or {}).get("workflow_runs", []) if r.get("head_sha") == commit["sha"]), None)
    if run and run.get("status") == "completed":
        break
    time.sleep(8)
if not run or run.get("status") != "completed":
    raise SystemExit("timed out waiting for autonomous cycle CI")
_s, jd = client.request("GET", "/repos/" + REPO + "/actions/runs/" + str(run["id"]) + "/jobs?filter=latest&per_page=100")
jobs = [{"name": j.get("name"), "conclusion": j.get("conclusion")} for j in (jd or {}).get("jobs", [])]
green = run.get("conclusion") == "success" and bool(jobs) and all(j["conclusion"] == "success" for j in jobs)
result = {
    "schema": "ergynth.stage162.autonomous-engineering-cycle/1", "cycle": "autonomous-cycle-2",
    "status": "completed_ci_green" if green else "ci_failed", "repository": REPO, "base_commit": base,
    "branch": branch, "commit_sha": commit["sha"], "tree_sha": commit["tree"],
    "work_package_id": wp["id"], "work_package": wp["title"],
    "work_package_digest": "sha256:" + hashlib.sha256(wp_text.encode()).hexdigest(),
    "lifecycle": {"discover": wp["discovery"]["problem"], "plan": wp["plan"], "design": wp["design"],
                  "build": "controller generated trust_boundary module and tests from validated work package",
                  "test": "local unittest passed before publication", "security_scan": scan_result,
                  "commit": commit["sha"], "publish": branch, "ci_run_id": run["id"], "ci_conclusion": run.get("conclusion"), "checkpoint": True},
    "published_verification": verified, "ci_jobs": jobs, "ci_green": green,
    "main_mutated": False, "branch_protection_bypassed": False, "tests_weakened": False, "native_controller_authored": True,
}
Path("stage162-autonomous-cycle-2-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if green else 1)
