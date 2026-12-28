import base64, hashlib, json, os, stat, tempfile, unittest
from server import attestation_verifier as av

SAN = "https://github.com/jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml@refs/heads/main"
ISSUER = "https://token.actions.githubusercontent.com"
RUN_URI = "https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1"
REVISION = "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b"


class FakeCompleted:
    def __init__(self, stdout, returncode=0, stderr=""):
        self.stdout = stdout
        self.stderr = stderr
        self.returncode = returncode


class FakeRunner:
    def __init__(self, entries, returncode=0):
        self.entries = entries
        self.returncode = returncode
        self.calls = []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        return FakeCompleted(json.dumps(self.entries), returncode=self.returncode)


def entry(**over):
    cert = {
        "subjectAlternativeName": SAN,
        "issuer": ISSUER,
        "githubWorkflowSHA": REVISION,
        "githubWorkflowRepository": "jayprophit/Ergynth",
        "sourceRepositoryURI": "https://github.com/jayprophit/Ergynth",
        "certificateIssuer": "CN=sigstore-intermediate,O=sigstore.dev",
        "runInvocationURI": RUN_URI,
        "runnerEnvironment": "github-hosted",
    }
    cert.update(over.pop("cert", {}))
    payload = base64.b64encode(json.dumps({"predicateType": "https://slsa.dev/provenance/v1"}).encode()).decode()
    return {"attestation": {"bundle": {"dsseEnvelope": {"payload": payload}}},
            "verificationResult": {"mediaType": "application/vnd.dev.sigstore.verificationresult+json;version=0.1",
                                   "signature": {"certificate": cert}, "verifiedTimestamps": [{"type": "Tlog"}]}}


def make_gh(directory):
    ghbin = os.path.join(directory, "gh")
    with open(ghbin, "w") as fh:
        fh.write("#!/bin/sh\n")
    os.chmod(ghbin, 0o700)
    digest = "sha256:" + hashlib.sha256(open(ghbin, "rb").read()).hexdigest()
    return ghbin, digest


class AttestationAdapterTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ghbin, self.ghdigest = make_gh(self.td.name)
        self.path = os.path.join(self.td.name, "verification-result.json")
        self.data = b'{"ok":true}'
        with open(self.path, "wb") as f:
            f.write(self.data)
        self.digest = "sha256:" + hashlib.sha256(self.data).hexdigest()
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
            "subject_digest": self.digest,
        }
        self.env = {"PATH": "/bin", "GH_TOKEN": "x", "HOME": "/tmp"}

    def tearDown(self):
        self.td.cleanup()

    def verify(self, policy=None, runner=None, **kw):
        args = dict(policy=policy or self.policy, runner=runner or FakeRunner([entry()]), env=self.env,
                    expected_run_invocation_uri=RUN_URI)
        args.update(kw)
        return av.verify_attestation(self.path, **args)

    def test_valid_attestation_policy_and_fixed_argv(self):
        runner = FakeRunner([entry()])
        out = self.verify(runner=runner)
        self.assertTrue(out["verified"])
        self.assertTrue(out["policy_verified"])
        self.assertTrue(out["identities_certificate_derived"])
        self.assertEqual(out["verifier_id"], SAN)
        self.assertEqual(out["issuer_id"], ISSUER)
        self.assertEqual(out["entries"][0]["signer_revision"], REVISION)
        argv = runner.calls[0]
        self.assertEqual(argv[0], self.ghbin)
        self.assertEqual(argv[1:3], ["attestation", "verify"])
        snap = argv[3]
        self.assertNotEqual(snap, self.path)
        self.assertEqual(argv[4:], ["--repo", "jayprophit/Ergynth", "--signer-workflow",
                                    "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
                                    "--format", "json"])
        self.assertNotIn("shell", str(runner.calls))

    def test_snapshot_is_private_exact_and_removed(self):
        seen = {}

        def runner(argv, **kw):
            snap = argv[3]
            st = os.stat(snap)
            dst = os.stat(os.path.dirname(snap))
            seen["file_mode"] = stat.S_IMODE(st.st_mode)
            seen["dir_mode"] = stat.S_IMODE(dst.st_mode)
            seen["bytes"] = open(snap, "rb").read()
            seen["dir"] = os.path.dirname(snap)
            return FakeCompleted(json.dumps([entry()]))

        out = self.verify(runner=runner)
        self.assertTrue(out["verified"])
        self.assertEqual(seen["file_mode"] & 0o077, 0)
        self.assertEqual(seen["dir_mode"] & 0o077, 0)
        self.assertEqual(seen["bytes"], self.data)
        self.assertFalse(os.path.exists(seen["dir"]))

    def test_rejects_wrong_revision_issuer_repo_workflow_runner_predicate_and_empty(self):
        cases = [entry(cert={"githubWorkflowSHA": "0" * 40}),
                 entry(cert={"issuer": "https://evil"}),
                 entry(cert={"issuer": "https://token.actions.githubusercontent.com.evil"}),
                 entry(cert={"githubWorkflowRepository": "other/repo", "sourceRepositoryURI": "https://github.com/other/repo"}),
                 entry(cert={"subjectAlternativeName": "https://github.com/jayprophit/Ergynth/.github/workflows/evil.yml@refs/heads/main"}),
                 entry(cert={"runnerEnvironment": "unexpected"}),
                 entry(cert={"runInvocationURI": "https://github.com/jayprophit/Ergynth/actions/runs/1/attempts/1"})]
        for e in cases:
            with self.assertRaises(av.AttestationError):
                self.verify(runner=FakeRunner([e]))
        bad_pred = entry()
        bad_pred["attestation"]["bundle"]["dsseEnvelope"]["payload"] = base64.b64encode(
            json.dumps({"predicateType": "https://evil.example/predicate"}).encode()).decode()
        with self.assertRaises(av.AttestationError):
            self.verify(runner=FakeRunner([bad_pred]))
        with self.assertRaises(av.AttestationError):
            self.verify(policy=dict(self.policy, subject_digest="sha256:" + "0" * 64))
        with self.assertRaises(av.AttestationError):
            self.verify(runner=FakeRunner([]))
        with self.assertRaises(av.AttestationUnavailable):
            self.verify(env={"PATH": "/bin", "HOME": "/tmp"})

    def test_requires_expected_run_invocation_identity(self):
        with self.assertRaises(av.AttestationError):
            self.verify(expected_run_invocation_uri=None)
        with self.assertRaises(av.AttestationError):
            self.verify(expected_run_invocation_uri="")

    def test_certificate_derived_identities_must_match_protected_policy_and_agree(self):
        # policy verifier_id not equal to authenticated certificate SAN
        with self.assertRaises(av.AttestationError):
            self.verify(policy=dict(self.policy, verifier_id="https://github.com/jayprophit/Ergynth/.github/workflows/other.yml@refs/heads/main"))
        # policy issuer_id not equal to certificate issuer
        with self.assertRaises(av.AttestationError):
            self.verify(policy=dict(self.policy, issuer_id="https://evil.example"))
        # inconsistent identities across attestations
        other = entry(cert={"subjectAlternativeName": SAN.replace("stage143-keyless-verifier", "other-verifier")})
        with self.assertRaises(av.AttestationError):
            self.verify(runner=FakeRunner([entry(), other]))

    def test_duplicate_json_keys_rejected(self):
        def dup_runner(argv, **kw):
            raw = '{"a":1,"a":2}'
            return FakeCompleted(raw)
        with self.assertRaises(av.AttestationError):
            self.verify(runner=dup_runner)
        payload = base64.b64encode(b'{"predicateType":"https://slsa.dev/provenance/v1","predicateType":"https://slsa.dev/provenance/v1"}').decode()
        e = entry()
        e["attestation"]["bundle"]["dsseEnvelope"]["payload"] = payload
        with self.assertRaises(av.AttestationError):
            self.verify(runner=FakeRunner([e]))

    def test_executable_pinned_digest_and_replacement_protection(self):
        with self.assertRaises(av.AttestationError):
            self.verify(policy=dict(self.policy, gh_digest="sha256:" + "0" * 64))
        link = os.path.join(self.td.name, "gh-link")
        os.symlink(self.ghbin, link)
        with self.assertRaises(av.AttestationError):
            self.verify(policy=dict(self.policy, gh_path=link))
        with self.assertRaises(av.AttestationError):
            av.validate_protected_policy(dict(self.policy, gh_path="gh"))
        with self.assertRaises(av.AttestationError):
            av.validate_protected_policy(dict(self.policy, gh_digest=""))
        # verified descriptor identity rejects on-disk replacement after opening
        fd, identity = av._open_verified_executable(self.ghbin, self.ghdigest)
        os.close(fd)
        with open(self.ghbin, "a") as fh:
            fh.write("# replaced\n")
        with self.assertRaises(av.AttestationError):
            av._open_verified_executable(self.ghbin, self.ghdigest)

    def test_snapshot_mutation_during_verification_rejected(self):
        def mutating(argv, **kw):
            with open(argv[3], "wb") as fh:
                fh.write(b'{"ok":false}')
            return FakeCompleted(json.dumps([entry()]))
        with self.assertRaises(av.AttestationError):
            self.verify(runner=mutating)


if __name__ == "__main__":
    unittest.main()
