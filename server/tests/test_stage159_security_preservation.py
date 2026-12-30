import hashlib, json, os, tempfile, unittest
from pathlib import Path
from server import attestation_verifier as av
from server.tests.test_stage146_attestation_adapter import FakeCompleted, entry


class _DupRunner:
    def __call__(self, argv, **kw):
        return FakeCompleted('[{"a":1,"a":2}]')


class SecurityPreservationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ghbin = os.path.join(self.td.name, "gh")
        with open(self.ghbin, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(self.ghbin, 0o700)
        self.path = os.path.join(self.td.name, "subject.json")
        with open(self.path, "wb") as fh:
            fh.write(b'{"ok":true}')
        self.digest = "sha256:" + hashlib.sha256(b'{"ok":true}').hexdigest()
        self.policy = {
            "repository": "jayprophit/Ergynth",
            "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
            "signer_revision": "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b",
            "allowed_issuers": ["https://token.actions.githubusercontent.com"],
            "allowed_runner_environments": ["github-hosted"],
            "subject_digest": self.digest,
            "gh_path": self.ghbin,
            "gh_sha256": hashlib.sha256(b"#!/bin/sh\n").hexdigest(),
            "expected_run_invocation_uri": "https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1",
            "expected_predicate_type": "https://slsa.dev/provenance/v1",
        }

    def tearDown(self):
        self.td.cleanup()

    def _verify(self, entries, policy=None):
        class Runner:
            def __call__(self, argv, **kw):
                return FakeCompleted(json.dumps(entries))
        return av.verify_attestation(self.path, policy=policy or self.policy, runner=Runner(),
                                     env={"PATH": "/bin", "GH_TOKEN": "x", "HOME": "/tmp"})

    def test_duplicate_json_keys_rejected(self):
        with self.assertRaises(av.AttestationError):
            av.verify_attestation(self.path, policy=self.policy, runner=_DupRunner(),
                                  env={"PATH": "/bin", "GH_TOKEN": "x", "HOME": "/tmp"})

    def test_untrusted_runner_environment_rejected(self):
        with self.assertRaises(av.AttestationError):
            self._verify([entry(cert={"runnerEnvironment": "self-hosted"})])

    def test_untrusted_workflow_path_within_protected_repository_rejected(self):
        with self.assertRaises(av.AttestationError):
            self._verify([entry(cert={"subjectAlternativeName": "https://github.com/jayprophit/Ergynth/.github/workflows/untrusted-other.yml@refs/heads/main"})])

    def test_signer_workflow_outside_repository_rejected(self):
        bad = dict(self.policy)
        bad["signer_workflow"] = "attacker/Other/.github/workflows/stage143-keyless-verifier.yml"
        with self.assertRaises(av.AttestationError):
            self._verify([entry()], policy=bad)

    def test_predicate_type_mismatch_rejected(self):
        e = entry()
        import base64
        payload = base64.b64encode(json.dumps({"predicateType": "https://example.invalid/other"}).encode()).decode()
        e["attestation"]["bundle"]["dsseEnvelope"]["payload"] = payload
        with self.assertRaises(av.AttestationError):
            self._verify([e])

    def test_run_invocation_uri_mismatch_rejected(self):
        bad = dict(self.policy)
        bad["expected_run_invocation_uri"] = "https://github.com/jayprophit/Ergynth/actions/runs/1/attempts/1"
        with self.assertRaises(av.AttestationError):
            self._verify([entry()], policy=bad)

    def test_untrusted_issuer_rejected(self):
        with self.assertRaises(av.AttestationError):
            self._verify([entry(cert={"issuer": "https://evil.invalid"})])

    def test_trusted_gh_executable_digest_mismatch_rejected(self):
        bad = dict(self.policy)
        bad["gh_sha256"] = "0" * 64
        with self.assertRaises(av.AttestationError):
            self._verify([entry()], policy=bad)

    def test_invalid_policy_types_rejected(self):
        bad = dict(self.policy)
        bad["allowed_runner_environments"] = "github-hosted"
        with self.assertRaises(av.AttestationError):
            self._verify([entry()], policy=bad)


if __name__ == "__main__":
    unittest.main()
