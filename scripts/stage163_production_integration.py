#!/usr/bin/env python3
"""B163-001: reconcile qualified Stage 162 trust-boundary files onto current main via native controller."""
import base64, hashlib, json, os, time
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter
from server.publication_verification import verify_published_blob

REPO = "jayprophit/Ergynth"
CANDIDATE = "0caf4fb6e177ab224478de7d93f2d98d2d4ad30c5b1e233b1340ab4132be73ee"
FILES = ["server/trust_boundary.py", "server/tests/test_stage162_trust_boundary.py"]
run_id = os.environ.get("GITHUB_RUN_ID", "local")
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
base = client.get_head(REPO, "main")
if not adapter.verify_repository(REPO, base):
    raise SystemExit("repository verification failed")
staged = {}
candidate_hashes = {}
for path in FILES:
    _s, data = client.request("GET", "/repos/" + REPO + "/contents/" + path + "?ref=" + CANDIDATE)
    if not isinstance(data, dict) or data.get("encoding") != "base64" or not isinstance(data.get("content"), str):
        raise SystemExit("could not read qualified candidate file " + path)
    raw = base64.b64decode(data["content"])
    staged[path] = raw
    candidate_hashes[path] = "sha256:" + hashlib.sha256(raw).hexdigest()
branch = "ergynth-production-integration-163-" + run_id
if not adapter.create_branch(REPO, branch, base):
    raise SystemExit("could not create integration branch")
commit = adapter.commit_files(REPO, branch, staged, "B163-001: integrate qualified Stage 162 trust-boundary implementation and tests onto current main")
head = adapter.get_branch_head(REPO, branch)
if head != commit["sha"]:
    raise SystemExit("integration branch head mismatch")
manifest = adapter.get_remote_tree_manifest(REPO, head)
verified = [verify_published_blob(client, REPO, manifest, p, d) for p, d in sorted(staged.items())]
# Dispatch CI on exact integration commit; workflow_dispatch does not mutate main.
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
    raise SystemExit("timed out waiting for integration CI")
_s, jd = client.request("GET", "/repos/" + REPO + "/actions/runs/" + str(run["id"]) + "/jobs?filter=latest&per_page=100")
jobs = [{"name": j.get("name"), "conclusion": j.get("conclusion")} for j in (jd or {}).get("jobs", [])]
green = run.get("conclusion") == "success" and bool(jobs) and all(j["conclusion"] == "success" for j in jobs)
pr = adapter.open_pull_request(REPO, branch, "main", "B163-001: integrate qualified Stage 162 trust-boundary candidate", "Reconciles exact qualified Stage 162 files onto current main. Candidate qualification preserved separately; merge remains governed.")
result = {
    "schema": "ergynth.stage163.production-integration/1",
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "repository": REPO, "qualified_candidate_commit": CANDIDATE, "current_main_base": base,
    "integration_branch": branch, "integration_commit": commit["sha"], "integration_tree": commit["tree"],
    "candidate_file_sha256": candidate_hashes,
    "published_verification": verified, "ci_run_id": run["id"], "ci_conclusion": run.get("conclusion"),
    "ci_jobs": jobs, "ci_green": green,
    "pull_request": {"number": pr["number"], "head": branch, "base": "main"},
    "production_integrated": False, "merge_authorised": False,
    "status": "integration_candidate_verified_pending_merge_governance" if green else "integration_ci_failed",
    "main_mutated": False, "branch_protection_bypassed": False,
}
Path("stage163-production-integration-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if green else 1)
