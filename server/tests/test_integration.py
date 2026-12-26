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
        if path == "v1/agent": return 200, {"X-Upstream-Revision": rev}, {"result": "plan: step 1"}
        if path == "v1/chat/completions": return 200, {"X-Upstream-Revision": rev}, {"choices": [{"message": {"content": "chat answer"}}]}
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
        out = g.agent("make a plan", idempotency_key="k-1")
        self.assertIn("plan", out["result"])
        body = r.requests[-1]["body"]
        self.assertEqual(body, {"task": "make a plan"})                  # F116: upstream field is 'task'
        self.assertNotIn("prompt", body)
        self.assertEqual(r.requests[-1]["headers"]["X-Idempotency-Key"], "k-1")
        self.assertEqual(r.requests[-1]["headers"]["X-Ergynth-Pin"], "afe45f43")
        self.assertEqual(g.run("make a plan", idempotency_key="k-2"), "plan: step 1")
        self.assertEqual(g.chat([{"role": "user", "content": "hi"}])["text"], "chat answer")   # choices[0].message.content
        prov = g.provenance()
        self.assertEqual(prov["state"], "contract-tested"); self.assertEqual(prov["calls"], 5)
        self.assertFalse(any("sk-" in json.dumps(c) for c in g.calls))

    def test_negative_cases(self):
        r = Router(); g = I.GenesisClient("http://127.0.0.1:9000", transport=r)
        with self.assertRaises(I.UpstreamError): g.agent("x", "")
        with self.assertRaises(I.UpstreamError): g.run("x")              # idempotency key required for run
        r.revision = "ffffffff"
        with self.assertRaises(I.UpstreamError) as cm: g.models()      # revision mismatch refused
        self.assertIn("does not match pinned", str(cm.exception))
        r.revision = "afe45f43"; r.timeout = {"v1/models"}
        with self.assertRaises(I.UpstreamError) as cm: g.models()      # real deadline, not retried
        self.assertIn("timeout", str(cm.exception))
        self.assertEqual(len(g.calls), 2)                              # revision-mismatch call + timeout call
        with self.assertRaises(I.UpstreamError): I.GenesisClient("http://x").health()

    def test_f118_missing_revision_header_is_refused(self):
        calls = {"n": 0}
        def no_rev(method, url, headers, body):
            calls["n"] += 1
            return 200, {}, {"data": []}
        g = I.GenesisClient("http://127.0.0.1:9000", transport=no_rev)
        with self.assertRaises(I.UpstreamError) as cm: g.models()
        self.assertIn("did not report a revision", str(cm.exception))
        self.assertEqual(calls["n"], 1)                                 # 200 with missing pin: no retry

    def test_transient_retry_is_bounded(self):
        r = Router(); g = I.GenesisClient("http://127.0.0.1:9000", transport=r)
        r.statuses["v1/models"] = [503]
        self.assertIn("data", g.models())                               # GET 503 then success
        self.assertEqual(sum(1 for c in g.calls if c["path"] == "/v1/models"), 2)
        r.statuses["v1/models"] = [503, 503]
        with self.assertRaises(I.UpstreamError) as cm: g.models()
        self.assertEqual(cm.exception.status, 503)
        # F118: state-changing call without idempotency key is never retried
        r.statuses["programme/tasks"] = [503]
        a = I.AetheriusOneClient("http://127.0.0.1:9100", transport=r); r.revision = "becb3e05"
        with self.assertRaises(I.UpstreamError): a._call("POST", "/programme/tasks", {"x": 1}, None)
        self.assertEqual(sum(1 for c in a.calls if c["path"] == "/programme/tasks"), 1)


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
