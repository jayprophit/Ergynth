"""Two independent Hive Mind federation qualification (separate SQLite DBs)."""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import approvals, db, federation as F, hive


def _hive_db(td, name, tenant, agent_caps=("research",)):
    d = db.Database(os.path.join(td, name))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES (?, ?)", (tenant, tenant))
    c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES (?, 100000, 10)", (tenant,))
    c.commit()
    hid = hive.identity(c, tenant)["hive_id"]
    ag = hive.register_agent(c, hid, "agent-" + tenant, "specialist", list(agent_caps), model="fixture")
    return d, c, tenant, hid, ag


class TestFederation(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dA, self.cA, self.tenantA, self.hiveA, self.agentA = _hive_db(self._td.name, "a.db", "tn_a")
        self.dB, self.cB, self.tenantB, self.hiveB, self.agentB = _hive_db(self._td.name, "b.db", "tn_b")
        self.secret = "federation-shared-secret-" + "A" * 20
        self.peerB_in_A = F.pair_peer(self.cA, self.hiveA, self.hiveB, "B", self.secret)["peer_id"]
        self.peerA_in_B = F.pair_peer(self.cB, self.hiveB, self.hiveA, "A", self.secret)["peer_id"]

    def tearDown(self):
        self.cA.close(); self.cB.close(); self._td.cleanup()

    def _handshake(self):
        hello_a = F.issue_hello(self.cA, self.hiveA, self.peerB_in_A, nonce="hello-a-1")
        caps_b = F.exchange_capabilities(self.cB, self.peerA_in_B, hello_a)
        hello_b = F.issue_hello(self.cB, self.hiveB, self.peerA_in_B, nonce="hello-b-1")
        caps_a = F.exchange_capabilities(self.cA, self.peerB_in_A, hello_b)
        return caps_a, caps_b

    def test_independent_then_authenticated_handshake_and_capabilities(self):
        self.assertTrue(hive.qualify_independent(self.cA, self.hiveA)["qualified"])
        self.assertTrue(hive.qualify_independent(self.cB, self.hiveB)["qualified"])
        caps_a, caps_b = self._handshake()
        self.assertIn("research", caps_a["common"])
        self.assertIn("research", caps_b["common"])
        # replay rejected
        hello_a = F.issue_hello(self.cA, self.hiveA, self.peerB_in_A, nonce="hello-a-1")
        with self.assertRaises(F.FederationError):
            F.exchange_capabilities(self.cB, self.peerA_in_B, hello_a)
        # tampered signature rejected
        hello2 = F.issue_hello(self.cA, self.hiveA, self.peerB_in_A, nonce="hello-a-2")
        hello2["payload"]["capabilities"].append("admin")
        with self.assertRaises(F.FederationError):
            F.exchange_capabilities(self.cB, self.peerA_in_B, hello2)
        # peer status/summary never exposes shared secret
        st = F.status(self.cA, self.hiveA)
        self.assertNotIn(self.secret, json.dumps(st))

    def test_delegation_duplicate_prevention_result_verification_and_budget(self):
        self._handshake()
        g = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research"], ttl_seconds=600, max_tasks=3)
        # no grant -> refused
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cB, self.hiveB, self.peerA_in_B, "research", {"q": "x"},
                            idempotency_key="nogrant", grant_id="fg_missing")
        out = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "materials"},
                              idempotency_key="idem-1", grant_id=g["grant_id"], estimated_tokens=100)
        self.assertFalse(out["duplicate"])
        # duplicate delegate returns same delegation and does not double-reserve budget
        dup = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "materials"},
                              idempotency_key="idem-1", grant_id=g["grant_id"], estimated_tokens=100)
        self.assertTrue(dup["duplicate"]); self.assertEqual(dup["delegation_id"], out["delegation_id"])
        row = self.cA.execute("SELECT tokens_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 100)
        # receiver accepts once; duplicate acceptance returns same task
        acc = F.accept_delegation(self.cB, self.peerA_in_B, out["envelope"])
        self.assertFalse(acc["duplicate"])
        acc2 = F.accept_delegation(self.cB, self.peerA_in_B, out["envelope"])
        self.assertTrue(acc2["duplicate"]); self.assertEqual(acc2["task_id"], acc["task_id"])
        self.assertEqual(self.cB.execute("SELECT COUNT(*) FROM hive_tasks WHERE capability='research'").fetchone()[0], 1)
        # receiver executes inside its own hive with its own agent/lease
        claim = hive.claim_task(self.cB, self.hiveB, acc["task_id"], self.agentB["agent_id"])
        result = {"answer": "MAT-backed finding", "source": "MAT:0001"}
        digest = "sha256:" + hashlib.sha256(json.dumps(result, sort_keys=True).encode()).hexdigest()
        hive.complete_task(self.cB, self.hiveB, acc["task_id"], claim["lease_token"], result, digest)
        sealed = F.seal_result(self.cB, self.hiveB, self.peerA_in_B, acc["delegation_id"],
                               tokens_used=50, usd_used=0.0)
        ver = F.verify_result(self.cA, self.peerB_in_A, sealed)
        self.assertFalse(ver["duplicate"]); self.assertEqual(ver["status"], "completed")
        self.assertEqual(ver["evidence_digest"], digest)
        # duplicate result idempotent; budget settled once at 50 (50 refunded)
        again = F.verify_result(self.cA, self.peerB_in_A, sealed)
        self.assertTrue(again["duplicate"])
        row = self.cA.execute("SELECT tokens_reserved, tokens_used FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual((row["tokens_reserved"], row["tokens_used"]), (0, 50))
        # tampered result envelope rejected
        tampered = json.loads(json.dumps(sealed))
        tampered["payload"]["result"] = {"answer": "tampered"}
        with self.assertRaises(F.FederationError):
            F.verify_result(self.cA, self.peerB_in_A, tampered)

    def test_capability_revocation_expiry_and_suspended_peer(self):
        self._handshake()
        g = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research"], ttl_seconds=600)
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "hive.task", {"x": 1},
                            idempotency_key="badcap", grant_id=g["grant_id"])
        # pending delegation cancelled when grant revoked
        d = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "x"},
                            idempotency_key="revoke-me", grant_id=g["grant_id"], estimated_tokens=40)
        rev = F.revoke_grant(self.cA, self.hiveA, g["grant_id"])
        self.assertIn(d["delegation_id"], rev["cancelled_delegations"])
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "y"},
                            idempotency_key="after-revoke", grant_id=g["grant_id"])
        row = self.cA.execute("SELECT tokens_reserved FROM tenant_budgets WHERE tenant_id='tn_a'").fetchone()
        self.assertEqual(row["tokens_reserved"], 0)
        # suspended peer refused
        g2 = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research"], ttl_seconds=600)
        F.set_peer_status(self.cA, self.peerB_in_A, "suspended")
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "z"},
                            idempotency_key="susp", grant_id=g2["grant_id"])
        F.set_peer_status(self.cA, self.peerB_in_A, "active")
        # expired grant refused
        ge = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research"], ttl_seconds=60)
        self.cA.execute("UPDATE federation_grants SET expires_at='2000-01-01T00:00:00.000000Z' WHERE id=?",
                        (ge["grant_id"],)); self.cA.commit()
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "e"},
                            idempotency_key="expired-grant", grant_id=ge["grant_id"])

    def test_local_budget_and_approval_never_bypassed(self):
        # B registers an agent advertising payment.send so peer manifest covers it
        hive.register_agent(self.cB, self.hiveB, "payer-b", "specialist", ["payment.send"], model="fixture")
        self._handshake()
        g = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research", "payment.send"], ttl_seconds=600)
        # receiver local budget: zero budget on B must refuse accepted delegation
        self.cB.execute("UPDATE tenant_budgets SET token_limit=0 WHERE tenant_id='tn_b'"); self.cB.commit()
        d = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "budget"},
                            idempotency_key="b-zero", grant_id=g["grant_id"], estimated_tokens=10)
        with self.assertRaises(F.FederationError) as cm:
            F.accept_delegation(self.cB, self.peerA_in_B, d["envelope"])
        self.assertIn("budget", str(cm.exception).lower())
        F.abandon_delegation(self.cA, d["delegation_id"], "receiver budget refused")
        self.cB.execute("UPDATE tenant_budgets SET token_limit=100000 WHERE tenant_id='tn_b'"); self.cB.commit()
        # consequential capability requires BOTH local approvals, bound to exact payload
        task_payload = {"amount": 5}
        idem = "pay-deleg"
        local_payload = {"local_hive_id": self.hiveA, "peer_id": self.peerB_in_A,
                         "capability": "payment.send", "payload": task_payload, "idempotency_key": idem}
        with self.assertRaises(F.FederationError):
            F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "payment.send", task_payload,
                            idempotency_key=idem, grant_id=g["grant_id"], requester="user-1")
        apA = approvals.request(self.cA, "tn_a", "federation.delegate:payment.send", local_payload, "user-1")
        approvals.decide(self.cA, "tn_a", apA["id"], "user-2", True)
        out = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "payment.send", task_payload,
                              idempotency_key=idem, grant_id=g["grant_id"], requester="user-1",
                              local_approval_id=apA["id"])
        self.assertEqual(approvals.get(self.cA, "tn_a", apA["id"])["status"], "consumed")
        with self.assertRaises(F.FederationError) as cm:
            F.accept_delegation(self.cB, self.peerA_in_B, out["envelope"])
        self.assertIn("approval", str(cm.exception).lower())
        recv_payload = {"hive_id": self.hiveB, "capability": "payment.send", "payload": task_payload}
        apB = approvals.request(self.cB, "tn_b", "hive.task:payment.send", recv_payload, "user-b1")
        approvals.decide(self.cB, "tn_b", apB["id"], "user-b2", True)
        acc = F.accept_delegation(self.cB, self.peerA_in_B, out["envelope"], receiver_approval_id=apB["id"])
        self.assertEqual(acc["status"], "pending")

    def test_partition_reconciliation_and_reissue(self):
        self._handshake()
        g = F.grant(self.cA, self.hiveA, self.peerB_in_A, ["research"], ttl_seconds=600)
        out = F.delegate_task(self.cA, self.hiveA, self.peerB_in_A, "research", {"q": "partition"},
                              idempotency_key="part-1", grant_id=g["grant_id"], ttl_seconds=0.0)
        rec = F.reconcile_delegations(self.cA, self.hiveA)
        self.assertIn(out["delegation_id"], rec["reconcile_required"])
        # reissued envelope gets fresh expiry and same delegation/idempotency
        env = F.reissue_envelope(self.cA, out["delegation_id"], extend_seconds=300)
        self.assertEqual(env["payload"]["delegation_id"], out["delegation_id"])
        acc = F.accept_delegation(self.cB, self.peerA_in_B, env)
        claim = hive.claim_task(self.cB, self.hiveB, acc["task_id"], self.agentB["agent_id"])
        digest = "sha256:" + "b" * 64
        hive.complete_task(self.cB, self.hiveB, acc["task_id"], claim["lease_token"], {"ok": True}, digest)
        sealed = F.seal_result(self.cB, self.hiveB, self.peerA_in_B, acc["delegation_id"])
        ver = F.verify_result(self.cA, self.peerB_in_A, sealed)
        self.assertFalse(ver["duplicate"])
        # replaying the reissued envelope after completion returns duplicate acceptance
        acc_again = F.accept_delegation(self.cB, self.peerA_in_B, env)
        self.assertTrue(acc_again["duplicate"])


if __name__ == "__main__":
    unittest.main()
