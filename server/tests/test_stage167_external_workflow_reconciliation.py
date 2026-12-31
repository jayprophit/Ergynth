import hashlib, unittest
from server import external_workflow_reconciliation as ew

ARTIFACT = b"verified-artifact-bytes"
ART_DIGEST = "sha256:" + hashlib.sha256(ARTIFACT).hexdigest()

EXEC = {
    "repository": "jayprophit/Ergynth", "expected_commit": "a" * 64, "candidate_tree": "b" * 64,
    "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main", "workflow_sha": "c" * 64,
    "run_attempt": 1, "correlation_id": "corr-123", "external_run_id": "run-55",
    "required_jobs": ["app", "backend", "licence"],
}


def obs(**over):
    base = {
        "repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
        "workflow_sha": "c" * 64, "head_sha": "a" * 64, "head_tree": "b" * 64,
        "run_id": "run-55", "run_attempt": 1, "correlation_id": "corr-123",
        "status": "completed", "conclusion": "success",
        "jobs": [{"name": n, "conclusion": "success"} for n in EXEC["required_jobs"]],
        "artifacts": {"result.json": ART_DIGEST},
    }
    base.update(over); return base


def run(**over):
    base = {"repository": "jayprophit/Ergynth", "workflow_id": "ci.yml", "workflow_ref": "refs/heads/main",
            "workflow_sha": "c" * 64, "head_sha": "a" * 64, "head_tree": "b" * 64,
            "correlation_id": "corr-123", "run_id": "run-91", "run_attempt": 1}
    base.update(over); return base


class ExternalWorkflowReconciliationTests(unittest.TestCase):
    def loader(self, _name):
        return ARTIFACT

    def test_exact_success_with_loaded_artifact_bytes_confirmed(self):
        out = ew.reconcile_external_observation(EXEC, obs(), expected_artifacts={"result.json": ART_DIGEST},
                                                artifact_loader=self.loader)
        self.assertEqual(out["classification"], "confirmed_success")
        self.assertTrue(out["artifact_bytes_verified"])

    def test_artifact_digest_without_loader_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(), expected_artifacts={"result.json": ART_DIGEST})

    def test_loaded_artifact_bytes_mismatch_rejected_even_if_claim_matches(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(), expected_artifacts={"result.json": ART_DIGEST},
                                              artifact_loader=lambda n: b"tampered")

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

    def test_observation_for_different_bound_run_id_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(EXEC, obs(run_id="run-56"))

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

    def test_invalid_candidate_tree_rejected(self):
        bad = dict(EXEC); bad["candidate_tree"] = "Z" * 64
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.reconcile_external_observation(bad, obs())

    def test_ambiguous_dispatch_recovers_single_exact_match(self):
        out = ew.select_ambiguous_dispatch_match(EXEC, [run()])
        self.assertTrue(out["matched"])
        self.assertEqual(out["classification"], "recovered_external_run")
        self.assertEqual(out["run_id"], "run-91")
        self.assertEqual(out["run_attempt"], 1)

    def test_ambiguous_dispatch_multiple_matches_rejected(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.select_ambiguous_dispatch_match(EXEC, [run(), run(run_id="run-92")])

    def test_empty_search_is_uncertain_not_confirmed_non_dispatch(self):
        out = ew.select_ambiguous_dispatch_match(EXEC, [])
        self.assertFalse(out["matched"])
        self.assertEqual(out["classification"], "pending_or_uncertain")

    def test_nonmatching_search_is_uncertain_unless_window_authoritatively_complete(self):
        out = ew.select_ambiguous_dispatch_match(EXEC, [run(head_sha="e" * 64)])
        self.assertEqual(out["classification"], "pending_or_uncertain")
        authoritative = ew.select_ambiguous_dispatch_match(EXEC, [], authoritative_window_complete=True)
        self.assertEqual(authoritative["classification"], "confirmed_no_dispatch")

    def test_correlation_identifier_required(self):
        no_corr = dict(EXEC); no_corr.pop("correlation_id")
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.select_ambiguous_dispatch_match(no_corr, [])

    def test_missing_or_none_run_id_rejected_not_stringified(self):
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.select_ambiguous_dispatch_match(EXEC, [run(run_id=None)])
        with self.assertRaises(ew.ExternalReconciliationError):
            ew.select_ambiguous_dispatch_match(EXEC, [run(run_id="None")])

    def test_workflow_revision_and_attempt_enforced_in_dispatch_matching(self):
        out = ew.select_ambiguous_dispatch_match(EXEC, [run(workflow_sha="e" * 64)])
        self.assertFalse(out["matched"])
        out2 = ew.select_ambiguous_dispatch_match(EXEC, [run(run_attempt=2)])
        self.assertFalse(out2["matched"])


if __name__ == "__main__":
    unittest.main()
