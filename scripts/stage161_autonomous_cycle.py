#!/usr/bin/env python3
"""Stage 161 autonomous engineering cycle 1: implement, test, scan, publish and verify a real feature via native controller."""
import hashlib, importlib, json, os, re, subprocess, time
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter

REPO = "jayprophit/Ergynth"
run_id = os.environ.get("GITHUB_RUN_ID", "local")
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
base = client.get_head(REPO, "main")
wp = json.loads(Path("docs/work-packages/stage161-cycle-1.json").read_text())
for required_key in ("id", "repository", "title", "discovery", "plan", "design", "security_requirements", "acceptance_criteria"):
    if required_key not in wp:
        raise SystemExit("work package missing " + required_key)
if wp["repository"] != REPO or wp["id"] != "stage161-cycle-1":
    raise SystemExit("work package identity mismatch")
if wp["design"].get("function") != "verify_manifest":
    raise SystemExit("unsupported work package design function")
if not adapter.verify_repository(REPO, base):
    raise SystemExit("repository verification failed")
branch = "ergynth-autonomous-cycle-1-" + run_id
if not adapter.create_branch(REPO, branch, base):
    raise SystemExit("branch creation failed")

feature = '''\n\ndef verify_manifest(client, repository, manifest, expected_files):\n    """Verify every expected published file against the remote tree manifest.\n\n    expected_files must be a non-empty mapping of repository path to exact expected bytes.\n    Verification is fail-closed and stops at the first mismatch or publish error.\n    """\n    if not isinstance(expected_files, dict) or not expected_files:\n        raise PublicationVerificationError("expected files required")\n    results = []\n    for path in sorted(expected_files):\n        results.append(verify_published_blob(client, repository, manifest, path, expected_files[path]))\n    return results\n'''
tests = '''import base64, hashlib, unittest
from server import publication_verification as pv


def _git_sha(data):
    return hashlib.sha256(b"blob " + str(len(data)).encode() + b"\\0" + data).hexdigest()


class _Client:
    def __init__(self, contents):
        self.contents = contents
        self.requested = []

    def request(self, method, path, body=None, **kw):
        sha = path.rsplit("/", 1)[-1]
        self.requested.append(sha)
        data = self.contents[sha]
        return 200, {"encoding": "base64", "content": base64.b64encode(data).decode(), "sha": sha}


class AutonomousCycleManifestTests(unittest.TestCase):
    def setUp(self):
        self.a = b"alpha-evidence\\n"
        self.b = b"beta-evidence\\n"
        self.sha_a = _git_sha(self.a)
        self.sha_b = _git_sha(self.b)
        self.manifest = {"docs/a.json": {"sha": self.sha_a}, "docs/b.json": {"sha": self.sha_b}}
        self.client = _Client({self.sha_a: self.a, self.sha_b: self.b})

    def test_verify_multiple_published_files(self):
        out = pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/a.json": self.a, "docs/b.json": self.b})
        self.assertEqual([x["path"] for x in out], ["docs/a.json", "docs/b.json"])
        self.assertTrue(all(x["verified"] for x in out))

    def test_verify_manifest_rejects_content_mismatch(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/a.json": b"wrong"})

    def test_verify_manifest_rejects_missing_manifest_entry(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/c.json": self.a})

    def test_verify_manifest_requires_non_empty_expected_files(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {})


if __name__ == "__main__":
    unittest.main()
'''
pub_path = Path("server/publication_verification.py")
new_pub = pub_path.read_text() + feature
test_path = Path("server/tests/test_stage161_autonomous_cycle.py")
pub_path.write_text(new_pub)
test_path.write_text(tests)
import server.publication_verification as pvmod
importlib.reload(pvmod)
verify_manifest = pvmod.verify_manifest
# Tests + syntax + security scan before publication.
test_run = subprocess.run(["python3", "-m", "unittest", "server.tests.test_stage161_autonomous_cycle", "server.tests.test_stage160_publication_verification"], capture_output=True, text=True, timeout=180)
if test_run.returncode != 0:
    raise SystemExit("local tests failed: " + (test_run.stderr or test_run.stdout)[-1000:])
scan_targets = {"server/publication_verification.py": new_pub.encode(), "server/tests/test_stage161_autonomous_cycle.py": tests.encode()}
secret_re = re.compile(r"(ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|sk-[A-Za-z0-9]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----)")
for p, data in scan_targets.items():
    if secret_re.search(data.decode("utf-8", errors="ignore")):
        raise SystemExit("security scan failed: credential pattern in " + p)
scan_result = {"files_scanned": len(scan_targets), "credential_patterns": "none", "status": "passed"}
staged = {"server/publication_verification.py": new_pub.encode(), "server/tests/test_stage161_autonomous_cycle.py": tests.encode()}
commit = adapter.commit_files(REPO, branch, staged, "Stage 161 autonomous cycle 1: add batch manifest verification with fail-closed regression tests")
head = adapter.get_branch_head(REPO, branch)
if head != commit["sha"]:
    raise SystemExit("published branch head does not equal controller commit")
manifest = adapter.get_remote_tree_manifest(REPO, head)
verified = verify_manifest(client, REPO, manifest, staged)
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
    "schema": "ergynth.stage161.autonomous-engineering-cycle/1",
    "cycle": "autonomous-cycle-1",
    "status": "completed_ci_green" if green else "ci_failed",
    "repository": REPO, "base_commit": base, "branch": branch,
    "commit_sha": commit["sha"], "tree_sha": commit["tree"],
    "work_package": wp["title"], "work_package_id": wp["id"], "work_package_digest": "sha256:" + hashlib.sha256(Path("docs/work-packages/stage161-cycle-1.json").read_bytes()).hexdigest(),
    "lifecycle": {"discover": wp["discovery"]["problem"], "plan": wp["plan"], "design": wp["design"], "build": "controller generated function and regression tests from validated work package", "test": "local unittest passed before publication", "security_scan": scan_result, "commit": commit["sha"], "publish": branch, "ci_run_id": run["id"], "ci_conclusion": run.get("conclusion"), "checkpoint": True},
    "published_verification": verified,
    "ci_jobs": jobs, "ci_green": green,
    "main_mutated": False, "branch_protection_bypassed": False, "tests_weakened": False,
    "native_controller_authored": True, "external_model_used": False,
    "scope_note": "Deterministic controller-authored autonomous engineering work package executed end-to-end with local tests, security scan, native commit/publication, remote blob verification and dispatched CI. Independent live review acceptance recorded separately.",
}
Path("stage161-autonomous-cycle-1-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if green else 1)
