"""Exact external GitHub workflow operation binding and reconciliation (Stage 168 remediation)."""
from __future__ import annotations
import hashlib, re

_SHA = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")
_SHA256_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")


class ExternalReconciliationError(ValueError):
    pass


def _is_git_oid(value):
    return isinstance(value, str) and bool(_SHA.fullmatch(value))


def _required_execution(execution):
    if not isinstance(execution, dict):
        raise ExternalReconciliationError("execution must be an object")
    for key in ("repository", "expected_commit", "candidate_tree", "workflow_id", "workflow_ref"):
        val = execution.get(key)
        if not isinstance(val, str) or not val.strip():
            raise ExternalReconciliationError("execution missing " + key)
    if not _is_git_oid(execution["expected_commit"]):
        raise ExternalReconciliationError("expected_commit must be canonical lowercase git object id")
    if not _is_git_oid(execution["candidate_tree"]):
        raise ExternalReconciliationError("candidate_tree must be canonical lowercase git object id")
    jobs = execution.get("required_jobs")
    if not isinstance(jobs, list) or not jobs or any(not isinstance(j, str) or not j.strip() for j in jobs) or len(set(jobs)) != len(jobs):
        raise ExternalReconciliationError("required_jobs must be unique non-empty strings")
    if "run_attempt" in execution:
        attempt = execution["run_attempt"]
        if isinstance(attempt, bool) or not isinstance(attempt, int) or attempt < 1:
            raise ExternalReconciliationError("execution run_attempt must be positive integer")
    return execution


def _normalize_run_id(value, name="run_id"):
    if isinstance(value, bool) or value is None:
        raise ExternalReconciliationError(name + " missing or invalid")
    text = str(value).strip()
    if not text or text.lower() == "none" or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,199}", text):
        raise ExternalReconciliationError(name + " must be a valid non-empty identifier")
    return text


def _normalize_attempt(value):
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ExternalReconciliationError("run_attempt must be positive integer")
    return value


def verify_downloaded_artifact(name, expected_digest, artifact_loader):
    if not callable(artifact_loader):
        raise ExternalReconciliationError("artifact bytes must be verified by a trusted loader")
    if not isinstance(expected_digest, str) or not _SHA256_DIGEST.fullmatch(expected_digest):
        raise ExternalReconciliationError("expected artifact digest must be canonical sha256")
    data = artifact_loader(name)
    if not isinstance(data, (bytes, bytearray)):
        raise ExternalReconciliationError("artifact loader must return bytes")
    actual = "sha256:" + hashlib.sha256(bytes(data)).hexdigest()
    if actual != expected_digest:
        raise ExternalReconciliationError("downloaded artifact digest mismatch: " + name)
    return actual


