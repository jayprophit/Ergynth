"""Fail-closed Stage 156 artifact selection and provenance validation for Stage 157."""
import hashlib
import json
import re
import stat
import sys
import zipfile
from pathlib import Path

WORKFLOW = ".github/workflows/stage156-independent-verifier.yml"
NAME = "stage156-attested-subject"
MAX_BYTES = 20 * 1024 * 1024
SHA = re.compile(r"[0-9a-f]{64}")
DIGEST = re.compile(r"sha256:[0-9a-f]{64}")
FILES = {"independent-subject.json", "independent-execution-result.json", "test-output.log"}


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "duplicate JSON key")
        result[key] = value
    return result


def load(path):
    return json.loads(Path(path).read_bytes(), object_pairs_hook=unique_pairs)


def valid_number(value):
    return type(value) is int and value > 0


def select_run(listing, repo):
    runs = listing.get("workflow_runs")
    require(isinstance(runs, list) and len(runs) == 1, "expected exactly one returned main run")
    run = runs[0]
    require(run.get("head_branch") == "main" and run.get("path") == WORKFLOW
            and run.get("status") == "completed" and run.get("conclusion") == "success"
            and run.get("event") in {"push", "workflow_dispatch"}
            and run.get("repository", {}).get("full_name") == repo
            and run.get("head_repository", {}).get("full_name") == repo
            and valid_number(run.get("repository", {}).get("id"))
            and run["repository"]["id"] == run["head_repository"].get("id")
            and valid_number(run.get("id")) and valid_number(run.get("run_attempt"))
            and isinstance(run.get("head_sha"), str) and SHA.fullmatch(run["head_sha"]),
            "untrusted Stage 156 run")
    return run


def select_artifact(listing, run):
    artifacts = [a for a in listing.get("artifacts", []) if a.get("name") == NAME]
    require(len(artifacts) == 1, "missing or ambiguous attested artifact")
    artifact = artifacts[0]
    identity = artifact.get("workflow_run", {})
    repo_id = run["repository"]["id"]
    require(valid_number(artifact.get("id")) and artifact.get("expired") is False
            and valid_number(artifact.get("size_in_bytes"))
            and artifact["size_in_bytes"] <= MAX_BYTES
            and isinstance(artifact.get("digest"), str) and DIGEST.fullmatch(artifact["digest"])
            and identity.get("id") == run["id"] and identity.get("head_sha") == run["head_sha"]
            and identity.get("head_branch") == "main"
            and identity.get("repository_id") == repo_id and identity.get("head_repository_id") == repo_id,
            "untrusted Stage 156 artifact metadata")
    return artifact


def validate_bundle(run, artifact, commit, comparison, archive, controller_sha, repo, dest):
    require(SHA.fullmatch(controller_sha) and commit.get("sha") == run["head_sha"]
            and SHA.fullmatch(commit.get("tree", {}).get("sha", ""))
            and comparison.get("status") in {"ahead", "identical"}
            and comparison.get("behind_by") == 0
            and comparison.get("base_commit", {}).get("sha") == run["head_sha"]
            and comparison.get("merge_base_commit", {}).get("sha") == run["head_sha"],
            "Stage 156 commit is not an ancestor of the exact main controller commit")
    archive = Path(archive)
    require(archive.stat().st_size == artifact["size_in_bytes"]
            and archive.stat().st_size <= MAX_BYTES
            and "sha256:" + hashlib.sha256(archive.read_bytes()).hexdigest() == artifact["digest"],
            "artifact bytes do not match selected metadata")
    with zipfile.ZipFile(archive) as z:
        infos = z.infolist()
        require(len(infos) == len(FILES) and {i.filename for i in infos} == FILES
                and all(not i.is_dir() and not stat.S_ISLNK(i.external_attr >> 16) for i in infos)
                and sum(i.file_size for i in infos) <= MAX_BYTES, "unsafe or incomplete artifact archive")
        data = {name: z.read(name) for name in FILES}
    subject = json.loads(data["independent-subject.json"], object_pairs_hook=unique_pairs)
    receipt = json.loads(data["independent-execution-result.json"], object_pairs_hook=unique_pairs)
    execution = f"independent-{run['id']}-{run['run_attempt']}"
    tree = commit["tree"]["sha"]
    require(subject.get("repository") == repo and subject.get("candidate_commit") == run["head_sha"]
            and subject.get("git_tree") == tree and subject.get("independent_execution_id") == execution
            and subject.get("verifier_id") == f"https://github.com/{repo}/{WORKFLOW}@refs/heads/main"
            and subject.get("evidence_manifest_digest") == "sha256:" + hashlib.sha256(data["test-output.log"]).hexdigest()
            and receipt.get("commit") == run["head_sha"] and receipt.get("tree") == tree
            and receipt.get("run_id") == str(run["id"]) and receipt.get("run_attempt") == str(run["run_attempt"])
            and receipt.get("execution_identity") == execution and receipt.get("passed") is True
            and type(receipt.get("exit_code")) is int and receipt["exit_code"] == 0
            and receipt.get("source_manifest_digest") == subject.get("source_manifest_digest"),
            "artifact subject or execution receipt differs from trusted run binding")
    dest = Path(dest)
    dest.mkdir(exist_ok=False)
    for name, value in data.items():
        (dest / name).write_bytes(value)
    binding = {"repository": repo, "candidate_commit": run["head_sha"], "git_tree": tree,
               "run_id": str(run["id"]), "run_attempt": str(run["run_attempt"]),
               "artifact_id": artifact["id"], "artifact_digest": artifact["digest"],
               "controller_commit": controller_sha, "independent_execution_id": execution,
               "subject_digest": "sha256:" + hashlib.sha256(data["independent-subject.json"]).hexdigest()}
    (dest / "trusted-run-binding.json").write_text(json.dumps(binding, sort_keys=True) + "\n")


def main(args):
    mode, repo, listing = args[:3]
    run = select_run(load(listing), repo)
    if mode == "run":
        print(run["id"], run["head_sha"], run["run_attempt"])
        return
    artifact = select_artifact(load(args[3]), run)
    if mode == "artifact":
        print(artifact["id"])
        return
    require(mode == "validate" and len(args) == 9, "invalid validation invocation")
    validate_bundle(run, artifact, load(args[4]), load(args[5]), args[6], args[7], repo, args[8])


if __name__ == "__main__":
    main(sys.argv[1:])
