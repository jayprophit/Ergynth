import hashlib, json, os, sys, tempfile, time, unittest
from server import ai_collaboration as ac, collaboration_controller as ctrl, db, keyless_acceptance as ka, verification_authority as va
from server.tests.test_stage146_attestation_adapter import FakeRunner, entry


class KeylessAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.ghbin = os.path.join(self.td.name, "gh");
        with open(self.ghbin, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(self.ghbin, 0o700); self.gh_sha = hashlib.sha256(b"#!/bin/sh\n").hexdigest(); self.path = os.path.join(self.td.name, "k.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "keyless acceptance", reviewer_id="rev", executor_id="exec", idempotency_key="k1")
        ctrl.start(self.c, "t1", self.cyc["id"])
        self.wi = ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering", "instruction": "x", "requirement_ids": []})
        self.c.execute("UPDATE collaboration_work_items SET status='completed' WHERE id=?", (self.wi,)); self.c.commit()
        self.digest = "sha256:" + "f" * 64
        ac.record_evidence(self.c, "t1", self.cyc["id"], kind="worker_result", reference="docs/e.json", digest=self.digest)
        content = json.dumps({"decision": "approve", "instructions": ["ok"], "findings": [], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        ctrl.record_review_outcome(self.c, "t1", self.cyc["id"], outcome="ACCEPTED", payload={"content": content}, provider_id="p", model_id="m", reviewer_id="rev")
        self.binding = dict(repository="jayprophit/Ergynth", work_item_id=self.wi, candidate_commit="a" * 64, git_tree="b" * 64,
            source_manifest_digest="sha256:" + "c" * 64, test_suite_digest="sha256:" + "d" * 64,
            acceptance_criteria_digest="sha256:" + "e" * 64, original_execution_id="run-1",
            evidence_manifest_digest=self.digest, verification_policy_revision="policy-v1", producer_id="exec")
        va.record_candidate_binding(self.c, "t1", self.cyc["id"], work_item_id=self.wi, repository=self.binding["repository"],
            candidate_commit=self.binding["candidate_commit"], git_tree=self.binding["git_tree"],
            source_manifest_digest=self.binding["source_manifest_digest"], test_suite_digest=self.binding["test_suite_digest"],
            acceptance_criteria_digest=self.binding["acceptance_criteria_digest"], original_execution_id="run-1",
            evidence_manifest_digest=self.digest, verification_policy_revision="policy-v1", producer_id="exec")
        self.subject = dict(self.binding, tenant_id="t1", cycle_id=self.cyc["id"], independent_execution_id="indep-1",
            verifier_id="https://github.com/jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml@refs/heads/main", issuer_id="https://token.actions.githubusercontent.com", outcome="passed", issued_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), expires_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time()+3600)),
            nonce="a" * 24, tests=[{"id": "t1", "status": "passed"}], security=[{"id": "s1", "status": "passed"}])
        self.subject_path = os.path.join(self.td.name, "subject.json")
        with open(self.subject_path, "w") as f: json.dump(self.subject, f)
        self.policy = {"repository": "jayprophit/Ergynth", "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
            "signer_revision": "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b",
            "allowed_issuers": ["https://token.actions.githubusercontent.com"], "allowed_runner_environments": ["github-hosted"], "subject_digest": "placeholder",
            "verifier_id": "https://github.com/jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml@refs/heads/main", "issuer_id": "https://token.actions.githubusercontent.com", "required_tests": ["t1"], "required_security": ["s1"], "policy_revision": "policy-v1", "gh_path": self.ghbin, "gh_sha256": self.gh_sha, "expected_run_invocation_uri": "https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1", "expected_predicate_type": "https://slsa.dev/provenance/v1"}

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def test_keyless_attested_acceptance_reaches_independent_state_and_rejects_tamper(self):
        ka.register_independent_execution(self.c, 't1', self.cyc['id'], work_item_id=self.wi, repository=self.binding['repository'], candidate_commit=self.binding['candidate_commit'], git_tree=self.binding['git_tree'], original_execution_id='run-1', independent_execution_id='indep-1', workflow_id='stage143-keyless-verifier', workflow_ref='refs/heads/main', workflow_sha=self.policy['signer_revision'], run_id='52244422401', run_attempt='1', run_invocation_uri='https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1', policy_revision='policy-v1', evidence_digest=self.digest)
        runner = FakeRunner([entry()])
        out = ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                                 policy=self.policy, runner=runner, env={"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"})
        self.assertTrue(out["accepted"]); self.assertEqual(out["cycle"]["status"], "completed")
        self.assertEqual(out["cycle"]["acceptance_status"], "independently_verified")
        with self.assertRaises(va.VerificationError):
            ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                               policy=self.policy, runner=runner, env={"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"})


if __name__ == "__main__": unittest.main()
