"""Real Linux enforcement and API/SQLite tests. Certificate output is a fixture."""
import concurrent.futures
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from server import attestation_verifier as av, keyless_acceptance as ka
from server.tests import test_stage140_acceptance_api as api_fixture
from server.tests.test_stage146_attestation_adapter import entry


class GuardTests(unittest.TestCase):
    def launch(self, code, timeout=3):
        return av._run_gh([sys.executable, "-I", "-c", code],
                          runner=subprocess.run, timeout=timeout, env={})

    def test_no_fork_or_new_session_descendants(self):
        code = """
import os, subprocess, sys
for action in (os.fork, lambda: subprocess.Popen([sys.executable, '-c', 'pass'], start_new_session=True)):
    try:
        action()
    except PermissionError:
        print('denied')
    else:
        os._exit(1)
"""
        self.assertEqual(self.launch(code), "denied\ndenied\n")

    def test_combined_stream_limit(self):
        with patch.object(av, "MAX_OUTPUT", 8):
            self.assertEqual(self.launch("import os;os.write(1,b'1234');os.write(2,b'5678')"), "1234")
            for counts in [(9,0),(0,9),(5,4)]:
                with self.subTest(counts=counts), self.assertRaisesRegex(av.AttestationError, "bound"):
                    self.launch("import os;os.write(1,b'x'*%d);os.write(2,b'x'*%d)" % counts)

    def test_timeout_reaps_child(self):
        with tempfile.TemporaryDirectory() as directory:
            pid = Path(directory, 'pid')
            with self.assertRaisesRegex(av.AttestationError, "timed out"):
                self.launch(f"import os,time;open('{pid}','w').write(str(os.getpid()));time.sleep(20)", 1)
            with self.assertRaises(ProcessLookupError):
                os.kill(int(pid.read_text()), 0)

    def test_seals_cover_both_descriptors(self):
        for executable in (False, True):
            with av.guard.sealed(io.BytesIO(b'123'), 3, hashlib.sha256(b'123').hexdigest(), executable=executable) as fd:
                os.fchmod(fd, 0o700)
                with self.assertRaises(PermissionError):
                    os.pwrite(fd, b'9', 0)
                with self.assertRaises(PermissionError):
                    os.ftruncate(fd, 0)
                self.assertEqual(os.pread(fd, 3, 0), b'123')
            with self.assertRaises(OSError):
                os.fstat(fd)

    def test_limits_and_mismatched_snapshot(self):
        for size, digest in [(2, hashlib.sha256(b'123').hexdigest()), (3, '0'*64)]:
            with self.assertRaises(ValueError), av.guard.sealed(io.BytesIO(b'123'), size, digest):
                self.fail("unsafe snapshot yielded")

    def test_invalid_utf8_and_exit(self):
        for code in ("import os;os.write(1,bytes([255]))", "raise SystemExit(9)"):
            with self.assertRaises(av.AttestationError):
                self.launch(code)


