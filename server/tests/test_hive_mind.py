"""Independent Ergynth Hive Mind qualification tests: persistent identity,
governance, memory, agents, planning, leases/fencing, budgets, approvals,
consensus, verification, improvement, worker integration and standalone mode."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import approvals, budgets, db, hive, jobs, planner, providers, worker


def _setup():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "h.db"))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')")
    c.commit()
    return td, d, c


def _plan_proposal(objective):
    return {
        "schema": planner.PLAN_SCHEMA,
        "objective": objective,
        "steps": [
            {"key": "research", "title": "Research market", "capability": "research",
             "acceptance_criteria": ["three sources cited"], "estimated_tokens": 100},
            {"key": "render", "title": "Render report", "capability": "report.render",
             "depends_on": ["research"], "acceptance_criteria": ["report contains findings"],
             "estimated_tokens": 50},
        ],
    }


class TestHiveMind(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()
        self.h = hive.identity(self.c, "tn_a")

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _agent(self, name="analyst", caps=("research",)):
        return hive.register_agent(self.c, self.h["hive_id"], name, "analyst", list(caps), model="mock")

    def test_persistent_identity_proof_and_governance(self):
        again = hive.identity(self.c, "tn_a")
        self.assertEqual(again["hive_id"], self.h["hive_id"])
        self.assertEqual(again["fingerprint"], self.h["fingerprint"])
        proof = hive.identity_proof(self.c, self.h["hive_id"], "nonce-1")
        self.assertTrue(hive.verify_identity_proof(self.c, self.h["hive_id"], "nonce-1", proof["signature"]))
        self.assertFalse(hive.verify_identity_proof(self.c, self.h["hive_id"], "nonce-2", proof["signature"]))
        gov = hive.governance(self.c, self.h["hive_id"], consensus_threshold=0.75, min_verifiers=2,
                              require_approval_for_consequential=True)
        self.assertEqual((gov["consensus_threshold"], gov["min_verifiers"]), (0.75, 2))
        with self.assertRaises(hive.HiveError):
            hive.governance(self.c, self.h["hive_id"], consensus_threshold=0.1)
        with self.assertRaises(hive.HiveError):
            hive.governance(self.c, self.h["hive_id"], unknown_field=1)

    def test_agents_registration_discovery_and_lifecycle(self):
        a = self._agent("analyst-a", ["research", "writing"])
        b = self._agent("builder", ["report.render"])
        self.assertEqual(len(hive.discover_agents(self.c, self.h["hive_id"])), 2)
        self.assertEqual([x["agent_id"] for x in hive.discover_agents(self.c, self.h["hive_id"], "report.render")],
                         [b["agent_id"]])
        hive.lifecycle(self.c, self.h["hive_id"], a["agent_id"], "paused")
        self.assertEqual([x["agent_id"] for x in hive.discover_agents(self.c, self.h["hive_id"], "research")], [])
        # paused agents are no longer assignable through the existing agent manager
        with self.assertRaises(Exception):
            hive.lifecycle(self.c, self.h["hive_id"], "ag_missing", "retired")

    def test_memory_dedupes_and_recalls(self):
        r1 = hive.remember(self.c, self.h["hive_id"], "fact", "market-size", {"usd": 10}, confidence=0.7)
        r2 = hive.remember(self.c, self.h["hive_id"], "fact", "market-size", {"usd": 10}, confidence=0.7)
        self.assertFalse(r1["duplicate"]); self.assertTrue(r2["duplicate"])
        self.assertEqual(len(hive.recall(self.c, self.h["hive_id"], "market")), 1)
        self.assertEqual(hive.recall(self.c, self.h["hive_id"], kind="missing"), [])

    def test_goal_decomposition_planning_and_assignment(self):
        self._agent("researcher", ["research", "report.render"])
        planned = hive.plan_goal(self.c, self.h["hive_id"], "Research the widget market deeply", _plan_proposal)
        self.assertFalse(planned["duplicate"])
        out = hive.approve_goal(self.c, self.h["hive_id"], planned["plan_id"])
        self.assertEqual(len(out["assignment"]["assigned"]), 2)
        self.assertEqual(len(out["decomposition"]["enqueued"]), 1)   # only the dependency-free step
        plan = planner.get_plan(self.c, "tn_a", planned["plan_id"])
        self.assertEqual(plan["status"], "approved")

    def test_task_budget_enforcement_and_approval_enforcement(self):
        # zero tenant token budget denies dispatch
        self.c.execute("INSERT OR IGNORE INTO tenant_budgets (tenant_id) VALUES ('tn_a')")
        self.c.execute("UPDATE tenant_budgets SET token_limit = 0 WHERE tenant_id='tn_a'")
        self.c.commit()
        with self.assertRaises(hive.HiveError):
            hive.dispatch_task(self.c, self.h["hive_id"], "research", {"q": "x"}, estimated_tokens=10)
        self.c.execute("UPDATE tenant_budgets SET token_limit = 100000 WHERE tenant_id='tn_a'"); self.c.commit()
        # consequential capability requires approval bound to exact payload
        with self.assertRaises(hive.HiveError):
            hive.dispatch_task(self.c, self.h["hive_id"], "payment.send", {"amount": 5})
        payload = {"hive_id": self.h["hive_id"], "capability": "payment.send", "payload": {"amount": 5}}
        ap = approvals.request(self.c, "tn_a", "hive.task:payment.send", payload, "user-1")
        approvals.decide(self.c, "tn_a", ap["id"], "user-2", True)
        task = hive.dispatch_task(self.c, self.h["hive_id"], "payment.send", {"amount": 5},
                                  requester="user-1", approval_id=ap["id"], estimated_tokens=100)
        self.assertEqual(task["status"], "pending")
        self.assertIsNotNone(task["budget_reservation_id"])
        # ordering takes the approval exactly once; replaying claim fails
        self._agent("pay-agent", ["payment.send"])
        ag = hive.discover_agents(self.c, self.h["hive_id"], "payment.send")[0]
        claim = hive.claim_task(self.c, self.h["hive_id"], task["task_id"], ag["agent_id"])
        self.assertEqual(claim["fence"], 1)
        self.assertEqual(approvals.get(self.c, "tn_a", ap["id"])["status"], "consumed")
        with self.assertRaises(hive.HiveError):
            hive.claim_task(self.c, self.h["hive_id"], task["task_id"], ag["agent_id"])

    def test_leases_heartbeat_stale_fencing_completion_and_recovery(self):
        ag = self._agent("runner", ["research"])
        task = hive.dispatch_task(self.c, self.h["hive_id"], "research", {"q": "x"},
                                  owner_agent_id=ag["agent_id"], estimated_tokens=100)
        claim = hive.claim_task(self.c, self.h["hive_id"], task["task_id"], ag["agent_id"], lease_seconds=60)
        self.assertTrue(hive.heartbeat_task(self.c, self.h["hive_id"], task["task_id"], claim["lease_token"], 60))
        self.assertFalse(hive.heartbeat_task(self.c, self.h["hive_id"], task["task_id"], "wrong-token", 60))
        # stale lease is fenced: completion with old token refused after reap
        self.c.execute("UPDATE hive_tasks SET lease_expires = '2000-01-01T00:00:00.000000Z' WHERE id = ?", (task["task_id"],))
        self.c.commit()
        reaped = hive.reap_stale(self.c, self.h["hive_id"])
        self.assertEqual(reaped["requeued"], [task["task_id"]])
        with self.assertRaises(hive.HiveError):
            hive.complete_task(self.c, self.h["hive_id"], task["task_id"], claim["lease_token"], {"ok": True},
                               "sha256:" + "a" * 64)
        # reclaim succeeds with a new fence and can complete with evidence
        claim2 = hive.claim_task(self.c, self.h["hive_id"], task["task_id"], ag["agent_id"], lease_seconds=60)
        self.assertEqual(claim2["fence"], 3)  # reap +1, claim +1
        digest = "sha256:" + "b" * 64
        out = hive.complete_task(self.c, self.h["hive_id"], task["task_id"], claim2["lease_token"],
                                 {"answer": 42}, digest)
        self.assertEqual(out["status"], "completed")
        self.assertEqual(budgets.reservation(self.c, task["budget_reservation_id"])["status"], "cancelled")
        self.assertEqual(budgets.reservation(self.c, task["budget_reservation_id"])["refunded_tokens"], 100)
        # fail/retry/dead path
        t2 = hive.dispatch_task(self.c, self.h["hive_id"], "research", {"q": "y"}, max_attempts=1)
        c2 = hive.claim_task(self.c, self.h["hive_id"], t2["task_id"], ag["agent_id"])
        self.assertEqual(hive.fail_task(self.c, self.h["hive_id"], t2["task_id"], c2["lease_token"], "boom")["status"], "dead")

    def test_collective_reasoning_consensus_disagreement_and_provenance(self):
        self._agent("a1", ["research"]); self._agent("a2", ["research"])
        # mock provider is honestly labelled simulated
        prov = providers.MockProvider()
        res = hive.collective_reason(self.c, self.h["hive_id"], "market size", "Estimate the market", provider=prov,
                                     max_tokens=16)
        self.assertEqual(res["status"], "consensus")
        self.assertTrue(res["provenance"]["simulated"])
        self.assertFalse(res["provenance"]["genuine_inference"])
        # explicit disagreement
        dec = hive.decide_consensus(self.c, self.h["hive_id"], "pricing",
                                    [{"agent_id": "a1", "answer": "10", "confidence": 0.9},
                                     {"agent_id": "a2", "answer": "20", "confidence": 0.9}])
        self.assertEqual(dec["status"], "disagreement")
        self.assertIsNone(dec["answer"])
        self.assertEqual(len(dec["minority"]), 1)
        self.assertTrue(dec["disagreement"])
        # a decision recorded is shared in memory
        self.assertTrue(hive.recall(self.c, self.h["hive_id"], kind="decision"))

    def test_independent_verification_evidence_aggregation_and_improvement(self):
        producer = self._agent("producer", ["research"], )
        verifier = self._agent("verifier", ["research"])
        task = hive.dispatch_task(self.c, self.h["hive_id"], "research", {"q": "x"}, owner_agent_id=producer["agent_id"])
        claim = hive.claim_task(self.c, self.h["hive_id"], task["task_id"], producer["agent_id"])
        digest = "sha256:" + "c" * 64
        result = {"answer": 7}
        hive.complete_task(self.c, self.h["hive_id"], task["task_id"], claim["lease_token"], result, digest)
        with self.assertRaises(hive.HiveError):
            hive.verify_task(self.c, self.h["hive_id"], task["task_id"], producer["agent_id"])  # self-verify refused
        with self.assertRaises(hive.HiveError):
            hive.verify_task(self.c, self.h["hive_id"], task["task_id"], verifier["agent_id"],
                             expected_evidence_digest="sha256:" + "d" * 64)
        out = hive.verify_task(self.c, self.h["hive_id"], task["task_id"], verifier["agent_id"],
                               expected_evidence_digest=digest, recompute=lambda r: digest)
        self.assertTrue(out["verified"])
        agg = hive.aggregate_evidence(self.c, self.h["hive_id"], [task["task_id"]])
        self.assertTrue(agg["all_verified"])
        self.assertTrue(agg["aggregate_digest"].startswith("sha256:"))
        imp = hive.improve(self.c, self.h["hive_id"])
        reps = {a["agent_id"]: a["reputation"] for a in imp["agents"]}
        self.assertGreater(reps[producer["agent_id"]], 0.5)
        self.assertGreater(reps[verifier["agent_id"]], 0.5)

    def test_standalone_qualification_has_no_upstream_dependency(self):
        q = hive.qualify_independent(self.c, self.h["hive_id"])
        self.assertTrue(q["qualified"])
        self.assertEqual(q["mode"], "standalone")
        self.assertEqual(q["checks"]["external_upstreams_required"], [])
        st = hive.status(self.c, self.h["hive_id"])
        self.assertEqual(st["hive_id"], self.h["hive_id"])

    def test_worker_executes_hive_task_and_isolates_tenants(self):
        ag = self._agent("renderer", ["report.render"])
        task = hive.dispatch_task(self.c, self.h["hive_id"], "report.render",
                                  {"title": "Weekly", "lines": ["a"]}, owner_agent_id=ag["agent_id"])
        w = worker.Worker(self.d, worker_id="w-hive", provider=providers.MockProvider())
        summary = w.run_once()
        self.assertEqual(summary["status"], "done", summary)
        t = self.c.execute("SELECT status, evidence_digest, verified_by FROM hive_tasks WHERE id=?", (task["task_id"],)).fetchone()
        self.assertEqual(t["status"], "completed")
        self.assertTrue(t["evidence_digest"].startswith("sha256:"))
        # another hive id is rejected (no cross-hive operation)
        with self.assertRaises(hive.HiveError):
            hive.dispatch_task(self.c, "hv_other", "report.render", {})


if __name__ == "__main__":
    unittest.main()
