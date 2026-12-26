"""POL-F102: deterministic contract fixtures for the ecosystem consumer adapters."""
from __future__ import annotations
import json, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import integration as I


class Router:
    """Deterministic fake upstream implementing the pinned contracts."""
    def __init__(self):
        self.requests = []
        self.statuses = {}          # path -> [status,...] sequence
        self.revision = "afe45f43"; self.fail_pin = False; self.timeout = set()
    def __call__(self, method, url, headers, body):
        self.requests.append({"method": method, "url": url, "headers": headers,
                              "body": json.loads(body.decode()) if body else None})
        path = url.split("://", 1)[-1].split("/", 1)[-1]
        if any(path.endswith(t) for t in self.timeout): raise TimeoutError("slow")
        seq = self.statuses.get(path)
        if seq:
            st = seq.pop(0)
            if st != 200: return st, {"X-Upstream-Revision": self.revision}, {"error": "busy"}
        rev = "ffffffff" if self.fail_pin else self.revision
        if path == "health": return 200, {"X-Upstream-Revision": rev}, {"status": "ok"}
        if path == "v1/models": return 200, {"X-Upstream-Revision": rev}, {"data": [{"id": "genesis-native"}]}
        if path == "v1/tools": return 200, {"X-Upstream-Revision": rev}, {"tools": []}
        if path == "v1/agent": return 200, {"X-Upstream-Revision": rev}, {"output": "plan: step 1"}
        if path == "v1/chat/completions": return 200, {"X-Upstream-Revision": rev}, {"text": "chat answer"}
        if path == "programme/tasks": return 200, {"X-Upstream-Revision": rev}, {"task_id": "t-1"}
        if path.endswith("/lease"): return 200, {"X-Upstream-Revision": rev}, {"lease_token": "fence-1", "expires_in": 60}
        if path.endswith("/heartbeat"): return 200, {"X-Upstream-Revision": rev}, {"ok": True}
        if path.endswith("/complete"): return 200, {"X-Upstream-Revision": rev}, {"state": "done"}
        if path == "programme/recover": return 200, {"X-Upstream-Revision": rev}, {"recovered": 0}
        if path == "bridge/v1/executions": return 200, {"X-Upstream-Revision": rev}, {"execution_id": "ex-1", "state": "planned"}
        if path.endswith("/checkpoint"): return 200, {"X-Upstream-Revision": rev}, {"step": "c1"}
        if path.endswith("/verify"): return 200, {"X-Upstream-Revision": rev}, {"verified": True}
        if path.endswith("/finalise"): return 200, {"X-Upstream-Revision": rev}, {"state": "finalised"}
        return 404, {}, {"error": "not found"}


class TestPins(unittest.TestCase):
    def test_pins_file_matches_code(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        data = json.load(open(os.path.join(root, "contracts", "ecosystem_pins.json")))
        for k, pin in I.PINS.items():
            self.assertEqual(data["upstreams"][k]["pinned_revision"], pin)
        self.assertEqual(I.GenesisClient.exposure, "internal")


class TestGenesis(unittest.TestCase):
    def test_contract_calls_and_provenance(self):
        r = Router(); g = I.GenesisClient("http://127.0.0.1:9000", transport=r)
        self.assertEqual(g.health()["status"], "ok")
        self.assertEqual(g.models()["data"][0]["id"], "genesis-native")
        self.assertIn("plan", g.agent("make a plan", session_id="s1", idempotency_key="k-1")["output"])
        self.assertEqual(r.requests[-1]["headers"]["X-Idempotency-Key"], "k-1")
        self.assertEqual(r.requests[-1]["headers"]["X-Ergynth-Pin"], "afe45f43")
        prov = g.provenance()
        self.assertEqual(prov["state"], "contract-tested"); self.assertEqual(prov["calls"], 3)
        self.assertFalse(any("sk-" in json.dumps(c) for c in g.calls))

    def test_negative_cases(self):
        r = Router(); g = I.GenesisClient("http://127.0.0.1:9000", transport=r)
        with self.assertRaises(I.UpstreamError): g.agent("x")                 # idempotency key required
        r.revision = "ffffffff"
        with self.assertRaises(I.UpstreamError) as cm: g.models()             # revision mismatch refused
        self.assertIn("does not match pinned", str(cm.exception))
        r.revision = "afe45f43"; r.timeout = {"v1/models"}
        with self.assertRaises(I.UpstreamError) as cm: g.models()             # timeout, not retried
        self.assertIn("timeout", str(cm.exception))
        self.assertEqual(len(g.calls), 2)                                      # no retry on timeout
        with self.assertRaises(I.UpstreamError): I.GenesisClient("http://x").health()   # no transport → refused

    def test_transient_retry_is_bounded(self):
        r = Router(); g = I.GenesisClient("http://127.0.0.1:9000", transport=r)
        r.statuses["v1/models"] = [503]
        self.assertIn("data", g.models())                                     # 503 then success
        r.statuses["v1/models"] = [503, 503]
        with self.assertRaises(I.UpstreamError) as cm: g.models()
        self.assertEqual(cm.exception.status, 503)                             # only one retry


class TestAetheriusOne(unittest.TestCase):
    def test_task_lease_digest_lifecycle(self):
        r = Router(); r.revision = "becb3e05"; a = I.AetheriusOneClient("http://127.0.0.1:9100", transport=r)
        t = a.register_task({"title": "plan", "requirement": "POL-WP-050a"}, "idem-1")
        self.assertEqual(t["task_id"], "t-1")
        lease = a.acquire_lease("t-1", "worker-7")
        self.assertEqual(lease["lease_token"], "fence-1")
        self.assertTrue(a.heartbeat("t-1", "fence-1")["ok"])
        self.assertEqual(a.complete("t-1", "fence-1", "sha256:abc")["state"], "done")
        self.assertEqual(r.requests[-1]["body"]["evidence_digest"], "sha256:abc")
        with self.assertRaises(I.UpstreamError): a.complete("t-1", "fence-1", "")     # digest mandatory
        with self.assertRaises(I.UpstreamError): a.register_task({"x": 1}, "")         # idempotency mandatory


class TestAgentBridge(unittest.TestCase):
    def test_execution_lifecycle(self):
        r = Router(); r.revision = "5c700d65"; b = I.AgentBridgeClient("http://127.0.0.1:9200", transport=r)
        self.assertEqual(b.start("ex-1", {"steps": ["read"]}, "crm.read", "k-ex")["state"], "planned")
        self.assertEqual(b.checkpoint("ex-1", "c1", {"n": 1})["step"], "c1")
        self.assertTrue(b.verify("ex-1", {"digest": "sha256:abc"})["verified"])
        self.assertEqual(b.finalise("ex-1", {"ok": True})["state"], "finalised")
        self.assertEqual(r.requests[0]["headers"]["X-Idempotency-Key"], "k-ex")
        with self.assertRaises(I.UpstreamError): b.start("ex-2", {}, "crm.read", "")
        with self.assertRaises(I.UpstreamError): I.AgentBridgeClient("http://x").start("ex-3", {}, "crm.read", "k3")   # no live transport
        self.assertEqual(b.provenance()["upstream"], "agent_bridge")


if __name__ == "__main__":
    unittest.main()
