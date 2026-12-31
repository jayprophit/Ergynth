import unittest
from server import external_workflow_reconciliation as ew

EXEC = {
    "repository": "jayprophit/Ergynth", "expected_commit": "a" * 64, "candidate_tree": "b" * 64,
    "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main", "workflow_sha": "c" * 64,
    "run_attempt": 1, "correlation_id": "corr-123",
    "required_jobs": ["app", "backend", "licence"],
}


def obs(**over):
    base = {
        "repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
        "workflow_sha": "c" * 64, "head_sha": "a" * 64, "head_tree": "b" * 64,
        "run_id": "run-55", "run_attempt": 1, "correlation_id": "corr-123",
        "status": "completed", "conclusion": "success",
        "jobs": [{"name": n, "conclusion": "success"} for n in EXEC["required_jobs"]],
        "artifacts": {"result.json": "sha256:" + "d" * 64},
    }
    base.update(over); return base


class ExternalWorkflowReconciliationTests(unittest.TestCase):
    def test_exact_success_with_artifacts_confirmed(self):
        out = ew.reconcile_external_observation(EXEC, obs(), expected_artifacts={"result.json": "sha256:" + "d" * 64})
        self.assertEqual(out["classification"], "confirmed_success")
        self.assertTrue(out["required_jobs_verified"])

    def test_pending_observation_returns_pending(self):
        out = ew.reconcile_external_observation(EXEC, obs(status="in_progress", conclusion=None, jobs=[]))
        self.assertEqual(out["classification"], "pending")

    def test_wrong_repository_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(repository="attacker/Other"))

    def test_wrong_commit_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(head_sha="e" * 64))

    def test_wrong_tree_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(head_tree="e" * 64))

    def test_wrong_workflow_revision_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(workflow_sha="e" * 64))

    def test_wrong_run_attempt_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(run_attempt=2))

    def test_correlation_mismatch_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(correlation_id="other"))

    def test_missing_required_job_rejected(self):
        jobs = [{"name": "app", "conclusion": "success"}]
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(jobs=jobs))

    def test_failed_required_job_rejected_even_if_aggregate_success(self):
        jobs = [{"name": n, "conclusion": "success"} for n in EXEC["required_jobs"]]
        jobs[1]["conclusion"] = "failure"
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(jobs=jobs))

    def test_failed_external_run_classified_failure(self):
        out = ew.reconcile_external_observation(EXEC, obs(conclusion="failure", jobs=[{"name": n, "conclusion": "success"} for n in EXEC["required_jobs"]]))
        self.assertEqual(out["classification"], "confirmed_failure")

    def test_artifact_digest_mismatch_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(), expected_artifacts={"result.json": "sha256:" + "f" * 64})

    def test_ambiguous_dispatch_recovers_single_exact_match(self):
        run = {"repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
               "head_sha": "a" * 64, "head_tree": "b" * 64, "correlation_id": "corr-123", "run_id": "42", "run_attempt": 1}
        out = ew.select_ambiguous_dispatch_match(EXEC, [run])
        self.assertTrue(out["matched"])
        self.assertEqual(out["classification"], "recovered_external_run")
        self.assertEqual(out["run_id"], "42")

    def test_ambiguous_dispatch_multiple_matches_rejected(self):
        run = {"repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
               "head_sha": "a" * 64, "head_tree": "b" * 64, "correlation_id": "corr-123", "run_id": "42", "run_attempt": 1}
        run2 = dict(run, run_id="43")
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.select_ambiguous_dispatch_match(EXEC, [run, run2])

    def test_ambiguous_dispatch_none_matches_confirmed_no_dispatch(self):
        run = {"repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
               "head_sha": "e" * 64, "head_tree": "b" * 64, "correlation_id": "corr-123", "run_id": "42"}
        out = ew.select_ambiguous_dispatch_match(EXEC, [run])
        self.assertFalse(out["matched"])
        self.assertEqual(out["classification"], "confirmed_no_dispatch")


if __name__ == "__main__":
    unittest.main()
