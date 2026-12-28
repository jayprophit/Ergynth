import json, os, tempfile, unittest
from server import ai_collaboration as ac, collaboration_controller as ctrl, db, verification_authority as va


class VerificationAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "va.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')"); self.c.commit()
        ac.register_protocol(self.c, "Improved Development Loop", "1.0", ac.STAGES)
        self.cyc = ac.create_cycle(self.c, "t1", "Independent acceptance test", reviewer_id="rev", executor_id="exec", idempotency_key="va1")
        ctrl.start(self.c, "t1", self.cyc["id"])
        self.work = ac._create_work_item(self.c, "t1", self.cyc["id"], "", {"capability": "engineering", "instruction": "x", "requirement_ids": []})
        self.secret = b"verifier-secret-key-0123456789abcdef"
        # schema test handled elsewhere
        self.expected = {"repository": "jayprophit/Ergynth", "tenant_id": "t1", "cycle_id": self.cyc["id"], "work_item_id": self.work, "candidate_commit": "a" * 64,
                         "git_tree": "b" * 64, "source_manifest_digest": "sha256:" + "c" * 64,
                         "test_suite_digest": "sha256:" + "d" * 64, "acceptance_criteria_digest": "sha256:" + "e" * 64,
                         "original_execution_id": "run-1", "evidence_manifest_digest": "sha256:" + "f" * 64,
                         "verification_policy_revision": "policy-v1", "producer_id": "exec"}

    def tearDown(self):
        self.c.close(); self.td.cleanup()

    def receipt(self, **over):
        args = dict(repository="jayprophit/Ergynth", tenant_id="t1", cycle_id=self.cyc["id"], work_item_id=self.work,
                    candidate_commit="a" * 64, git_tree="b" * 64, source_manifest_digest="sha256:" + "c" * 64,
                    test_suite_digest="sha256:" + "d" * 64, acceptance_criteria_digest="sha256:" + "e" * 64,
                    original_execution_id="run-1", evidence_manifest_digest="sha256:" + "f" * 64,
                    independent_execution_id="indep-1", verification_policy_revision="policy-v1",
                    verifier_id="verifier-service", issuer_id="trust-authority", outcome="passed")
        args.update(over)
        return va.issue_receipt(self.secret, **args)

    def accept_review(self):
        self.c.execute("UPDATE collaboration_work_items SET status='completed' WHERE tenant_id='t1' AND id=?", (self.work,))
        ac.record_evidence(self.c, "t1", self.cyc["id"], kind="worker_result", reference="docs/evidence/test.json", digest="sha256:" + "f" * 64)
        self.c.commit()
        content = json.dumps({"decision": "approve", "instructions": ["Verified"], "findings": ["ok"], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        ctrl.record_review_outcome(self.c, "t1", self.cyc["id"], outcome="ACCEPTED", payload={"content": content}, provider_id="p", model_id="m", reviewer_id="rev")

    def test_signed_receipt_verification_and_adversarial_rejections(self):
        r = self.receipt(); exp = self.expected
        va.verify_receipt(r, self.secret, expected=exp, trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        cases = []
        forged = dict(r); forged["candidate_commit"] = "0" * 64; cases.append(("forged", forged))
        bad_sig = dict(r); bad_sig["signature"] = "hmac-sha256:" + "0" * 64; cases.append(("signature", bad_sig))
        cases.append(("untrusted issuer", dict(r, issuer_id="rogue")))
        cases.append(("self verifier", dict(r, verifier_id="exec", issuer_id="trust-authority")))
        cases.append(("same execution", dict(r, independent_execution_id="run-1")))
        expired = self.receipt(expires_at="2000-01-01T00:00:00Z"); cases.append(("expired", expired))
        for name, case in cases:
            with self.assertRaises(va.VerificationError, msg=name):
                va.verify_receipt(case, self.secret, expected=exp, trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])

    def test_controller_acceptance_requires_review_gates_and_prevents_replay(self):
        r = self.receipt()
        # no reviewer ACCEPTED outcome yet
        with self.assertRaises((va.VerificationError, LookupError)):
            va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], r, self.secret, expected=self.expected,
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        self.accept_review()
        out = va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], r, self.secret, expected=self.expected,
                                           trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        self.assertTrue(out["accepted"]); self.assertEqual(out["cycle"]["status"], "completed")
        self.assertEqual(out["cycle"]["acceptance_status"], "independently_verified")
        # duplicate acceptance rejected
        with self.assertRaises((va.VerificationError, LookupError)):
            va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], self.receipt(), self.secret, expected=self.expected,
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        # replay on another equivalent cycle rejected by payload replay / signature
        c2 = ac.create_cycle(self.c, "t1", "Second", reviewer_id="rev", executor_id="exec", idempotency_key="va2")
        ctrl.start(self.c, "t1", c2["id"])
        w2 = ac._create_work_item(self.c, "t1", c2["id"], "", {"capability": "engineering", "instruction": "x", "requirement_ids": []})
        content = json.dumps({"decision": "approve", "instructions": ["ok"], "findings": [], "evidence_checked": True, "summary": "ok", "next_tasks": []})
        ctrl.record_review_outcome(self.c, "t1", c2["id"], outcome="ACCEPTED", payload={"content": content}, provider_id="p", model_id="m", reviewer_id="rev")
        with self.assertRaises((va.VerificationError, LookupError)):
            va.accept_cycle_with_receipt(self.c, "t1", c2["id"], r, self.secret, expected=dict(self.expected, work_item_id=w2),
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])

    def test_cross_tenant_and_wrong_binding_rejected(self):
        self.accept_review()
        r = self.receipt()
        with self.assertRaises((va.VerificationError, LookupError)):
            va.accept_cycle_with_receipt(self.c, "t2", self.cyc["id"], r, self.secret, expected=self.expected,
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        with self.assertRaises((va.VerificationError, LookupError)):
            va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], r, self.secret,
                                         expected=dict(self.expected, candidate_commit="9" * 64),
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])


    def test_atomic_rollback_on_receipt_nonce_replay_leaves_no_partial_acceptance(self):
        self.accept_review()
        r = self.receipt()
        # Pre-existing receipt row with same receipt_id but different nonce causes insertion failure after all checks.
        self.c.execute("INSERT INTO collaboration_verification_receipts (receipt_id,tenant_id,cycle_id,work_item_id,verifier_id,issuer_id,outcome,receipt_json,payload_digest,signature,issued_at,expires_at,accepted_at,nonce) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (r["receipt_id"], "t1", self.cyc["id"], self.work, "verifier-service", "trust-authority", "passed", "{}", "sha256:" + "1" * 64, r["signature"], r["issued_at"], r["expires_at"], "", "f" * 24))
        self.c.commit()
        with self.assertRaises(va.VerificationError):
            va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], r, self.secret, expected=self.expected,
                                         trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        cyc = ac.get_cycle(self.c, "t1", self.cyc["id"])
        self.assertNotEqual(cyc["acceptance_status"], "independently_verified")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_verification_receipts WHERE tenant_id='t1'").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM collaboration_events WHERE tenant_id='t1' AND event='independent_acceptance'").fetchone()[0], 0)


    def test_production_expected_none_resolves_persisted_binding_inside_transaction(self):
        self.accept_review()
        va.record_candidate_binding(self.c, "t1", self.cyc["id"], work_item_id=self.work,
            repository="jayprophit/Ergynth", candidate_commit="a" * 64, git_tree="b" * 64,
            source_manifest_digest="sha256:" + "c" * 64, test_suite_digest="sha256:" + "d" * 64,
            acceptance_criteria_digest="sha256:" + "e" * 64, original_execution_id="run-1",
            evidence_manifest_digest="sha256:" + "f" * 64, verification_policy_revision="policy-v1", producer_id="exec")
        r = self.receipt()
        out = va.accept_cycle_with_receipt(self.c, "t1", self.cyc["id"], r, self.secret, expected=None,
            trusted_issuers=["trust-authority"], trusted_verifiers=["verifier-service"])
        self.assertTrue(out["accepted"]); self.assertEqual(out["cycle"]["acceptance_status"], "independently_verified")


if __name__ == "__main__": unittest.main()
