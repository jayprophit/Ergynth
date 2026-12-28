import json, os, tempfile, unittest
from server import api as api_mod, db


class CollabApiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "api.db")
        self.database = db.Database(self.path); self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)
        self.token, self.user = self.register("owner@example.com", "Tenant One")
        self.token2, self.user2 = self.register("other@example.com", "Tenant Two")

    def tearDown(self):
        self.td.cleanup()

    def call(self, method, path, body=None, token=None):
        return self.api.handle(method, "/api/v1" + path, body, token, "test")

    def register(self, email, tenant):
        st, p = self.call("POST", "/auth/register", {"email": email, "password": "correct horse battery", "tenant_name": tenant})
        self.assertEqual(st, 201, p)
        return p["data"]["token"], p["data"]["user"]

    def make_cycle(self, token=None, key="c1"):
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "Stage 123 integration qualification",
            "reviewer_id": "reviewer:kai", "executor_id": "executor:pi", "budget_minor": 10, "idempotency_key": key}, token or self.token)
        self.assertEqual(st, 201, p)
        return p["data"]

    def test_authentication_and_tenant_isolation_on_every_route(self):
        c = self.make_cycle()
        cid = c["id"]
        # no token / bad token on reads and writes
        for method, path, body in [("GET", "/ai-collaboration/cycles", None),
                                   ("POST", "/ai-collaboration/cycles", {"objective": "x", "reviewer_id": "r", "executor_id": "e"}),
                                   ("GET", "/ai-collaboration/cycles/" + cid, None),
                                   ("POST", "/ai-collaboration/cycles/" + cid + "/checkpoint", {})]:
            st, p = self.call(method, path, body, None)
            self.assertEqual(st, 401, (path, p))
            st, p = self.call(method, path, body, "invalid-token")
            self.assertEqual(st, 401, (path, p))
        # cross-tenant read and every mutation rejected
        st, p = self.call("GET", "/ai-collaboration/cycles/" + cid, None, self.token2)
        self.assertEqual(st, 404, p)
        for action, body in [("report", {"summary": "x"}), ("checkpoint", {}), ("recover", {}),
                             ("pause", {}), ("resume", {}), ("emergency-stop", {"reason": "x"}),
                             ("budget-reserve", {"amount_minor": 1, "idempotency_key": "x"}),
                             ("lease-acquire", {"work_item_id": "missing", "worker_id": "worker-1"}),
                             ("review", {"parent_message_id": "missing", "content": "{}"})]:
            st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/" + action, body, self.token2)
            self.assertEqual(st, 404, (action, p))

    def test_expired_logout_token_rejected(self):
        st, p = self.call("POST", "/auth/logout", None, self.token)
        self.assertEqual(st, 204, p)
        st, p = self.call("GET", "/ai-collaboration/cycles", None, self.token)
        self.assertEqual(st, 401, p)

    def test_cycle_create_validation_idempotency_and_duplicate(self):
        c = self.make_cycle()
        c2 = self.make_cycle()
        self.assertTrue(c2["duplicate"]); self.assertEqual(c["id"], c2["id"])
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "", "reviewer_id": "r", "executor_id": "e"}, self.token)
        self.assertEqual(st, 422, p)
        st, p = self.call("POST", "/ai-collaboration/cycles", {"objective": "x", "reviewer_id": "", "executor_id": "e", "idempotency_key": "bad"}, self.token)
        self.assertEqual(st, 422, p)
        st, p = self.call("GET", "/ai-collaboration/protocols", None, self.token)
        self.assertEqual(st, 200, p)

    def test_report_review_validation_quarantine_and_work_creation(self):
        c = self.make_cycle(); cid = c["id"]
        st, rep = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "tests pass", "changed_paths": ["a.py"], "evidence_refs": ["docs/evidence/a.json"]}, self.token)
        self.assertEqual(st, 201, rep)
        parent = rep["data"]["message"]["id"]
        # unsafe/invalid reviewer instructions rejected by production API
        for bad in ["not json",
                    json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "next_tasks": [{"capability": "shell", "instruction": "run", "requirement_ids": []}]}),
                    json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "next_tasks": [{"capability": "engineering", "instruction": "sudo rm -rf /", "requirement_ids": []}]}),
                    json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "next_tasks": [{"capability": "engineering", "instruction": "bypass approval", "requirement_ids": []}]})]:
            st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/review", {"parent_message_id": parent, "content": bad, "provider_id": "p"}, self.token)
            self.assertEqual(st, 422, (bad[:60], p))
        good = json.dumps({"decision": "revise", "instructions": ["Implement parser safely"], "findings": ["missing tests"], "evidence_checked": True,
            "summary": "changes required", "next_tasks": [{"capability": "engineering", "instruction": "Add parser tests", "requirement_ids": ["R-1"]}]})
        st, ok = self.call("POST", "/ai-collaboration/cycles/" + cid + "/review", {"parent_message_id": parent, "content": good, "provider_id": "p", "idempotency_key": "resp1"}, self.token)
        self.assertEqual(st, 201, ok)
        self.assertEqual(len(ok["data"]["work_items"]), 1)
        st, msgs = self.call("GET", "/ai-collaboration/cycles/" + cid + "/messages", None, self.token)
        self.assertEqual(st, 200, msgs); self.assertTrue(any(m["role"] == "review_response" for m in msgs["data"]))
        st, events = self.call("GET", "/ai-collaboration/cycles/" + cid + "/events", None, self.token)
        self.assertEqual(st, 200, events); self.assertGreaterEqual(len(events["data"]), 3)

    def test_checkpoint_authentication_tamper_and_recovery(self):
        c = self.make_cycle(); cid = c["id"]
        st, chk = self.call("POST", "/ai-collaboration/cycles/" + cid + "/checkpoint", {"note": "sealed"}, self.token)
        self.assertEqual(st, 201, chk); self.assertTrue(chk["data"]["authenticated"])
        st, rec = self.call("POST", "/ai-collaboration/cycles/" + cid + "/recover", {}, self.token)
        self.assertEqual(st, 200, rec); self.assertTrue(rec["data"]["authenticated"])
        conn = self.database.connect()
        conn.execute("UPDATE collaboration_checkpoints SET state_json='{}' WHERE id=?", (chk["data"]["checkpoint_id"],)); conn.commit(); conn.close()
        st, bad = self.call("POST", "/ai-collaboration/cycles/" + cid + "/recover", {}, self.token)
        self.assertEqual(st, 422, bad)

    def test_budget_reserve_settle_release_duplicate_and_exhaustion(self):
        c = self.make_cycle(); cid = c["id"]
        st, r1 = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-reserve", {"amount_minor": 6, "idempotency_key": "bk1"}, self.token)
        self.assertEqual(st, 201, r1)
        st, r2 = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-reserve", {"amount_minor": 6, "idempotency_key": "bk1"}, self.token)
        self.assertTrue(r2["data"]["duplicate"])
        st, over = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-reserve", {"amount_minor": 5, "idempotency_key": "bk2"}, self.token)
        self.assertEqual(st, 422, over)
        st, rel = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-settle", {"reservation_id": r1["data"]["id"], "status": "released"}, self.token)
        self.assertEqual(st, 200, rel); self.assertTrue(rel["data"]["changed"])
        st, again = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-settle", {"reservation_id": r1["data"]["id"], "status": "released"}, self.token)
        self.assertFalse(again["data"]["changed"])
        st, neg = self.call("POST", "/ai-collaboration/cycles/" + cid + "/budget-reserve", {"amount_minor": -1, "idempotency_key": "bad"}, self.token)
        self.assertEqual(st, 422, neg)

    def test_lease_acquire_release_invalid_worker_duplicate_token_and_terminal(self):
        c = self.make_cycle(); cid = c["id"]
        st, rep = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "x"}, self.token)
        parent = rep["data"]["message"]["id"]
        good = json.dumps({"decision": "revise", "instructions": [], "findings": [], "evidence_checked": True, "summary": "go",
                           "next_tasks": [{"capability": "engineering", "instruction": "fix tests", "requirement_ids": ["R-1"]}]})
        st, rv = self.call("POST", "/ai-collaboration/cycles/" + cid + "/review", {"parent_message_id": parent, "content": good, "provider_id": "p"}, self.token)
        self.assertEqual(st, 201, rv); wi = rv["data"]["work_items"][0]
        for wid in ("worker-1", "worker-2"):
            st, reg = self.call("POST", "/ai-collaboration/workers", {"worker_id": wid, "capabilities": ["engineering"]}, self.token)
            self.assertEqual(st, 201, reg)
        st, badw = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-acquire", {"work_item_id": wi, "worker_id": "bad worker!"}, self.token)
        self.assertEqual(st, 422, badw)
        st, lease = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-acquire", {"work_item_id": wi, "worker_id": "worker-1", "lease_seconds": 30}, self.token)
        self.assertEqual(st, 201, lease); tok = lease["data"]["lease_token"]; lid = lease["data"]["lease_id"]
        st, dup = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-acquire", {"work_item_id": wi, "worker_id": "worker-2"}, self.token)
        self.assertEqual(st, 422, dup)
        st, wrong = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-release", {"lease_id": lid, "lease_token": "wrong"}, self.token)
        self.assertEqual(st, 422, wrong)
        st, stop = self.call("POST", "/ai-collaboration/cycles/" + cid + "/emergency-stop", {"reason": "qualification"}, self.token)
        self.assertEqual(st, 200, stop); self.assertEqual(stop["data"]["effective_cancellation"]["revoked_leases"], 1)
        st, rel = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-release", {"lease_id": lid, "lease_token": tok}, self.token)
        self.assertFalse(rel["data"]["changed"])
        # terminal/emergency cycle rejects dispatch and leases
        st, terminal_rep = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "after stop"}, self.token)
        self.assertEqual(st, 409, terminal_rep)
        st, terminal_rv = self.call("POST", "/ai-collaboration/cycles/" + cid + "/review", {"parent_message_id": parent, "content": good, "provider_id": "p2"}, self.token)
        self.assertEqual(st, 409, terminal_rv)
        st, terminal_lease = self.call("POST", "/ai-collaboration/cycles/" + cid + "/lease-acquire", {"work_item_id": wi, "worker_id": "worker-1"}, self.token)
        self.assertEqual(st, 422, terminal_lease)

    def test_pause_resume_and_inbox(self):
        c = self.make_cycle(); cid = c["id"]
        st, p = self.call("POST", "/ai-collaboration/cycles/" + cid + "/pause", {}, self.token); self.assertEqual(st, 200, p)
        st, blocked = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "x"}, self.token); self.assertEqual(st, 409, blocked)
        st, r = self.call("POST", "/ai-collaboration/cycles/" + cid + "/resume", {}, self.token); self.assertEqual(st, 200, r)
        st, rep = self.call("POST", "/ai-collaboration/cycles/" + cid + "/report", {"summary": "resumed"}, self.token); self.assertEqual(st, 201, rep)
        st, inbox = self.call("GET", "/ai-collaboration/inbox?recipient_id=reviewer:kai", None, self.token)
        self.assertEqual(st, 200, inbox); self.assertTrue(any(m["id"] == rep["data"]["message"]["id"] for m in inbox["data"]))
        st, bad_inbox = self.call("GET", "/ai-collaboration/inbox", None, self.token); self.assertEqual(st, 422, bad_inbox)


if __name__ == "__main__": unittest.main()
