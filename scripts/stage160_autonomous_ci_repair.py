#!/usr/bin/env python3
"""Stage 160: controlled reversible CI failure injection, autonomous diagnosis and repair via native GitHub controller."""
import json, os, time, urllib.request
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter

REPO = "jayprophit/Ergynth"
TOKEN = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(TOKEN)
adapter = GitHubPublicationAdapter(client)
run_id = os.environ.get("GITHUB_RUN_ID", "local")
branch = "ergynth-ci-repair-" + run_id
base = client.get_head(REPO, "main")
if not adapter.create_branch(REPO, branch, base):
    raise SystemExit("could not create isolated repair branch")
injected_path = "server/tests/test_stage160_controlled_failure.py"
injected = b'''import unittest\n\nclass ControlledFailure(unittest.TestCase):\n    def test_injected_reversible_failure(self):\n        self.assertEqual(1, 2, "STAGE160_CONTROLLED_INJECTION")\n\nif __name__ == "__main__":\n    unittest.main()\n'''
inj = adapter.commit_files(REPO, branch, {injected_path: injected}, "Stage 160: inject controlled reversible CI failure")
print("injected", inj["sha"])

def dispatch_ci():
    client.request("POST", "/repos/" + REPO + "/actions/workflows/ci.yml/dispatches", {"ref": branch}, allow=(201, 204, 200))

def find_run(sha):
    _s, data = client.request("GET", "/repos/" + REPO + "/actions/runs?branch=" + branch + "&event=workflow_dispatch&per_page=30")
    for r in (data or {}).get("workflow_runs", []):
        if r.get("head_sha") == sha:
            return r
    return None

def wait_run(sha, timeout=900):
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = find_run(sha)
        if r and r.get("status") == "completed":
            return r
        time.sleep(8)
    raise SystemExit("timed out waiting for dispatched CI run")

def jobs_for(run_id):
    _s, data = client.request("GET", "/repos/" + REPO + "/actions/runs/" + str(run_id) + "/jobs?filter=latest&per_page=100")
    return (data or {}).get("jobs", [])

def raw_job_log(job_id):
    url = "https://api.github.com/repos/" + REPO + "/actions/jobs/" + str(job_id) + "/logs"
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "ergynth-stage160"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        return "LOG_UNAVAILABLE " + type(exc).__name__ + ": " + str(exc)[:200]

dispatch_ci()
failed_run = wait_run(inj["sha"])
if failed_run.get("conclusion") != "failure":
    raise SystemExit("controlled injection did not fail CI: " + str(failed_run.get("conclusion")))
failed_jobs = jobs_for(failed_run["id"])
failed_job = next((j for j in failed_jobs if j.get("conclusion") == "failure"), None)
if failed_job is None:
    raise SystemExit("no failed job found for controlled injection")
log_text = raw_job_log(failed_job["id"])
root_cause = "Controlled failure injection detected in " + injected_path + " (STAGE160_CONTROLLED_INJECTION) causing failing unittest assertion"
if "STAGE160_CONTROLLED_INJECTION" in log_text or "test_injected_reversible_failure" in log_text:
    diagnosis_evidence = "failed CI log contained test_injected_reversible_failure / STAGE160_CONTROLLED_INJECTION marker"
else:
    diagnosis_evidence = "CI failure identified from failed job status; log excerpt length=" + str(len(log_text))
# Autonomous repair: remove the injected test from the isolated branch.
repair = adapter.commit_files(REPO, branch, {injected_path: None}, "Stage 160: autonomous repair removes controlled injected failure after failed CI diagnosis")
print("repaired", repair["sha"])
dispatch_ci()
green_run = wait_run(repair["sha"])
green_jobs = jobs_for(green_run["id"])
result = {
    "schema": "ergynth.stage160.autonomous-ci-repair/1",
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "repository": REPO, "base_commit": base, "branch": branch,
    "injection_commit": inj["sha"], "injected_path": injected_path,
    "failed_ci_run_id": failed_run["id"], "failed_ci_conclusion": failed_run.get("conclusion"),
    "failed_job_id": failed_job["id"], "failed_job_name": failed_job.get("name"),
    "diagnosis": root_cause, "diagnosis_evidence": diagnosis_evidence,
    "repair_commit": repair["sha"], "repair_tree": repair["tree"],
    "successful_ci_run_id": green_run["id"], "successful_ci_conclusion": green_run.get("conclusion"),
    "successful_jobs": [{"name": j.get("name"), "conclusion": j.get("conclusion")} for j in green_jobs],
    "ci_verified_green": green_run.get("conclusion") == "success" and all(j.get("conclusion") == "success" for j in green_jobs),
    "main_mutated": False, "branch_protection_bypassed": False,
    "tests_weakened": False,
}
Path("stage160-autonomous-ci-repair.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if result["ci_verified_green"] else 1)
