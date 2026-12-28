import hashlib, json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_controller as ctrl, db, keyless_acceptance as ka, verification_authority as va
from server.tests.test_stage146_attestation_adapter import (FakeRunner, ISSUER, REVISION, RUN_URI, SAN, entry, make_gh)


class KeylessAcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ghbin, self.ghdigest = make_gh(self.td.name)
        self.path = os.path.join(self.td.name, "k.db")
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
            verifier_id=SAN, issuer_id=ISSUER, outcome="passed", issued_at="2026-12-28T00:00:00Z",
            nonce="a" * 24, tests=[{"id": "t1", "status": "passed"}], security=[{"id": "s1", "status": "passed"}])
        self.subject_path = os.path.join(self.td.name, "subject.json")
        with open(self.subject_path, "w") as f: json.dump(self.subject, f)
        self.policy = {
            "repository": "jayprophit/Ergynth",
            "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
            "signer_revision": REVISION,
            "allowed_issuers": [ISSUER],
            "allowed_runner_environments": ["github-hosted"],
            "expected_predicate_type": "https://slsa.dev/provenance/v1",
            "gh_path": self.ghbin,
            "gh_digest": self.ghdigest,
            "verifier_id": SAN,
            "issuer_id": ISSUER,
            "required_tests": ["t1"],
            "required_security": ["s1"],
            "policy_revision": "policy-v2",
        }
        self.env = {"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"}

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def request(self, **over):
        args = dict(expected_independent_execution_id="indep-1", expected_run_invocation_uri=RUN_URI)
        args.update(over)
        return ka.request_independent_verification(self.c, "t1", self.cyc["id"], **args)

    def test_keyless_attested_acceptance_reaches_independent_state_and_rejects_replay(self):
        req = self.request()
        self.assertEqual(req["status"], "pending")
        out = ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                                 policy=self.policy, runner=FakeRunner([entry()]), env=self.env)
        self.assertTrue(out["accepted"]); self.assertEqual(out["cycle"]["status"], "completed")
        self.assertEqual(out["cycle"]["acceptance_status"], "independently_verified")
        self.assertEqual(out["verifier_id"], SAN); self.assertEqual(out["issuer_id"], ISSUER)
        self.assertEqual(out["identity_source"], "certificate")
        self.assertEqual(out["verification_request_id"], req["request_id"])
        row = self.c.execute("SELECT status FROM collaboration_verification_requests WHERE id=?", (req["request_id"],)).fetchone()
        self.assertEqual(row["status"], "consumed")
        with self.assertRaises(va.VerificationError):
            ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                               policy=self.policy, runner=FakeRunner([entry()]), env=self.env)

    def test_requires_persisted_verification_request(self):
        with self.assertRaises(va.VerificationError):
            ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                               policy=self.policy, runner=FakeRunner([entry()]), env=self.env)

    def test_mismatched_expected_independent_execution_identity_rejected(self):
        self.request(expected_independent_execution_id="indep-other")
        with self.assertRaises(va.VerificationError):
            ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=self.subject_path,
                                               policy=self.policy, runner=FakeRunner([entry()]), env=self.env)

    def test_existing_independent_execution_must_differ_from_original(self):
        with self.assertRaises(va.VerificationError):
            self.request(expected_independent_execution_id="run-1")

    def test_subject_identity_must_equal_certificate_derived_identity(self):
        self.request()
        bad_subject = dict(self.subject, verifier_id="https://github.com/jayprophit/Ergynth/.github/workflows/other.yml@refs/heads/main")
        bad_path = os.path.join(self.td.name, "bad-subject.json")
        with open(bad_path, "w") as f: json.dump(bad_subject, f)
        with self.assertRaises(va.VerificationError):
            ka.accept_with_keyless_attestation(self.c, "t1", self.cyc["id"], subject_path=bad_path,
                                               policy=self.policy, runner=FakeRunner([entry()]), env=self.env)

    def test_superseded_request_cannot_be_reused(self):
        first = self.request()
        second = self.request(expected_independent_execution_id="indep-2")
        self.assertNotEqual(first["request_id"], second["request_id"])
        row = self.c.execute("SELECT status FROM collaboration_verification_requests WHERE id=?", (first["request_id"],)).fetchone()
        self.assertEqual(row["status"], "superseded")

    def test_request_rejects_foreign_repository_run_uri(self):
        with self.assertRaises(va.VerificationError):
            self.request(expected_run_invocation_uri="https://github.com/other/repo/actions/runs/1/attempts/1")

    def test_protected_policy_loader_rejects_unknown_missing_and_unsafe_file(self):
        env = {"ERGYNTH_KEYLESS_POLICY_JSON": json.dumps(self.policy)}
        loaded = ka.load_protected_policy(env)
        self.assertEqual(loaded["policy_revision"], "policy-v2")
        with self.assertRaises(va.VerificationError):
            ka.load_protected_policy({"ERGYNTH_KEYLESS_POLICY_JSON": json.dumps(dict(self.policy, expected_run_invocation_uri=RUN_URI))})
        missing = dict(self.policy); missing.pop("gh_digest")
        with self.assertRaises(va.VerificationError):
            ka.load_protected_policy({"ERGYNTH_KEYLESS_POLICY_JSON": json.dumps(missing)})
        pfile = os.path.join(self.td.name, "policy.json")
        with open(pfile, "w") as f: json.dump(self.policy, f)
        os.chmod(pfile, 0o666)
        with self.assertRaises(va.VerificationError):
            ka.load_protected_policy({"ERGYNTH_KEYLESS_POLICY_FILE": pfile})
        os.chmod(pfile, 0o644)
        self.assertEqual(ka.load_protected_policy({"ERGYNTH_KEYLESS_POLICY_FILE": pfile})["repository"], "jayprophit/Ergynth")
        link = os.path.join(self.td.name, "policy-link.json")
        os.symlink(pfile, link)
        with self.assertRaises(va.VerificationError):
            ka.load_protected_policy({"ERGYNTH_KEYLESS_POLICY_FILE": link})


if __name__ == "__main__":
    unittest.main()