class ApiTests(unittest.TestCase):
    setUp = api_fixture.AcceptanceApiTests.setUp
    tearDown = api_fixture.AcceptanceApiTests.tearDown
    call = api_fixture.AcceptanceApiTests.call

    def prepare(self):
        cid, s = api_fixture.AcceptanceApiTests.prepare(self)
        self.route = "/ai-collaboration/cycles/" + cid + "/accept-attestation"
        self.file = Path(self.td.name, "subject.json")
        self.cli = Path(self.td.name, "gh")
        cert = entry()["verificationResult"]["signature"]["certificate"]
        s.update(verifier_id=cert["subjectAlternativeName"], issuer_id=cert["issuer"],
                 tests=[dict(id="unit", status="passed")], security=[dict(id="security", status="passed")])
        self.file.write_text(json.dumps(s))
        self.subject = s
        self.cert = cert
        self.conn = self.database.connect()
        self.addCleanup(self.conn.close)
        self.config = dict(repository=s["repository"], signer_workflow=s["verifier_id"].split("@")[0].removeprefix("https://github.com/"),
            signer_revision=cert["githubWorkflowSHA"], allowed_issuers=[s["issuer_id"]], allowed_runner_environments=["github-hosted"],
            verifier_id=s["verifier_id"], issuer_id=s["issuer_id"], required_tests=["unit"], required_security=["security"],
            policy_revision="policy-v1", gh_path=str(self.cli), expected_predicate_type="https://slsa.dev/provenance/v1")
        self.enterContext(patch.dict(os.environ, ERGYNTH_EVIDENCE_ROOT=self.td.name, GH_TOKEN="fixture"))
        self.install(entry())

    def install(self, *results):
        self.cli.write_text("#!/bin/sh\nprintf '%s' '" + json.dumps(results) + "'\n")
        self.cli.chmod(0o700)
        self.config["gh_sha256"] = hashlib.sha256(self.cli.read_bytes()).hexdigest()
        os.environ["ERGYNTH_KEYLESS_POLICY_JSON"] = json.dumps(self.config)

    def register(self):
        s = self.subject
        ka.register_independent_execution(self.conn,s["tenant_id"],s["cycle_id"],
            **{k:s[k] for k in ("repository","work_item_id","candidate_commit","git_tree","original_execution_id","independent_execution_id")},
            workflow_id="stage143-keyless-verifier", workflow_ref="refs/heads/main", workflow_sha=self.config["signer_revision"],
            run_id="52244422401",run_attempt="1",run_invocation_uri=self.cert["runInvocationURI"],
            policy_revision="policy-v1",evidence_digest=s["evidence_manifest_digest"])

    def post(self, name="subject.json", **args):
        return self.call("POST", self.route, {"subject_path":name}, **args)[0]

    def test_permissions_paths_and_replay(self):
        self.prepare()
        self.assertEqual(self.post(token="bad"),401)
        self.assertEqual(self.post(),422)
        self.register()
        _, other = self.call("POST","/auth/register",dict(email="alt@example.com",password="correct horse battery",tenant_name="Two"))
        self.assertIn(self.post(token=other["data"]["token"]), (404,422))
        self.conn.execute("UPDATE users SET role='viewer' WHERE email='owner@example.com'")
        self.conn.commit()
        self.assertEqual(self.post(),403)
        self.conn.execute("UPDATE users SET role='owner' WHERE email='owner@example.com'")
        self.conn.commit()
        self.file.with_name("link").symlink_to(self.file)
        for name in ("../subject.json", "link", str(self.file)):
            self.assertEqual(self.post(name),422)
        self.assertEqual(self.post(),200)
        self.assertEqual(self.post(),422)

    def test_claims_and_substitution(self):
        self.prepare()
        self.register()
        for results in ([entry(),entry()], [entry(cert={"issuer":"other"})],
                        [entry(cert={"runInvocationURI":self.cert["runInvocationURI"]+"0"})],
                        [entry(cert={"subjectAlternativeName":self.cert["subjectAlternativeName"]+"2"})]):
            self.install(*results)
            self.assertEqual(self.post(),422)
        self.install(entry())
        for field in ("candidate_commit","original_execution_id","independent_execution_id","git_tree"):
            self.file.write_text(json.dumps(dict(self.subject, **{field:"changed"})))
            self.assertEqual(self.post(),422)
        self.assertEqual(self.conn.execute("SELECT count(*) FROM collaboration_verification_receipts").fetchone()[0],0)

    def test_execution_change_at_verification(self):
        self.prepare()
        self.register()
        run = av._run_gh
        def change(*args,**kwargs):
            result = run(*args,**kwargs)
            self.conn.execute("UPDATE collaboration_independent_executions SET run_attempt='2'")
            self.conn.commit()
            return result
        with patch.object(av, "_run_gh", change):
            self.assertEqual(self.post(),422)
        self.assertEqual(self.conn.execute("SELECT status FROM collaboration_independent_executions").fetchone()[0],"registered")

    def test_concurrent_consumption(self):
        self.prepare()
        self.register()
        barrier = threading.Barrier(2,timeout=10)
        run = av._run_gh
        def sync(*args,**kwargs):
            result = run(*args,**kwargs)
            barrier.wait()
            return result
        with patch.object(av,"_run_gh",sync), concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(sorted(pool.map(lambda _:self.post(),range(2))),[200,422])
        self.assertEqual(self.conn.execute("SELECT count(*) FROM collaboration_verification_receipts").fetchone()[0],1)
