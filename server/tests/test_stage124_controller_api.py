import json, os, tempfile, unittest
from server import api as api_mod, db


class ControllerApiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "capi.db")
        self.database = db.Database(self.path); self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        st, p = self.call("POST", "/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "One"})
        self.token = p["data"]["token"]

    def tearDown(self):
        self.td.cleanup()

    def call(self, method, path, body=None, token=None):
        tok = getattr(self, "token", None) if token is None else token
        return self.api.handle(method, "/api/v1" + path, body, tok, "test")

    def test_controller_api_dispatch_outbox_and_outcome(self):
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "Controller API", "reviewer_id": "rev", "executor_id": "exec", "budget_minor": 10, "idempotency_key": "c1"})
        self.assertEqual(st, 201, p); cid = p["data"]["id"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/controller-start", {})
        self.assertEqual(st, 200, p); self.assertEqual(p["data"]["cycle"]["status"], "running")
        st, p = self.call("POST", "/ai-collaboration/workers", {"worker_id": "worker-api", "capabilities": ["engineering"]})
        self.assertEqual(st, 201, p)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "ready"})
        parent = p["data"]["message"]["id"]
        decision = json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "summary": "go",
                               "next_tasks": [{"capability": "engineering", "instruction": "implement work", "requirement_ids": ["R-1"]}]})
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/review", {"parent_message_id": parent, "content": decision, "provider_id": "p"})
        self.assertEqual(st, 201, p)
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/dispatch", {"worker_id": "worker-api", "lease_seconds": 30, "budget_amount": 4})
        self.assertEqual(st, 200, p); self.assertTrue(p["data"]["dispatched"])
        lease = p["data"]["lease"]
        st, out = self.call("GET", "/ai-collaboration/cycles/" + cid + "/outbox")
        self.assertEqual(st, 200, out); self.assertTrue(any(e["event_type"] == "work_dispatched" for e in out["data"]))
        st, done = self.call("POST", "/ai-collaboration/cycles/" + cid + "/complete", {"lease_id": lease["lease_id"], "lease_token": lease["lease_token"], "fencing_token": lease["fencing_token"], "worker_id": "worker-api", "evidence_digest": "sha256:abc", "evidence_reference": "docs/evidence/e.json"})
        self.assertEqual(st, 200, done)
        st, o = self.call("POST", "/ai-collaboration/cycles/" + cid + "/outcome", {"outcome": "RATE_LIMITED", "payload": {"retry_after": 30}, "provider_id": "p", "model_id": "m", "reviewer_id": "rev"})
        self.assertEqual(st, 201, o)
        st, cyc = self.call("GET", "/ai-collaboration/cycles/" + cid)
        self.assertEqual(cyc["data"]["status"], "paused")
        st, rec = self.call("POST", "/ai-collaboration/cycles/" + cid + "/controller-recover", {})
        self.assertEqual(st, 200, rec)


if __name__ == "__main__": unittest.main()
