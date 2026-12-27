"""Genuine-intelligence architecture tests for Ergynth's Hive Mind.

Live external providers are not configured in this environment; deterministic
fixture providers are used and explicitly labelled simulated (never genuine).
The module also verifies the live-provider qualification path, fallback,
structured-output repair, tool execution, approval gating, debate, verification
with shared-dependency reporting, reflection and budget/cancellation enforcement.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import approvals, db, hive, hive_intelligence as HI, providers, tools


class ScriptedProvider(providers.MockProvider):
    def __init__(self, texts):
        super().__init__()
        self.texts = list(texts)
        self.calls = 0

    def parse_response(self, raw):
        self.calls += 1
        text = self.texts[min(self.calls - 1, len(self.texts) - 1)]
        return {"text": text, "tool_calls": [], "usage": {"total_tokens": 10}, "finish_reason": "stop"}


class FailingFixtureProvider:
    name = "fixture-fail"
    model = "fail-model"
    url = "https://fixture.invalid/v1"
    _fixture = True

    def redact(self, text):
        return text


def _setup():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "hi.db"))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')")
    c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES ('tn_a', 200000, 10), ('tn_b', 200000, 10)")
    c.commit()
    return td, d, c


def _agent(conn, hive_id, name, caps):
    return hive.register_agent(conn, hive_id, name, "specialist", caps, model="fixture")


class TestStructuredInference(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()
        self.h = hive.identity(self.c, "tn_a")
        self.hid = self.h["hive_id"]
        self.ag = _agent(self.c, self.hid, "analyst", ["research"])

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_parse_json_strictness(self):
        self.assertEqual(HI.parse_json_object('```json\n{"answer":"x"}\n```', {"answer"})["answer"], "x")
        for bad in ("not json", "[]", '{"x": 1}', None, "{" + " " * 90000 + "}"):
            with self.assertRaises(HI.IntelligenceError):
                HI.parse_json_object(bad, {"answer"})

    def test_structured_repair_and_inference_evidence(self):
        good = json.dumps({"answer": "A", "confidence": 0.8, "rationale": "because"})
        prov = ScriptedProvider(["this is not json", good])
        out = HI.run_agent(self.c, self.hid, self.ag["agent_id"], "Analyse the market",
                           provider=prov, allow_tools=False)
        self.assertEqual(out["answer"], "A")
        self.assertTrue(out["simulated"])
        self.assertFalse(out["genuine_inference"])
        rows = self.c.execute("SELECT status, simulated, genuine_inference FROM hive_inferences WHERE hive_id=? ORDER BY rowid",
                              (self.hid,)).fetchall()
        self.assertEqual([r["status"] for r in rows], ["invalid_json", "ok"])
        self.assertTrue(all(r["simulated"] == 1 and r["genuine_inference"] == 0 for r in rows))

    def test_fixture_provider_never_reported_genuine(self):
        class P:
            name = "openrouter-fixture"; model = "free-model"; url = "https://openrouter.ai/api/v1"; _fixture = True
            def redact(self, t): return t
        self.assertTrue(providers.provenance(P())["simulated"])
        self.assertTrue(providers.provenance(providers.MockProvider())["simulated"])

    def test_tool_selection_execution_and_capability_denial(self):
        p = tools.ToolRegistry()
        p.register("crm.list_accounts", "crm.read", lambda a, ctx: {"accounts": ["a"], "tenant": ctx["tenant_id"]},
                   "list", inputs={"type": "object", "additionalProperties": False})
        agent = _agent(self.c, self.hid, "crm-agent", ["crm.read"])
        reply = json.dumps({"answer": "done", "confidence": 0.9, "rationale": "r",
                            "tool_calls": [{"tool": "crm.list_accounts", "args": {}}]})
        out = HI.run_agent(self.c, self.hid, agent["agent_id"], "List accounts",
                           provider=providers.MockProvider(reply=reply), registry=p)
        self.assertTrue(out["tool_results"][0]["ok"])
        self.assertEqual(out["tool_results"][0]["output"]["accounts"], ["a"])
        # agent without capability cannot invoke the tool even if the model asks
        agent2 = _agent(self.c, self.hid, "no-crm", ["research"])
        out2 = HI.run_agent(self.c, self.hid, agent2["agent_id"], "List accounts",
                            provider=providers.MockProvider(reply=reply), registry=p,
                            allow_tools=True)
        self.assertFalse(out2["tool_results"][0]["ok"])
        self.assertIn("capability", out2["tool_results"][0]["error"])

    def test_consequential_tool_requires_exact_approval(self):
        p = tools.ToolRegistry()
        p.register("payment.send", "payment.send", lambda a, ctx: {"sent": a["amount"]}, "pay",
                   inputs={"type": "object", "additionalProperties": False, "required": ["amount"],
                           "properties": {"amount": {"type": "integer", "minimum": 1}}})
        agent = _agent(self.c, self.hid, "payer", ["payment.send"])
        reply = json.dumps({"answer": "paying", "confidence": 0.9, "rationale": "r",
                            "tool_calls": [{"tool": "payment.send", "args": {"amount": 7}}]})
        prov = providers.MockProvider(reply=reply)
        refused = HI.run_agent(self.c, self.hid, agent["agent_id"], "Pay supplier",
                               provider=prov, registry=p)
        self.assertFalse(refused["tool_results"][0]["ok"])
        self.assertIn("approval", refused["tool_results"][0]["error"])
        payload = {"tool": "payment.send", "args": {"amount": 7}, "granted": ["payment.send"],
                   "context": {"hive_id": self.hid, "agent_id": agent["agent_id"], "task_id": ""}}
        ap = approvals.request(self.c, "tn_a", "tool.invoke:payment.send", payload, "user-1")
        approvals.decide(self.c, "tn_a", ap["id"], "user-2", True)
        ok = HI.run_agent(self.c, self.hid, agent["agent_id"], "Pay supplier", provider=prov, registry=p,
                          approval={"approval_id": ap["id"], "requester": "user-1", "idempotency_key": "pay-1"})
        self.assertTrue(ok["tool_results"][0]["ok"])
        self.assertEqual(ok["tool_results"][0]["result"]["output"]["sent"], 7)
        self.assertEqual(approvals.get(self.c, "tn_a", ap["id"])["status"], "consumed")

    def test_memory_context_and_memory_writes(self):
        hive.remember(self.c, self.hid, "fact", "market-size", {"usd": 42}, confidence=0.9)
        reply = json.dumps({"answer": "noted", "confidence": 0.8, "rationale": "r",
                            "memory_notes": [{"key": "finding", "content": {"n": 1}}]})
        out = HI.run_agent(self.c, self.hid, self.ag["agent_id"], "What is market-size?",
                           provider=providers.MockProvider(reply=reply), allow_tools=False)
        self.assertTrue(out["memory_writes"][0]["key"] == "finding")
        notes = hive.recall(self.c, self.hid, kind="agent_note")
        self.assertEqual(len(notes), 1)
        # context builder includes persistent memories
        system = HI.build_context(self.c, self.hid, HI._agent(self.c, self.hid, self.ag["agent_id"]),
                                  "market-size")[0]["content"]
        self.assertIn("market-size", system)

    def test_provider_fallback_and_circuit_breaker(self):
        chain = HI.ProviderChain([({"kind": "fixture-fail"}, FailingFixtureProvider()),
                                  ({"kind": "mock"}, providers.MockProvider(reply=json.dumps(
                                      {"answer": "fallback", "confidence": 0.5, "rationale": "r"})))])
        out = HI.run_agent(self.c, self.hid, self.ag["agent_id"], "hello", chain=chain, allow_tools=False)
        self.assertEqual(out["answer"], "fallback")
        self.assertTrue(out["fallback_attempts"])
        self.assertEqual(out["fallback_attempts"][0]["provider"], "fixture-fail:fail-model")
        self.assertTrue(out["fallback_attempts"][0]["simulated"])

    def test_budget_enforcement_and_cancellation(self):
        self.c.execute("UPDATE tenant_budgets SET token_limit = 0 WHERE tenant_id = 'tn_a'"); self.c.commit()
        with self.assertRaises(HI.IntelligenceError):
            HI.run_agent(self.c, self.hid, self.ag["agent_id"], "hello",
                         provider=providers.MockProvider(reply='{"answer":"x","confidence":0.5,"rationale":"r"}'),
                         allow_tools=False)
        self.c.execute("UPDATE tenant_budgets SET token_limit = 200000 WHERE tenant_id = 'tn_a'"); self.c.commit()
        cancelled = {"v": False}
        with self.assertRaises(HI.IntelligenceError):
            HI.run_agent(self.c, self.hid, self.ag["agent_id"], "hello",
                         provider=providers.MockProvider(), signal=lambda: cancelled["v"] or True)
        chain = HI.ProviderChain([({"kind": "mock"}, providers.MockProvider())])
        with self.assertRaises(HI.IntelligenceError):
            chain.infer(self.c, "tn_a", [{"role": "user", "content": "x"}], signal=lambda: True)

    def test_dynamic_provider_specs_and_credential_safety(self):
        with mock.patch.dict(os.environ, {
            "ERG_HIVE_PROVIDERS": json.dumps([
                {"kind": "openrouter", "model": "free-model", "key_env": "OPENROUTER_API_KEY"},
                {"kind": "mock", "model": "mock"},
            ]),
            "OPENROUTER_API_KEY": "secret-should-never-appear",
            "POLSIA_PROVIDER": "",
        }, clear=False):
            specs = HI.resolve_provider_specs()
            self.assertEqual(specs[0]["kind"], "openrouter")
            self.assertEqual(HI.build_provider(specs[0]).model, "free-model")
            st = HI.qualification_status()
            self.assertTrue(st["genuine_live_provider_configured"])
            text = json.dumps(st)
            self.assertNotIn("secret-should-never-appear", text)
            self.assertIn("env:OPENROUTER_API_KEY", text)
        # raw key fields in specs are rejected
        with mock.patch.dict(os.environ, {"ERG_HIVE_PROVIDERS": json.dumps([{"kind": "openrouter", "key": "x"}])}):
            with self.assertRaises(HI.IntelligenceError):
                HI.resolve_provider_specs()

    def test_provider_readiness_diagnostics_no_secret_values(self):
        env = {"ERG_HIVE_PROVIDERS": json.dumps([
            {"kind": "openrouter", "model": "free-model", "key_env": "OPENROUTER_API_KEY"},
            {"kind": "mock", "model": "mock"}]), "OPENROUTER_API_KEY": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            r = HI.provider_readiness()
            self.assertEqual(r["status"], "blocked_no_live_provider")
            states = {p["kind"]: p["status"] for p in r["providers"]}
            self.assertEqual(states["openrouter"], "credential_missing")
            self.assertEqual(states["mock"], "simulated_fixture")
            self.assertTrue(r["blockers"])
        with mock.patch.dict(os.environ, {"ERG_HIVE_PROVIDERS": json.dumps([
                {"kind": "openrouter", "model": "free-model", "key_env": "OPENROUTER_API_KEY"}]),
                "OPENROUTER_API_KEY": "super-secret-value"}, clear=False):
            r2 = HI.provider_readiness()
            self.assertNotIn("super-secret-value", json.dumps(r2))
            self.assertEqual(r2["providers"][0]["status"], "credential_reference_present_unverified")
            self.assertTrue(r2["genuine_live_provider_configured"])

    def test_qualification_honest_without_live_credentials(self):
        env = {"POLSIA_PROVIDER": "mock", "ERG_HIVE_PROVIDERS": "", "OPENROUTER_API_KEY": "", "OPENCODE_GO_API_KEY": "",
               "OPENAI_API_KEY": "", "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "", "GROQ_API_KEY": "",
               "MISTRAL_API_KEY": "", "HF_TOKEN": "", "DEEPSEEK_API_KEY": "", "XAI_API_KEY": "",
               "ERG_HIVE_OLLAMA_URL": ""}
        with mock.patch.dict(os.environ, env, clear=False):
            st = HI.qualification_status()
            self.assertFalse(st["genuine_live_provider_configured"])
            self.assertFalse(any(c["configured"] for c in st["credential_refs"].values()))

    def test_debate_consensus_and_shared_dependency(self):
        _agent(self.c, self.hid, "second", ["research"])
        reply = json.dumps({"answer": "Adopt strategy A", "confidence": 0.8, "rationale": "strong fit"})
        out = HI.debate(self.c, self.hid, "strategy", "Choose the market strategy",
                        provider=providers.MockProvider(reply=reply), rounds=2)
        self.assertEqual(out["decision"]["status"], "consensus")
        self.assertTrue(out["independence"]["shared_dependency"])
        self.assertTrue(out["independence"]["simulated"])
        self.assertFalse(out["independence"]["genuine_inference"])
        self.assertGreaterEqual(len(out["transcript"]), 2)

    def test_independent_verification_and_shared_dependency_report(self):
        producer = _agent(self.c, self.hid, "producer", ["research"])
        verifier = _agent(self.c, self.hid, "verifier", ["research"])
        result = {"answer": 42}
        digest = "sha256:" + hashlib.sha256(json.dumps(result, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        task = hive.dispatch_task(self.c, self.hid, "research", {"q": "x"}, owner_agent_id=producer["agent_id"])
        claim = hive.claim_task(self.c, self.hid, task["task_id"], producer["agent_id"])
        hive.complete_task(self.c, self.hid, task["task_id"], claim["lease_token"], result, digest)
        with self.assertRaises(hive.HiveError):
            HI.verify_with_agent(self.c, self.hid, task["task_id"], producer["agent_id"],
                                 provider=providers.MockProvider(reply='{"answer":"verified","confidence":0.9,"rationale":"ok"}'))
        vout = HI.verify_with_agent(
            self.c, self.hid, task["task_id"], verifier["agent_id"],
            provider=providers.MockProvider(reply='{"answer":"verified","confidence":0.9,"rationale":"recomputed"}'),
            producer_provenance={"provider": "openrouter", "model": "free-model"},
            recompute=lambda r: digest)
        self.assertTrue(vout["verified"])
        self.assertTrue(vout["simulated"])
        self.assertFalse(vout["genuine_inference"])
        self.assertFalse(vout["independence"]["shared_dependency"])
        # rejection path leaves task unverified
        task2 = hive.dispatch_task(self.c, self.hid, "research", {"q": "y"}, owner_agent_id=producer["agent_id"])
        c2 = hive.claim_task(self.c, self.hid, task2["task_id"], producer["agent_id"])
        hive.complete_task(self.c, self.hid, task2["task_id"], c2["lease_token"], {"answer": 1}, digest)
        rout = HI.verify_with_agent(
            self.c, self.hid, task2["task_id"], verifier["agent_id"],
            provider=providers.MockProvider(reply='{"answer":"rejected","confidence":0.7,"rationale":"wrong"}'))
        self.assertFalse(rout["verified"])
        self.assertIsNone(self.c.execute("SELECT verified_by FROM hive_tasks WHERE id=?", (task2["task_id"],)).fetchone()[0])

    def test_reflection_and_learning_from_task(self):
        reply = json.dumps({"answer": "Verify inputs before paying", "confidence": 0.8,
                            "rationale": "Add validation step"})
        r = HI.reflect(self.c, self.hid, self.ag["agent_id"], "failed",
                       {"error": "bad input"}, provider=providers.MockProvider(reply=reply))
        self.assertIn("Verify", r["lesson"])
        self.assertTrue(r["simulated"])
        task = hive.dispatch_task(self.c, self.hid, "research", {"q": "x"}, owner_agent_id=self.ag["agent_id"])
        claim = hive.claim_task(self.c, self.hid, task["task_id"], self.ag["agent_id"])
        digest = "sha256:" + "a" * 64
        hive.complete_task(self.c, self.hid, task["task_id"], claim["lease_token"], {"ok": True}, digest)
        l = HI.learn_from_task(self.c, self.hid, task["task_id"], provider=providers.MockProvider(reply=reply))
        self.assertIn("lesson_id", l)
        self.assertTrue(hive.recall(self.c, self.hid, kind="lesson"))


if __name__ == "__main__":
    unittest.main()
