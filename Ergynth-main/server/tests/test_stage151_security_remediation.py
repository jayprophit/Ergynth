"""Stage 151B adversarial regression tests: F002 F003 F004 F005 F007 F009 F011 + API integration."""
import hashlib, json, os, tempfile, threading, time, unittest
from server import api as api_mod, attestation_verifier as av, db, keyless_acceptance as ka, verification_authority as va
from server.tests.test_stage146_attestation_adapter import (FakeRunner, ISSUER, REVISION, RUN_URI, SAN, entry, make_gh)


class FakeProc:
    def __init__(self, stdout=None, stderr=None):
        self.stdout = stdout
        self.stderr = stderr
        self.pid = None
        self.returncode = None
        self.terminated = False
        self.killed = False

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def kill(self):
        self.killed = True
        self.returncode = -9


class BoundsAndCancellationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.td.cleanup()

    def test_f004_bounded_subject_read_rejects_oversize_empty_symlink_hardlink(self):
        big = os.path.join(self.td.name, "big.json")
        with open(big, "wb") as f:
            f.write(b"x" * 64)
        with self.assertRaises(av.AttestationError):
            av.read_subject_bounded(big, max_bytes=16)
        self.assertEqual(av.read_subject_bounded(big, max_bytes=64), b"x" * 64)
        empty = os.path.join(self.td.name, "empty.json")
        open(empty, "wb").close()
        with self.assertRaises(av.AttestationError):
            av.read_subject_bounded(empty)
        sym = os.path.join(self.td.name, "link.json")
        os.symlink(big, sym)
        with self.assertRaises(av.AttestationError):
            av.read_subject_bounded(sym)
        hard = os.path.join(self.td.name, "hard.json")
        os.link(big, hard)
        with self.assertRaises(av.AttestationError):
            av.read_subject_bounded(big)

    def test_f003_stream_bounds_and_timeout(self):
        r, w = os.pipe()
        os.write(w, b"hello")
        os.close(w)
        proc = FakeProc(stdout=r, stderr=None)
        proc.returncode = 0
        out, err = av._stream_process(proc, timeout=2.0, max_stdout=100, max_stderr=100)
        self.assertEqual(out, b"hello")
        self.assertEqual(err, b"")
        os.close(r)

        r, w = os.pipe()
        os.write(w, b"y" * 200)
        os.close(w)
        proc = FakeProc(stdout=r, stderr=None)
        proc.returncode = 0
        with self.assertRaises(av.AttestationError):
            av._stream_process(proc, timeout=2.0, max_stdout=100, max_stderr=100)
        os.close(r)

        r, w = os.pipe()
        proc = FakeProc(stdout=r, stderr=None)
        started = time.monotonic()
        with self.assertRaises(av.AttestationError):
            av._stream_process(proc, timeout=0.15, max_stdout=100, max_stderr=100)
        self.assertLess(time.monotonic() - started, 2.0)
        os.close(r)
        os.close(w)

        r, w = os.pipe()
        os.write(w, b"e" * 200)
        os.close(w)
        proc = FakeProc(stdout=None, stderr=r)
        proc.returncode = 0
        with self.assertRaises(av.AttestationError):
            av._stream_process(proc, timeout=2.0, max_stdout=1000, max_stderr=100)
        os.close(r)

    def test_f003_fake_runner_output_bounds(self):
        with self.assertRaises(av.AttestationError):
            av._run_gh(["gh"], runner=lambda argv, **kw: type("P", (), {"stdout": "z" * 50, "stderr": "", "returncode": 0})(),
                       max_stdout=10)
        with self.assertRaises(av.AttestationError):
            av._run_gh(["gh"], runner=lambda argv, **kw: type("P", (), {"stdout": "ok", "stderr": "", "returncode": 3})())

    def test_f009_limit_violation_cancels_process_tree(self):
        r, w = os.pipe()
        os.write(w, b"q" * 300)
        os.close(w)
        proc = FakeProc(stdout=r, stderr=None)
        killed = []
        original = av._terminate_tree
        av._terminate_tree = lambda p: killed.append(p)
        try:
            with self.assertRaises(av.AttestationError):
                av._run_gh(["gh"], runner=None, launcher=lambda argv, env=None: proc, max_stdout=16)
        finally:
            av._terminate_tree = original
        os.close(r)
        self.assertEqual(killed, [proc])

    def test_f009_terminate_tree_signals_process(self):
        proc = FakeProc()
        av._terminate_tree(proc)
        self.assertTrue(proc.terminated)
        self.assertTrue(proc.killed)


class ApiIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.ghbin, self.ghdigest = make_gh(self.td.name)
        self.database = db.Database(os.path.join(self.td.name, "a.db"))
        self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        self.evidence_root = os.path.join(self.td.name, "evidence")
        os.makedirs(self.evidence_root)
        self.saved_env = {k: os.environ.get(k) for k in ("ERGYNTH_EVIDENCE_ROOT", "ERGYNTH_KEYLESS_POLICY_JSON", "ERGYNTH_KEYLESS_POLICY_FILE")}
        for k in self.saved_env:
            os.environ.pop(k, None)
        st, p = self.call("POST", "/auth/register", {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "One"})
        self.assertEqual(st, 201, p)
        self.token = p["data"]["token"]
        self.tenant = p["data"].get("tenant_id") or p["data"].get("user", {}).get("tenant_id")
        self.original_verify = av.verify_attestation

    def tearDown(self):
        av.verify_attestation = self.original_verify
        for k, v in self.saved_env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        self.td.cleanup()

    def call(self, method, path, body=None, token=None):
        tok = getattr(self, "token", None) if token is None else token
        return self.api.handle(method, "/api/v1" + path, body, tok, "test")

    def prepare(self):
        from server import ai_collaboration as ac, collaboration_controller as ctrl
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "attested api cycle", "reviewer_id": "rev", "executor_id": "exec", "idempotency_key": "api-att-1"})
        self.assertEqual(st, 201, p)
        cid = p["data"]["id"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/controller-start", {})
        self.assertEqual(st, 200, p)
        conn = self.database.connect()
        tenant = conn.execute("SELECT id FROM tenants").fetchone()[0]
        self.tenant = tenant
        wi = ac._create_work_item(conn, tenant, cid, "", {"capability": "engineering", "instruction": "x", "requirement_ids": []})
        conn.execute("UPDATE collaboration_work_items SET status='completed' WHERE id=?", (wi,)); conn.commit()
        digest = "sha256:" + "f" * 64
        ac.record_evidence(conn, tenant, cid, kind="worker_result", reference="docs/e.json", digest=digest)
        content = json.dumps({"decision": "approve", "instructions": ["ok"], "findings": [], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        ctrl.record_review_outcome(conn, tenant, cid, outcome="ACCEPTED", payload={"content": content}, provider_id="p", model_id="m", reviewer_id="rev")
        va.record_candidate_binding(conn, tenant, cid, work_item_id=wi, repository="jayprophit/Ergynth",
            candidate_commit="a" * 64, git_tree="b" * 64, source_manifest_digest="sha256:" + "c" * 64,
            test_suite_digest="sha256:" + "d" * 64, acceptance_criteria_digest="sha256:" + "e" * 64,
            original_execution_id="run-1", evidence_manifest_digest=digest, verification_policy_revision="policy-v1", producer_id="exec")
        conn.close()
        subject = {"repository": "jayprophit/Ergynth", "tenant_id": tenant, "cycle_id": cid, "work_item_id": wi,
                   "candidate_commit": "a" * 64, "git_tree": "b" * 64, "source_manifest_digest": "sha256:" + "c" * 64,
                   "test_suite_digest": "sha256:" + "d" * 64, "acceptance_criteria_digest": "sha256:" + "e" * 64,
                   "original_execution_id": "run-1", "evidence_manifest_digest": digest,
                   "independent_execution_id": "indep-1", "verification_policy_revision": "policy-v1",
                   "verifier_id": SAN, "issuer_id": ISSUER, "outcome": "passed",
                   "issued_at": "2026-12-28T00:00:00Z", "nonce": "b" * 24,
                   "tests": [{"id": "t1", "status": "passed"}], "security": [{"id": "s1", "status": "passed"}]}
        raw = json.dumps(subject, sort_keys=True).encode()
        with open(os.path.join(self.evidence_root, "subject.json"), "wb") as f:
            f.write(raw)
        policy = {"repository": "jayprophit/Ergynth",
                  "signer_workflow": "jayprophit/Ergynth/.github/workflows/stage143-keyless-verifier.yml",
                  "signer_revision": REVISION, "allowed_issuers": [ISSUER],
                  "allowed_runner_environments": ["github-hosted"],
                  "expected_predicate_type": "https://slsa.dev/provenance/v1",
                  "gh_path": self.ghbin, "gh_digest": self.ghdigest, "verifier_id": SAN, "issuer_id": ISSUER,
                  "required_tests": ["t1"], "required_security": ["s1"], "policy_revision": "policy-v2"}
        os.environ["ERGYNTH_EVIDENCE_ROOT"] = self.evidence_root
        os.environ["ERGYNTH_KEYLESS_POLICY_JSON"] = json.dumps(policy)
        return cid

    def fake_adapter(self):
        original = self.original_verify
        def wrapper(subject_path, **kw):
            kw["runner"] = FakeRunner([entry()])
            kw["env"] = {"GH_TOKEN": "x", "PATH": "/bin", "HOME": "/tmp"}
            return original(subject_path, **kw)
        av.verify_attestation = wrapper

    def test_full_attested_acceptance_api_flow_and_replay_rejection(self):
        cid = self.prepare()
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                          {"expected_independent_execution_id": "indep-1", "expected_run_invocation_uri": RUN_URI})
        self.assertEqual(st, 201, p)
        self.assertEqual(p["data"]["status"], "pending")
        self.fake_adapter()
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", {"subject_path": "subject.json"})
        self.assertEqual(st, 200, p)
        self.assertEqual(p["data"]["cycle"]["acceptance_status"], "independently_verified")
        self.assertEqual(p["data"]["identity_source"], "certificate")
        self.assertEqual(p["data"]["verifier_id"], SAN)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", {"subject_path": "subject.json"})
        self.assertEqual(st, 422, p)

    def test_accept_without_persisted_request_rejected(self):
        cid = self.prepare()
        self.fake_adapter()
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", {"subject_path": "subject.json"})
        self.assertEqual(st, 422, p)

    def test_protected_fields_cannot_be_overridden_through_api(self):
        cid = self.prepare()
        self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                  {"expected_independent_execution_id": "indep-1", "expected_run_invocation_uri": RUN_URI})
        for body in ({"subject_path": "subject.json", "policy": {"repository": "evil/evil"}},
                     {"subject_path": "subject.json", "expected_run_invocation_uri": RUN_URI},
                     {"subject_path": "subject.json", "expected_independent_execution_id": "indep-1"},
                     {"subject_path": "subject.json", "verifier_id": "x"},
                     {"subject_path": "subject.json", "gh_path": "/bin/sh", "gh_digest": "sha256:" + "0" * 64},
                     {"subject_path": "subject.json", "policy_revision": "caller"}):
            st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", body)
            self.assertEqual(st, 422, (body, p))

    def test_evidence_root_containment_and_unconfigured(self):
        cid = self.prepare()
        self.fake_adapter()
        os.environ.pop("ERGYNTH_EVIDENCE_ROOT")
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", {"subject_path": "subject.json"})
        self.assertEqual(st, 503, p)
        os.environ["ERGYNTH_EVIDENCE_ROOT"] = self.evidence_root
        outside = os.path.join(self.td.name, "outside.json")
        with open(outside, "w") as f: f.write("{}")
        for path in ("../outside.json", outside):
            st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-attestation", {"subject_path": path})
            self.assertEqual(st, 422, (path, p))

    def test_request_verification_validation_and_auth(self):
        cid = self.prepare()
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                          {"expected_independent_execution_id": "indep-1", "expected_run_invocation_uri": RUN_URI}, token="bad-token")
        self.assertEqual(st, 401, p)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                          {"expected_independent_execution_id": "", "expected_run_invocation_uri": RUN_URI})
        self.assertEqual(st, 422, p)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                          {"expected_independent_execution_id": "indep-1", "expected_run_invocation_uri": "https://github.com/evil/repo/actions/runs/1/attempts/1"})
        self.assertEqual(st, 422, p)
        # other tenant cannot see or request verification for this cycle
        st, p = self.call("POST", "/auth/register", {"email": "other@example.com", "password": "correct horse battery", "tenant_name": "Two"})
        other = p["data"]["token"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/request-verification",
                          {"expected_independent_execution_id": "indep-1", "expected_run_invocation_uri": RUN_URI}, token=other)
        self.assertEqual(st, 404, p)


if __name__ == "__main__":
    unittest.main()
