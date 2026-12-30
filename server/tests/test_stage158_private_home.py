import hashlib, json, os, stat, tempfile, unittest
from pathlib import Path
from server import attestation_verifier as av
from server.tests.test_stage146_attestation_adapter import FakeCompleted, entry


class PrivateGhHomeTests(unittest.TestCase):
    def test_home_is_private_existing_and_removed_after_success(self):
        with av._private_gh_home() as home:
            self.assertTrue(os.path.isdir(home))
            self.assertEqual(stat.S_IMODE(os.stat(home).st_mode), 0o700)
            self.assertNotEqual(home, "/nonexistent")
            marker = os.path.join(home, "marker")
            with open(marker, "w") as f:
                f.write("private")
        self.assertFalse(os.path.exists(home))

    def test_home_removed_when_body_raises(self):
        captured = {}
        with self.assertRaises(RuntimeError):
            with av._private_gh_home() as home:
                captured["home"] = home
                with open(os.path.join(home, "marker"), "w") as f:
                    f.write("failure-path")
                raise RuntimeError("verification failure")
        self.assertFalse(os.path.exists(captured["home"]))

    def test_concurrent_invocations_get_distinct_private_homes(self):
        with av._private_gh_home() as a:
            with av._private_gh_home() as b:
                self.assertNotEqual(a, b)
                self.assertEqual(stat.S_IMODE(os.stat(a).st_mode), 0o700)
                self.assertEqual(stat.S_IMODE(os.stat(b).st_mode), 0o700)
                self.assertTrue(os.path.isdir(a) and os.path.isdir(b))
            self.assertFalse(os.path.exists(b))
            self.assertTrue(os.path.isdir(a))
        self.assertFalse(os.path.exists(a))


class _CapturingRunner:
    def __init__(self, fail=False):
        self.fail = fail
        self.env = None
        self.home = None

    def __call__(self, argv, **kw):
        self.env = dict(kw.get("env") or {})
        self.home = self.env.get("HOME")
        assert self.home and os.path.isdir(self.home)
        assert stat.S_IMODE(os.stat(self.home).st_mode) == 0o700
        if self.fail:
            return FakeCompleted("", returncode=1)
        return FakeCompleted(json.dumps([entry()]))


class VerifyAttestationHomeIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.gh = os.path.join(self.td.name, "gh")
        with open(self.gh, "w") as fh:
            fh.write("#!/bin/sh\n")
        os.chmod(self.gh, 0o700)
        self.subject = os.path.join(self.td.name, "subject.json")
        with open(self.subject, "wb") as fh:
            fh.write(b'{"ok":true}')
        digest = "sha256:" + hashlib.sha256(b'{"ok":true}').hexdigest()
        self.policy = {
            "repository": "jayprophit/Ergynth",
            "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
            "signer_revision": "226a30cfdf6cf3304a7f34cc375ef00925f1940d17d265eb31c16da0f1cabe9b",
            "allowed_issuers": ["https://token.actions.githubusercontent.com"],
            "allowed_runner_environments": ["github-hosted"],
            "subject_digest": digest,
            "gh_path": self.gh,
            "gh_sha256": hashlib.sha256(b"#!/bin/sh\n").hexdigest(),
            "expected_run_invocation_uri": "https://github.com/jayprophit/Ergynth/actions/runs/52244422401/attempts/1",
            "expected_predicate_type": "https://slsa.dev/provenance/v1",
        }

    def tearDown(self):
        self.td.cleanup()

    def test_real_verify_path_uses_private_clean_env_and_cleans_on_success(self):
        runner = _CapturingRunner()
        out = av.verify_attestation(self.subject, policy=self.policy, runner=runner,
                                    env={"PATH": "/bin", "GH_TOKEN": "token-value", "HOME": "/tmp", "UNRELATED_SECRET": "must-not-leak"})
        self.assertTrue(out["verified"])
        self.assertEqual(set(runner.env), {"PATH", "GH_TOKEN", "HOME", "GH_PROMPT_DISABLED", "GH_NO_UPDATE_NOTIFIER"})
        self.assertEqual(runner.env["PATH"], "/usr/bin:/bin")
        self.assertEqual(runner.env["GH_TOKEN"], "token-value")
        self.assertEqual(runner.env["GH_PROMPT_DISABLED"], "1")
        self.assertEqual(runner.env["GH_NO_UPDATE_NOTIFIER"], "1")
        self.assertNotEqual(runner.home, "/nonexistent")
        self.assertNotIn("UNRELATED_SECRET", runner.env)
        self.assertFalse(os.path.exists(runner.home))

    def test_real_verify_path_cleans_private_home_when_runner_fails(self):
        runner = _CapturingRunner(fail=True)
        with self.assertRaises(av.AttestationError):
            av.verify_attestation(self.subject, policy=self.policy, runner=runner, env={"PATH": "/bin", "GH_TOKEN": "x", "HOME": "/tmp"})
        self.assertTrue(runner.home)
        self.assertFalse(os.path.exists(runner.home))


if __name__ == "__main__":
    unittest.main()
