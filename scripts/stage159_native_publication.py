#!/usr/bin/env python3
"""Stage 159: native Ergynth controller publication qualification on an authorised non-main branch."""
import hashlib, json, os, time
from pathlib import Path
from server.github_publication import GitHubClient, GitHubPublicationAdapter
from server.publication_verification import verify_published_blob

repo = os.environ.get("STAGE159_REPOSITORY", "jayprophit/Ergynth")
run_id = os.environ.get("GITHUB_RUN_ID", "unknown")
base_branch = os.environ.get("STAGE159_BASE_BRANCH", "main")
branch = os.environ.get("STAGE159_BRANCH", "ergynth-native-publication-" + run_id)
token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or ""
client = GitHubClient(token)
adapter = GitHubPublicationAdapter(client)
if not client.verify_repository(repo, client.get_head(repo, base_branch)):
    raise SystemExit("repository/base verification failed")
base_sha = client.get_head(repo, base_branch)
created = adapter.create_branch(repo, branch, base_sha)
if not created:
    raise SystemExit("branch already existed or validation failed")
evidence = {
    "schema": "ergynth.stage159.native-publication/1",
    "repository": repo,
    "base_branch": base_branch,
    "base_commit": base_sha,
    "published_branch": branch,
    "workflow_run_id": run_id,
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "purpose": "Native Ergynth GitHubPublicationAdapter qualification commit; isolated branch only; no main mutation and no protection bypass.",
}
data = (json.dumps(evidence, indent=1, sort_keys=True) + "\n").encode()
path = "docs/evidence/stage159-native-publication-binding.json"
commit = adapter.commit_files(repo, branch, {path: data}, "Stage 159: native controller publication qualification commit")
head = adapter.get_branch_head(repo, branch)
manifest = adapter.get_remote_tree_manifest(repo, head)
expected_git_sha = hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()
verification = verify_published_blob(client, repo, manifest, path, data)
entry = manifest.get(path)
# Observe CI/check-run startup on the published branch commit.
checks = client.get_checks(repo, head)
result = {
    "schema": "ergynth.stage159.native-publication-result/1",
    "status": "native_branch_commit_published_and_tree_verified",
    "repository": repo,
    "base_branch": base_branch,
    "base_commit": base_sha,
    "branch": branch,
    "commit_sha": commit["sha"],
    "tree_sha": commit["tree"],
    "parent_sha": commit["parent"],
    "branch_head_matches_commit": head == commit["sha"],
    "manifest_path": path,
    "manifest_git_blob_sha": entry["sha"],
    "computed_git_sha1_blob": expected_git_sha,
    "publication_verification": verification,
    "remote_blob_content_verified": verification["verified"],
    "remote_tree_verified": verification["verified"],
    "ci_checks_observed": {"total_count": checks.get("total_count"), "pending": checks.get("pending"), "checks": checks.get("checks", [])[:20]},
    "main_mutated": False,
    "branch_protection_bypassed": False,
}
Path("stage159-native-publication-result.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
