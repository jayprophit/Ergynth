from pathlib import Path
import base64, hashlib, json, os, tempfile, unittest
from server import attestation_verifier as av


class FakeCompleted:
    def __init__(self, stdout, returncode=0): self.stdout = stdout; self.stderr = ""; self.returncode = returncode


class FakeRunner:
    def __init__(self, entries): self.entries = entries; self.calls = []
    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return FakeCompleted(json.dumps(self.entries))


def entry(**over):
    cert = {
        "subjectAlternativeName": "https://github.com/jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml@refs/heads/main",
        "issuer": "https://token.actions.githubusercontent.com", "githubWorkflowSHA": "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b",
        "githubWorkflowRepository": "jayprophit/Ergynth", "sourceRepositoryURI": "https://github.com/jayprophit/Ergynth",
        "certificateIssuer": "CN=sigstore-intermediate,O=sigstore.dev", "runInvocationURI": "https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1",
        "runnerEnvironment": "github-hosted"}
    cert.update(over.pop("cert", {}))
    payload = base64.b64encode(json.dumps({"predicateType": "https://slsa.dev/provenance/v1"}).encode()).decode()
    return {"attestation": {"bundle": {"dsseEnvelope": {"payload": payload}}}, "verificationResult": {"mediaType": "application/vnd.dev.sigstore.verificationresult+json;version=0.1",
            "signature": {"certificate": cert}, "verifiedTimestamps": [{"type": "Tlog"}]}}


class AttestationAdapterTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.ghbin = os.path.join(self.td.name, "gh"); Path(self.ghbin).write_text("#!/bin/sh\n"); os.chmod(self.ghbin,0o700); self.gh_sha = hashlib.sha256(b"#!/bin/sh\n").hexdigest(); self.path = os.path.join(self.td.name, "verification-result.json")
        self.data = b'{"ok":true}'
        with open(self.path, "wb") as f: f.write(self.data)
        self.digest = "sha256:" + hashlib.sha256(self.data).hexdigest()
        self.policy = {"repository": "jayprophit/Ergynth",
            "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
            "signer_revision": "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b",
            "allowed_issuers": ["https://token.actions.githubusercontent.com"], "allowed_runner_environments": ["github-hosted"], "subject_digest": self.digest}

    def tearDown(self):
        self.td.cleanup()

    def test_valid_attestation_policy_and_fixed_argv(self):
        self.policy.update(gh_path=self.ghbin, gh_sha256=self.gh_sha, expected_run_invocation_uri="https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1", expected_predicate_type="https://slsa.dev/provenance/v1")
        runner = FakeRunner([entry()])
        out = av.verify_attestation(self.path, policy=self.policy, runner=runner, env={"PATH": "/bin", "GH_TOKEN": "x", "HOME": "/tmp"})
        self.assertTrue(out["verified"]); self.assertTrue(out["policy_verified"])
        self.assertEqual(out["entries"][0]["signer_revision"], self.policy["signer_revision"])
        argv = runner.calls[0]
        self.assertNotEqual(argv[0], self.ghbin)
        self.assertTrue(os.path.isabs(argv[0]))
        self.assertEqual(argv[1:3], ["attestation", "verify"])
        self.assertNotEqual(argv[3], self.path)
        self.assertFalse(os.path.exists(argv[3]))
        self.assertEqual(argv[4:], ["--repo", self.policy["repository"], "--signer-workflow",
                                     self.policy["signer_workflow"], "--format", "json"])
        self.assertFalse(os.path.exists(argv[0]))
        self.assertNotIn("shell=True", str(runner.calls))

    def test_rejects_wrong_revision_issuer_repo_workflow_subject_and_empty(self):
        self.policy.update(gh_path=self.ghbin, gh_sha256=self.gh_sha, expected_run_invocation_uri="https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1", expected_predicate_type="https://slsa.dev/provenance/v1")
        cases = [entry(cert={"githubWorkflowSHA": "0" * 40}), entry(cert={"issuer": "https://evil"}),
                 entry(cert={"githubWorkflowRepository": "other/repo", "sourceRepositoryURI": "https://github.com/other/repo"}),
                 entry(cert={"subjectAlternativeName": "https://github.com/jayprophit/Ergynth/.github/workflows/evil.yml@refs/heads/main"}),
                 entry(cert={"runnerEnvironment": "unexpected"})]
        for e in cases:
            with self.assertRaises(av.AttestationError):
                av.verify_attestation(self.path, policy=self.policy, runner=FakeRunner([e]), env={"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"})
        bad_policy = dict(self.policy, subject_digest="sha256:" + "0" * 64)
        with self.assertRaises(av.AttestationError):
            av.verify_attestation(self.path, policy=bad_policy, runner=FakeRunner([entry()]), env={"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"})
        with self.assertRaises(av.AttestationError):
            av.verify_attestation(self.path, policy=self.policy, runner=FakeRunner([]), env={"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"})
        with self.assertRaises(av.AttestationUnavailable):
            av.verify_attestation(self.path, policy=self.policy, runner=FakeRunner([entry()]), env={"PATH": "/bin", "HOME": "/tmp"})


if __name__ == "__main__": unittest.main()
