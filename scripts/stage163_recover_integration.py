#!/usr/bin/env python3
"""B163-001 recovery: reconcile existing integration branch, CI and PR without duplicate side effects."""
import base64, hashlib, json, os, time, traceback
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter
from server.publication_verification import verify_published_blob

REPO = "jayprophit/Ergynth"
BRANCH = "ergynth-production-integration-163-52792061292"
CANDIDATE = "0caf4fb6e177ab224478de7d93f2d98d2d4ad30c5b1e233b1340ab4132be73ee"
FILES = ["server/trust_boundary.py", "server/tests/test_stage162_trust_boundary.py"]
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
result = {"schema": "ergynth.stage163.integration-recovery/1", "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "repository": REPO, "integration_branch": BRANCH, "qualified_candidate": CANDIDATE, "attempt_log": []}
try:
    result["attempt_log"].append("inspect_existing_branch")
    head = adapter.get_branch_head(REPO, BRANCH)
    commit_obj = client.request("GET", "/repos/" + REPO + "/git/commits/" + head)[1]
    parents = [p.get("sha") for p in commit_obj.get("parents", [])]
    tree_sha = (commit_obj.get("tree") or {}).get("sha")
    manifest = adapter.get_remote_tree_manifest(REPO, head)
    expected = {}
    for path in FILES:
        _s, data = client.request("GET", "/repos/" + REPO + "/contents/" + path + "?ref=" + CANDIDATE)
        raw = base64.b64decode(data["content"])
        expected[path] = raw
    verified = [verify_published_blob(client, REPO, manifest, p, d) for p, d in sorted(expected.items())]
    _s, runs = client.request("GET", "/repos/" + REPO + "/actions/runs?branch=" + BRANCH + "&per_page=30")
    ci = next((r for r in (runs or {}).get("workflow_runs", []) if r.get("head_sha") == head and r.get("status") == "completed"), None)
    if not ci:
        raise RuntimeError("no completed CI run found for existing integration commit")
    _s, jd = client.request("GET", "/repos/" + REPO + "/actions/runs/" + str(ci["id"]) + "/jobs?filter=latest&per_page=100")
    jobs = [{"name": j.get("name"), "conclusion": j.get("conclusion")} for j in (jd or {}).get("jobs", [])]
    required = {"app (vitest + vite build)", "bridge (python unittest)", "backend (server) + requirements registry", "licence gate (LIC-009)"}
    jobs_ok = bool(jobs) and required <= {j["name"] for j in jobs} and all(j["conclusion"] == "success" for j in jobs)
    _s, prs = client.request("GET", "/repos/" + REPO + "/pulls?state=open&head=jayprophit:" + BRANCH)
    if isinstance(prs, list) and prs:
        pr = {"number": prs[0]["number"], "state": "open", "head": BRANCH, "base": "main", "created": False}
    else:
        made = adapter.open_pull_request(REPO, BRANCH, "main", "B163-001: integrate qualified Stage 162 trust-boundary candidate",
                                         "Recovered reconciled integration from failed workflow 52792061292. Qualified candidate files verified against exact integration commit; CI jobs required exact names and all green. Merge governance remains separate.")
        pr = {"number": made["number"], "state": "open", "head": BRANCH, "base": "main", "created": True}
    result.update({
        "status": "recovered_integration_candidate_verified_pending_merge_governance" if jobs_ok else "recovered_ci_not_green",
        "integration_commit": head, "integration_tree": tree_sha, "parents": parents, "base_commit": parents[0] if parents else None,
        "qualified_file_sha256": {p: "sha256:" + hashlib.sha256(d).hexdigest() for p, d in expected.items()},
        "published_verification": verified,
        "ci_run": {"id": ci.get("id"), "conclusion": ci.get("conclusion"), "head_sha": ci.get("head_sha"), "jobs": jobs, "required_jobs_present_and_green": jobs_ok},
        "pull_request": pr, "production_integrated": False, "merge_authorised": False,
        "recovery_actions": ["reused existing integration branch", "reused existing integration commit", "reused existing CI run", "reused or created single PR"]})
    if not jobs_ok:
        raise RuntimeError("existing CI run does not have all required jobs green")
    code = 0
except Exception as exc:
    result.update({"status": "recovery_failed", "error": type(exc).__name__ + ": " + str(exc), "traceback_tail": traceback.format_exc()[-1500:]})
    code = 1
Path("stage163-integration-recovery-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(code)
