import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from scripts import stage157_artifact_binding as a


class Stage157ArtifactBindingTests(unittest.TestCase):
    REPO = "jayprophit/Ergynth"
    COMMIT = "a" * 64
    TREE = "b" * 64
    CONTROLLER = "c" * 64

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.run = dict(id=123, run_attempt=2, head_branch="main", head_sha=self.COMMIT,
                        path=a.WORKFLOW, status="completed", conclusion="success", event="workflow_dispatch",
                        repository={"full_name": self.REPO, "id": 42},
                        head_repository={"full_name": self.REPO, "id": 42})
        self.subject = dict(repository=self.REPO, candidate_commit=self.COMMIT, git_tree=self.TREE,
                            independent_execution_id="independent-123-2",
                            verifier_id=f"https://github.com/{self.REPO}/{a.WORKFLOW}@refs/heads/main",
                            evidence_manifest_digest=self.digest(b"log"),
                            source_manifest_digest="sha256:" + "d" * 64)
        self.receipt = dict(commit=self.COMMIT, tree=self.TREE, run_id="123", run_attempt="2",
                            execution_identity="independent-123-2", passed=True, exit_code=0,
                            source_manifest_digest=self.subject["source_manifest_digest"])
        self.commit = {"sha": self.COMMIT, "tree": {"sha": self.TREE}}
        self.compare = {"status": "ahead", "behind_by": 0, "base_commit": {"sha": self.COMMIT},
                        "merge_base_commit": {"sha": self.COMMIT}}

    @staticmethod
    def digest(data):
        return "sha256:" + hashlib.sha256(data).hexdigest()

    def package(self, extra=None):
        archive = self.root / "artifact.zip"
        with zipfile.ZipFile(archive, "w") as z:
            z.writestr("independent-subject.json", json.dumps(self.subject))
            z.writestr("independent-execution-result.json", json.dumps(self.receipt))
            z.writestr("test-output.log", b"log")
            if extra:
                z.writestr(extra, "unsafe")
        artifact = dict(id=456, name=a.NAME, expired=False, size_in_bytes=archive.stat().st_size,
                        digest=self.digest(archive.read_bytes()),
                        workflow_run=dict(id=123, head_branch="main", head_sha=self.COMMIT,
                                          repository_id=42, head_repository_id=42))
        return archive, artifact

    def validate(self, archive, artifact):
        run = a.select_run({"workflow_runs": [self.run]}, self.REPO)
        picked = a.select_artifact({"artifacts": [artifact]}, run)
        a.validate_bundle(run, picked, self.commit, self.compare, archive,
                          self.CONTROLLER, self.REPO, self.root / "out")

    def test_production_workflows_main_only_even_manual_dispatch(self):
        workflows = Path(__file__).resolve().parents[2] / ".github" / "workflows"
        stage156 = (workflows / "stage156-independent-verifier.yml").read_text()
        stage157 = (workflows / "stage157-production-acceptance.yml").read_text()
        for source in (stage156, stage157):
            self.assertIn("  push:\n    branches: [main]\n    paths:", source)
            self.assertIn("  workflow_dispatch:", source)
        for source, job in ((stage156, "independent-reproduction"),
                            (stage156, "keyless-attestation"),
                            (stage157, "controller-acceptance")):
            self.assertIn(f"  {job}:\n    if: github.ref == 'refs/heads/main'\n", source)
        self.assertIn("    needs: independent-reproduction", stage156)
        self.assertIn("runs?branch=main&status=success&per_page=1", stage157)

    def test_exact_main_run_candidate_tree_and_attempt_bind(self):
        archive, artifact = self.package()
        self.validate(archive, artifact)
        binding = a.load(self.root / "out" / "trusted-run-binding.json")
        self.assertEqual(binding["run_attempt"], "2")
        self.assertEqual(binding["candidate_commit"], self.COMMIT)
        self.assertEqual(binding["git_tree"], self.TREE)
        self.assertEqual(binding["controller_commit"], self.CONTROLLER)
        self.assertEqual(binding["artifact_digest"], artifact["digest"])

    def test_reject_untrusted_branch_repository_run_state_and_workflow(self):
        for key, value in [("head_branch", "untrusted"), ("head_repository", {"full_name": "fork/Ergynth", "id": 99}),
                           ("status", "in_progress"), ("conclusion", "failure"), ("path", "another.yml"),
                           ("event", "pull_request"), ("head_sha", "f"*40), ("run_attempt", True)]:
            with self.subTest(key=key):
                other = {**self.run, key: value}
                with self.assertRaises(ValueError):
                    a.select_run({"workflow_runs": [other]}, self.REPO)
        with self.assertRaises(ValueError):
            a.select_run({"workflow_runs": []}, self.REPO)

    def test_reject_missing_ambiguous_wrong_branch_expired_or_tampered_artifact(self):
        archive, artifact = self.package()
        for listing in [[], [artifact, artifact], [{**artifact, "expired": True}],
                        [{**artifact, "workflow_run": {**artifact["workflow_run"], "head_branch": "untrusted"}}]]:
            with self.subTest(listing=listing):
                with self.assertRaises(ValueError):
                    a.select_artifact({"artifacts": listing}, self.run)
        archive.write_bytes(archive.read_bytes() + b"x")
        with self.assertRaises(ValueError):
            self.validate(archive, artifact)
        self.assertFalse((self.root/"out").exists())

    def test_reject_nonancestor_or_wrong_tree(self):
        archive, artifact = self.package()
        for compare in [{**self.compare, "status": "diverged"},
                        {**self.compare, "merge_base_commit": {"sha": "e"*64}}]:
            self.compare = compare
            with self.assertRaises(ValueError):
                self.validate(archive, artifact)
        self.compare = {"status": "ahead", "behind_by": 0, "base_commit":{"sha":self.COMMIT},
                        "merge_base_commit":{"sha":self.COMMIT}}
        self.commit["tree"]["sha"] = "e"*64
        with self.assertRaises(ValueError):
            self.validate(archive, artifact)

    def test_reject_forged_subject_and_receipt_attempt(self):
        original = copy.deepcopy(self.subject)
        for key, value in [("candidate_commit", "e"*64), ("git_tree", "e"*64),
                           ("independent_execution_id", "independent-123-1"),
                           ("evidence_manifest_digest", "sha256:"+"e"*64)]:
            self.subject = {**original, key:value}
            archive, artifact = self.package()
            with self.assertRaises(ValueError):
                self.validate(archive, artifact)
        self.subject = original
        self.receipt["run_attempt"] = "1"
        archive, artifact = self.package()
        with self.assertRaises(ValueError):
            self.validate(archive, artifact)

    def test_reject_unsafe_extra_file_before_writes(self):
        archive, artifact = self.package("../escape")
        with self.assertRaises(ValueError):
            self.validate(archive, artifact)
        self.assertFalse((self.root/"out").exists())
        self.assertFalse((self.root/"escape").exists())


if __name__ == "__main__":
    unittest.main()
