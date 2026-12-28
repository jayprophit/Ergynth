import json, os, tempfile, unittest
from server import api as api_mod, db, verification_authority as va


class AcceptanceApiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "a.db")
        self.database = db.Database(self.path); self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        st, p = self.call("POST", "/auth/register", {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "One"})
        self.token = p["data"]["token"]
        self.secret = b"verifier-secret-key-0123456789abcdef"
        self.env = {k: os.environ.get(k) for k in ("ERGYNTH_VERIFIER_KEY", "ERGYNTH_TRUSTED_ISSUERS", "ERGYNTH_TRUSTED_VERIFIERS")}
        for k in self.env: os.environ.pop(k, None)

    def tearDown(self):
        for k, v in self.env.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
        self.td.cleanup()

    def call(self, method, path, body=None, token=None):
        tok = getattr(self, "token", None) if token is None else token
        return self.api.handle(method, "/api/v1" + path, body, tok, "test")

    def prepare(self):
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "acceptance api", "reviewer_id": "rev", "executor_id": "exec", "idempotency_key": "a1"})
        self.assertEqual(st, 201, p); cid = p["data"]["id"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/controller-start", {})
        self.assertEqual(st, 200, p)
        conn = self.database.connect()
        from server import ai_collaboration as ac, collaboration_controller as ctrl
        wi = ac._create_work_item(conn, "t1" if False else conn.execute("SELECT id FROM tenants").fetchone()[0], cid, "", {"capability": "engineering", "instruction": "x", "requirement_ids": []})
        conn.execute("UPDATE collaboration_work_items SET status='completed' WHERE id=?", (wi,)); conn.commit()
        digest = "sha256:" + "f" * 64
        ac.record_evidence(conn, conn.execute("SELECT id FROM tenants").fetchone()[0], cid, kind="worker_result", reference="docs/e.json", digest=digest)
        content = json.dumps({"decision": "approve", "instructions": ["ok"], "findings": [], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        ctrl.record_review_outcome(conn, conn.execute("SELECT id FROM tenants").fetchone()[0], cid, outcome="ACCEPTED", payload={"content": content}, provider_id="p", model_id="m", reviewer_id="rev")
        expected = {"repository": "jayprophit/Ergynth", "work_item_id": wi, "candidate_commit": "a" * 64, "git_tree": "b" * 64,
                    "source_manifest_digest": "sha256:" + "c" * 64, "test_suite_digest": "sha256:" + "d" * 64,
                    "acceptance_criteria_digest": "sha256:" + "e" * 64, "original_execution_id": "run-1",
                    "evidence_manifest_digest": digest, "verification_policy_revision": "policy-v1", "producer_id": "exec"}
        tenant = conn.execute("SELECT id FROM tenants").fetchone()[0]
        va.record_candidate_binding(conn, tenant, cid, work_item_id=wi, repository=expected["repository"],
            candidate_commit=expected["candidate_commit"], git_tree=expected["git_tree"],
            source_manifest_digest=expected["source_manifest_digest"], test_suite_digest=expected["test_suite_digest"],
            acceptance_criteria_digest=expected["acceptance_criteria_digest"], original_execution_id="run-1",
            evidence_manifest_digest=digest, verification_policy_revision="policy-v1", producer_id="exec")
        conn.close()
        receipt = va.issue_receipt(self.secret, tenant_id=tenant, cycle_id=cid, work_item_id=wi,
            repository="jayprophit/Ergynth", candidate_commit="a" * 64, git_tree="b" * 64,
            source_manifest_digest="sha256:" + "c" * 64, test_suite_digest="sha256:" + "d" * 64,
            acceptance_criteria_digest="sha256:" + "e" * 64, original_execution_id="run-1",
            evidence_manifest_digest=digest, independent_execution_id="indep-1",
            verification_policy_revision="policy-v1", verifier_id="verifier-service", issuer_id="trust-authority", outcome="passed")
        return cid, receipt

    def test_accept_receipt_requires_protected_config_and_accepts_persisted_binding(self):
        cid, receipt = self.prepare()
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt", {"receipt": receipt})
        self.assertEqual(st, 503, p)
        os.environ["ERGYNTH_VERIFIER_KEY"] = self.secret.decode()
        os.environ["ERGYNTH_TRUSTED_ISSUERS"] = "trust-authority"
        os.environ["ERGYNTH_TRUSTED_VERIFIERS"] = "verifier-service"
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt",
                          {"receipt": receipt, "expected": {"candidate_commit": "0" * 64}, "signing_secret": "caller-override"})
        self.assertEqual(st, 200, p)
        self.assertEqual(p["data"]["cycle"]["status"], "completed")
        self.assertEqual(p["data"]["cycle"]["acceptance_status"], "independently_verified")
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt", {"receipt": receipt})
        self.assertEqual(st, 422, p)

    def test_cross_tenant_and_wrong_role_and_invalid_receipt(self):
        cid, receipt = self.prepare()
        os.environ["ERGYNTH_VERIFIER_KEY"] = self.secret.decode()
        os.environ["ERGYNTH_TRUSTED_ISSUERS"] = "trust-authority"
        os.environ["ERGYNTH_TRUSTED_VERIFIERS"] = "verifier-service"
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt", {"receipt": receipt}, token="bad")
        self.assertEqual(st, 401, p)
        bad = dict(receipt, signature="hmac-sha256:" + "0" * 64)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt", {"receipt": bad})
        self.assertEqual(st, 422, p)
        st, p = self.call("POST", "/auth/register", {"email": "other@example.com", "password": "correct horse battery", "tenant_name": "Two"})
        token2 = p["data"]["token"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/accept-receipt", {"receipt": receipt}, token=token2)
        self.assertEqual(st, 404, p)


if __name__ == "__main__": unittest.main()
