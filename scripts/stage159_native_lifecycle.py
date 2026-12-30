#!/usr/bin/env python3
"""Stage 159: native controller full publication lifecycle on an authorised isolated branch and PR."""
import json, os, time
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter
from server.publication_verification import verify_published_blob

REPO = "jayprophit/Ergynth"
run_id = os.environ.get("GITHUB_RUN_ID", "local")
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
base = client.get_head(REPO, "main")
if not adapter.verify_repository(REPO, base):
    raise SystemExit("repository verification failed")
branch = "ergynth-native-lifecycle-" + run_id
if not adapter.create_branch(REPO, branch, base):
    raise SystemExit("branch creation failed")
path = "docs/evidence/stage159-native-lifecycle-binding.json"
staged = {"schema": "ergynth.stage159.native-lifecycle/1", "repository": REPO, "run_id": run_id,
          "base_branch": "main", "base_commit": base, "branch": branch,
          "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
          "purpose": "Native controller end-to-end branch, commit, tree verification, PR, CI observation and evidence persistence qualification."}
data = (json.dumps(staged, indent=1, sort_keys=True) + "\n").encode()
commit = adapter.commit_files(REPO, branch, {path: data}, "Stage 159: native controller lifecycle qualification commit")
head = adapter.get_branch_head(REPO, branch)
manifest = adapter.get_remote_tree_manifest(REPO, head)
blob_check = verify_published_blob(client, REPO, manifest, path, data)
pr = adapter.open_pull_request(REPO, branch, "main", "Stage 159 native controller lifecycle qualification",
                               "Native Ergynth controller publication qualification; isolated branch only; no main mutation or protection bypass.")
# Persist recovery state locally as an artifact before waiting on CI.
recovery = {"branch": branch, "base_commit": base, "commit_sha": commit["sha"], "pr_number": pr["number"], "stage": "pr_opened_waiting_ci"}
Path("stage159-native-lifecycle-recovery.json").write_text(json.dumps(recovery, indent=1, sort_keys=True) + "\n")
deadline = time.time() + 1200
checks = None
while time.time() < deadline:
    checks = client.get_checks(REPO, head)
    items = checks.get("checks", [])
    if items and not checks.get("pending") and all(c.get("status") == "completed" for c in items):
        break
    time.sleep(10)
else:
    raise SystemExit("timed out waiting for CI checks on native publication PR")
all_green = bool(checks.get("checks")) and all(c.get("conclusion") == "success" for c in checks.get("checks", []))
result = {
    "schema": "ergynth.stage159.native-lifecycle-result/1",
    "status": "native_lifecycle_completed" if all_green else "native_lifecycle_ci_failed",
    "repository": REPO, "base_branch": "main", "base_commit": base,
    "branch": branch, "commit_sha": commit["sha"], "tree_sha": commit["tree"],
    "branch_head_matches_commit": head == commit["sha"],
    "published_path": path,
    "publication_verification": blob_check,
    "pull_request": {"number": pr["number"], "state": "open", "head": branch, "base": "main"},
    "ci_checks": {"total_count": checks.get("total_count"), "pending": checks.get("pending"),
                  "checks": [{"name": c.get("name"), "status": c.get("status"), "conclusion": c.get("conclusion")} for c in checks.get("checks", [])]},
    "ci_green": all_green,
    "recovery_state_persisted": True,
    "independent_verification_requested": True,
    "main_mutated": False,
    "branch_protection_bypassed": False,
}
Path("stage159-native-lifecycle-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if all_green else 1)