def reconcile_external_observation(execution, observation, *, expected_artifacts=None, artifact_loader=None):
    execution = _required_execution(execution)
    if not isinstance(observation, dict):
        raise ExternalReconciliationError("observation must be an object")
    for obs_key, exp_key in (("repository", "repository"), ("workflow_id", "workflow_id"),
                             ("workflow_ref", "workflow_ref"), ("head_sha", "expected_commit"),
                             ("head_tree", "candidate_tree")):
        if observation.get(obs_key) != execution.get(exp_key):
            raise ExternalReconciliationError("external observation mismatch: " + obs_key)
    if execution.get("workflow_sha") and observation.get("workflow_sha") != execution["workflow_sha"]:
        raise ExternalReconciliationError("external observation mismatch: workflow_sha")
    if execution.get("run_attempt") is not None:
        if _normalize_attempt(observation.get("run_attempt")) != execution["run_attempt"]:
            raise ExternalReconciliationError("external observation mismatch: run_attempt")
    run_id = _normalize_run_id(observation.get("run_id"))
    if execution.get("external_run_id") is not None and run_id != str(execution["external_run_id"]):
        raise ExternalReconciliationError("external observation run_id does not match bound execution run_id")
    if execution.get("correlation_id") and observation.get("correlation_id") != execution["correlation_id"]:
        raise ExternalReconciliationError("external observation mismatch: correlation_id")
    status = observation.get("status")
    conclusion = observation.get("conclusion")
    if status not in ("queued", "in_progress", "completed"):
        raise ExternalReconciliationError("unsupported external status")
    if status != "completed":
        return {"classification": "pending", "run_id": run_id, "status": status}
    if conclusion not in ("success", "failure", "cancelled", "timed_out", "action_required"):
        raise ExternalReconciliationError("unsupported completed conclusion")
    jobs = observation.get("jobs")
    if not isinstance(jobs, list):
        raise ExternalReconciliationError("jobs list required")
    job_map = {}
    for j in jobs:
        if not isinstance(j, dict) or not isinstance(j.get("name"), str) or not isinstance(j.get("conclusion"), str):
            raise ExternalReconciliationError("malformed job entry")
        if j["name"] in job_map:
            raise ExternalReconciliationError("duplicate job name: " + j["name"])
        job_map[j["name"]] = j["conclusion"]
    missing = [name for name in execution["required_jobs"] if name not in job_map]
    if missing:
        raise ExternalReconciliationError("required jobs missing: " + ",".join(missing))
    if conclusion == "success":
        bad = [name for name in execution["required_jobs"] if job_map.get(name) != "success"]
        if bad:
            raise ExternalReconciliationError("required jobs not successful: " + ",".join(bad))
        if expected_artifacts:
            if not isinstance(expected_artifacts, dict) or not expected_artifacts:
                raise ExternalReconciliationError("expected_artifacts must be non-empty map")
            artifacts = observation.get("artifacts")
            if not isinstance(artifacts, dict):
                raise ExternalReconciliationError("artifact digest map required")
            for name, expected_digest in expected_artifacts.items():
                actual = verify_downloaded_artifact(name, expected_digest, artifact_loader)
                if artifacts.get(name) != actual:
                    raise ExternalReconciliationError("reported artifact digest mismatch: " + name)
        return {"classification": "confirmed_success", "run_id": run_id, "status": status,
                "conclusion": conclusion, "required_jobs_verified": True,
                "artifact_bytes_verified": bool(expected_artifacts)}
    return {"classification": "confirmed_failure", "run_id": run_id, "status": status,
            "conclusion": conclusion, "required_jobs_present": True}


def select_ambiguous_dispatch_match(execution, candidate_runs, *, correlation_id=None,
                                    authoritative_window_complete=False):
    """Resolve a lost-response dispatch. Empty/incomplete searches are uncertain, never non-dispatch proof."""
    execution = _required_execution(execution)
    correlation = correlation_id if correlation_id is not None else execution.get("correlation_id")
    if not isinstance(correlation, str) or not correlation.strip():
        raise ExternalReconciliationError("durable correlation identifier required for ambiguous dispatch recovery")
    if not isinstance(candidate_runs, list):
        raise ExternalReconciliationError("candidate_runs must be list")
    matches = []
    for run in candidate_runs:
        if not isinstance(run, dict):
            continue
        if (run.get("repository") == execution["repository"] and
                run.get("workflow_id") == execution["workflow_id"] and
                run.get("workflow_ref") == execution["workflow_ref"] and
                run.get("head_sha") == execution["expected_commit"] and
                run.get("head_tree") == execution["candidate_tree"] and
                run.get("correlation_id") == correlation):
            if execution.get("workflow_sha") and run.get("workflow_sha") != execution["workflow_sha"]:
                continue
            if execution.get("run_attempt") is not None:
                try:
                    if _normalize_attempt(run.get("run_attempt")) != execution["run_attempt"]:
                        continue
                except ExternalReconciliationError:
                    continue
            matches.append(run)
    if not matches:
        if authoritative_window_complete is True:
            return {"matched": False, "classification": "confirmed_no_dispatch", "matches": 0}
        return {"matched": False, "classification": "pending_or_uncertain", "matches": 0,
                "note": "empty or incomplete workflow search cannot prove non-dispatch"}
    if len(matches) != 1:
        raise ExternalReconciliationError("ambiguous external dispatch: multiple matching runs")
    run = matches[0]
    run_id = _normalize_run_id(run.get("run_id"))
    attempt = _normalize_attempt(run.get("run_attempt"))
    return {"matched": True, "classification": "recovered_external_run", "run_id": run_id,
            "run_attempt": attempt, "matches": 1}
