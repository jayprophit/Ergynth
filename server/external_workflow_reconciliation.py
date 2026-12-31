"""Exact external GitHub workflow operation binding and reconciliation (Stage 167 Batch B)."""
from __future__ import annotations
import re

_SHA = re.compile(r"^[0-9a-f]{40}$|^[0-9a-f]{64}$")


class ExternalReconciliationError(ValueError):
    pass


def _required_execution(execution):
    for key in ("repository", "expected_commit", "candidate_tree", "workflow_id", "workflow_ref", "required_jobs"):
        val = execution.get(key)
        if val is None or val == "":
            raise ExternalReconciliationError("execution missing " + key)
    if not isinstance(execution.get("required_jobs"), list) or not execution["required_jobs"]:
        raise ExternalReconciliationError("required_jobs must be non-empty list")
    if not _SHA.fullmatch(execution["expected_commit"]):
        raise ExternalReconciliationError("expected_commit must be canonical git object id")
    return execution


def reconcile_external_observation(execution, observation, *, expected_artifacts=None):
    """Validate one external workflow observation against exact durable execution binding.

    Returns a normalized classification; raises ExternalReconciliationError for malformed or
    mismatched evidence rather than accepting partial/foreign workflow results.
    """
    execution = _required_execution(execution)
    if not isinstance(observation, dict):
        raise ExternalReconciliationError("observation must be an object")
    required_match = {
        "repository": execution["repository"],
        "workflow_id": execution["workflow_id"],
        "workflow_ref": execution["workflow_ref"],
        "head_sha": execution["expected_commit"],
        "head_tree": execution["candidate_tree"],
    }
    for obs_key, exp_key in (("repository", "repository"), ("workflow_id", "workflow_id"),
                             ("workflow_ref", "workflow_ref"), ("head_sha", "expected_commit"),
                             ("head_tree", "candidate_tree")):
        if observation.get(obs_key) != execution.get(exp_key):
            raise ExternalReconciliationError("external observation mismatch: " + obs_key)
    if execution.get("workflow_sha") and observation.get("workflow_sha") != execution["workflow_sha"]:
        raise ExternalReconciliationError("external observation mismatch: workflow_sha")
    if execution.get("run_attempt") is not None and str(observation.get("run_attempt")) != str(execution["run_attempt"]):
        raise ExternalReconciliationError("external observation mismatch: run_attempt")
    run_id = observation.get("run_id")
    if run_id is None or str(run_id) != str(run_id).strip() or not str(run_id):
        raise ExternalReconciliationError("external run_id required")
    if execution.get("correlation_id") and observation.get("correlation_id") != execution["correlation_id"]:
        raise ExternalReconciliationError("external observation mismatch: correlation_id")
    status = observation.get("status")
    conclusion = observation.get("conclusion")
    if status not in ("queued", "in_progress", "completed"):
        raise ExternalReconciliationError("unsupported external status")
    if status != "completed":
        return {"classification": "pending", "run_id": str(run_id), "status": status}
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
        artifacts = observation.get("artifacts")
        if expected_artifacts:
            if not isinstance(artifacts, dict):
                raise ExternalReconciliationError("artifact digest map required")
            for name, expected_digest in expected_artifacts.items():
                if artifacts.get(name) != expected_digest:
                    raise ExternalReconciliationError("artifact digest mismatch: " + name)
        return {"classification": "confirmed_success", "run_id": str(run_id), "status": status,
                "conclusion": conclusion, "required_jobs_verified": True}
    return {"classification": "confirmed_failure", "run_id": str(run_id), "status": status,
            "conclusion": conclusion, "required_jobs_present": True}


def select_ambiguous_dispatch_match(execution, candidate_runs, *, correlation_id=None):
    """Resolve a lost-response external dispatch by exact identity. Never guess among multiple matches."""
    execution = _required_execution(execution)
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
                run.get("head_tree") == execution["candidate_tree"]):
            correlation = correlation_id or execution.get("correlation_id")
            if correlation is not None and run.get("correlation_id") != correlation:
                continue
            matches.append(run)
    if not matches:
        return {"matched": False, "classification": "confirmed_no_dispatch", "matches": []}
    if len(matches) != 1:
        raise ExternalReconciliationError("ambiguous external dispatch: multiple matching runs")
    run = matches[0]
    return {"matched": True, "classification": "recovered_external_run", "run_id": str(run.get("run_id")),
            "run_attempt": run.get("run_attempt"), "matches": 1}
