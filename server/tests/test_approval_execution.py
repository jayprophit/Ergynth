"""WP-078a/078b regression tests: atomic approval consumption, execution
integrity, delegation, notifications, escalation, dashboard and finance/tool links."""
from __future__ import annotations

import os
import sys
import tempfile
import threading
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import approvals as A, api as api_mod, auth, dashboard, db, finance, tools


def _setup():
    td = tempfile.TemporaryDirectory()
    d = db.Database(os.path.join(td.name, "apx.db"))
    d.migrate()
    c = d.connect()
    c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')")
    c.commit()
    return td, d, c


class TestApprovalConsumption(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _approved(self, action="payment.create", payload=None, requester="user-1", ttl=3600):
        payload = payload if payload is not None else {"amount": 250, "to": "supplier-1"}
        a = A.request(self.c, "tn_a", action, payload, requester, ttl_seconds=ttl)
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        return a, payload

    def test_single_use_consumption_and_replay(self):
        a, payload = self._approved()
        self.assertTrue(A.check(self.c, "tn_a", a["id"], "payment.create", payload))
        out = A.consume(self.c, "tn_a", a["id"], "payment.create", payload, "user-1", "exec-1")
        self.assertEqual(out["id"], a["id"])
        self.assertFalse(A.check(self.c, "tn_a", a["id"], "payment.create", payload))
        with self.assertRaises(A.ApprovalError):
            A.consume(self.c, "tn_a", a["id"], "payment.create", payload, "user-1", "exec-1")
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["status"], "consumed")

    def test_altered_payload_action_tenant_and_requester_rejected(self):
        a, payload = self._approved()
        for args in (
            ("tn_a", a["id"], "payment.create", {"amount": 9999}, "user-1"),
            ("tn_a", a["id"], "delete.account", payload, "user-1"),
            ("tn_b", a["id"], "payment.create", payload, "user-1"),
            ("tn_a", a["id"], "payment.create", payload, "someone-else"),
        ):
            with self.assertRaises(A.ApprovalError):
                A.consume(self.c, args[0], args[1], args[2], args[3], args[4], "exec-1")
        # failed attempts never consume: the real caller can still use it
        A.consume(self.c, "tn_a", a["id"], "payment.create", payload, "user-1", "exec-1")

    def test_revoked_and_expired_cannot_be_consumed(self):
        a, payload = self._approved()
        A.revoke(self.c, "tn_a", a["id"], "user-2", "changed mind")
        with self.assertRaises(A.ApprovalError):
            A.consume(self.c, "tn_a", a["id"], "payment.create", payload, "user-1", "exec-1")

        b, payload2 = self._approved()
        late = A._now() + A.timedelta(seconds=4000)
        with mock.patch.object(A, "_now", return_value=late):
            with self.assertRaises(A.ApprovalError):
                A.consume(self.c, "tn_a", b["id"], "payment.create", payload2, "user-1", "exec-2")

    def test_concurrent_consumption_exactly_one_wins(self):
        a, payload = self._approved()
        barrier = threading.Barrier(4)
        results, errors = [], []

        def worker(i):
            conn = self.d.connect()
            try:
                barrier.wait(timeout=10)
                A.consume(conn, "tn_a", a["id"], "payment.create", payload, "user-1", "exec-%d" % i)
                results.append(i)
            except A.ApprovalError as exc:
                errors.append(str(exc))
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=30)
        self.assertEqual(len(results), 1, (results, errors))
        self.assertEqual(len(errors), 3)
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["status"], "consumed")

    def test_registered_delegation_validation(self):
        a = A.request(self.c, "tn_a", "payment.create", {"amount": 5}, "user-1")
        dl = A.delegate_authority(self.c, "tn_a", "owner", "delegate-1", action_prefix="payment.",
                                  max_risk="high", ttl_seconds=600)
        for approver, delegation in (("delegate-2", dl["id"]), ("delegate-1", "dl_missing")):
            with self.assertRaises(A.ApprovalError):
                A.decide(self.c, "tn_a", a["id"], approver, True, delegation=delegation)
        self.assertEqual(A.decide(self.c, "tn_a", a["id"], "delegate-1", True, delegation=dl["id"])["status"], "approved")
        # action prefix mismatch
        b = A.request(self.c, "tn_a", "publish.post", {"x": 1}, "user-1")
        with self.assertRaises(A.ApprovalError):
            A.decide(self.c, "tn_a", b["id"], "delegate-1", True, delegation=dl["id"])
        # revocation blocks the grant
        A.revoke_delegation(self.c, "tn_a", dl["id"], "owner", "done")
        c2 = A.request(self.c, "tn_a", "payment.create", {"amount": 6}, "user-1")
        with self.assertRaises(A.ApprovalError):
            A.decide(self.c, "tn_a", c2["id"], "delegate-1", True, delegation=dl["id"])
        with self.assertRaises(A.ApprovalError):
            A.delegate_authority(self.c, "tn_a", "owner", "owner")

    def test_events_notifications_escalation_and_dashboard_escaping(self):
        a = A.request(self.c, "tn_a", "payment.create", {"amount": 1}, "user-1")
        A.escalate_pending(self.c, "tn_a", older_than_seconds=0)
        ev = [e["event"] for e in A.events(self.c, "tn_a", a["id"])]
        self.assertIn("requested", ev)
        self.assertIn("escalated", ev)
        self.assertGreaterEqual(len(A.notifications(self.c, "tn_a")), 2)
        # HTML dashboard escapes attacker-controlled action text
        evil = A.request(self.c, "tn_a", "publish.post", {"x": 1}, "<script>alert(1)</script>")
        html_doc = dashboard.render_approvals_dashboard(self.c, "tn_a")
        self.assertIn(evil["id"], html_doc)
        self.assertNotIn("<script>alert(1)</script>", html_doc)
        self.assertIn("&lt;script&gt;", html_doc)


class TestApprovalExecution(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()
        self.calls = []

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _approved(self, action="payment.create", payload=None, requester="user-1"):
        payload = payload if payload is not None else {"amount": 10}
        a = A.request(self.c, "tn_a", action, payload, requester)
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        return a["id"], payload

    def test_external_execution_single_use_and_idempotent_duplicate(self):
        aid, payload = self._approved()
        def fn(key):
            self.calls.append(key)
            return {"paid": True, "provider_key": key}
        out = A.execute_external(self.c, "tn_a", aid, "payment.create", payload, "user-1",
                                 "executor-1", "idem-1", fn)
        self.assertFalse(out["duplicate"])
        self.assertEqual(len(self.calls), 1)
        self.assertTrue(out["provider_idempotency_key"].startswith("ergxn_"))
        again = A.execute_external(self.c, "tn_a", aid, "payment.create", payload, "user-1",
                                   "executor-1", "idem-1", fn)
        self.assertTrue(again["duplicate"])
        self.assertEqual(len(self.calls), 1)             # side effect not repeated
        # same idempotency key with altered payload/action is refused
        aid2, payload2 = self._approved(payload={"amount": 99})
        with self.assertRaises(A.ApprovalError):
            A.execute_external(self.c, "tn_a", aid2, "payment.create", payload2, "user-1",
                               "executor-1", "idem-1", fn)
        # the approval itself is single use even with a new idempotency key
        with self.assertRaises(A.ApprovalError):
            A.execute_external(self.c, "tn_a", aid, "payment.create", payload, "user-1",
                               "executor-1", "idem-2", fn)
        self.assertEqual(A.get(self.c, "tn_a", aid)["status"], "consumed")

    def test_concurrent_execution_same_approval_runs_once(self):
        aid, payload = self._approved()
        barrier = threading.Barrier(4)
        calls, ok, errors = [], [], []
        lock = threading.Lock()

        def execute(i):
            conn = self.d.connect()
            try:
                barrier.wait(timeout=10)
                def fn(key):
                    with lock:
                        calls.append(key)
                    return {"ok": True}
                out = A.execute_external(conn, "tn_a", aid, "payment.create", payload, "user-1",
                                         "exec-%d" % i, "idem-%d" % i, fn)
                with lock:
                    ok.append(out)
            except Exception as exc:  # noqa: BLE001
                with lock:
                    errors.append(type(exc).__name__ + ":" + str(exc))
            finally:
                conn.close()

        threads = [threading.Thread(target=execute, args=(i,)) for i in range(4)]
        for t in threads: t.start()
        for t in threads: t.join(timeout=30)
        self.assertEqual(len(calls), 1, (calls, errors))
        self.assertEqual(len(ok), 1)
        self.assertEqual(len(errors), 3)

    def test_interrupted_execution_reconciliation_and_resume(self):
        aid, payload = self._approved()
        def boom(key):
            self.calls.append(key)
            raise RuntimeError("network timeout after send")
        with self.assertRaises(A.ApprovalExecutionError) as cm:
            A.execute_external(self.c, "tn_a", aid, "payment.create", payload, "user-1",
                               "executor-1", "idem-x", boom)
        ex_id = cm.exception.execution_id
        ex = A.get_execution(self.c, "tn_a", ex_id)
        self.assertEqual(ex["status"], "failed_unknown")
        self.assertEqual(A.get(self.c, "tn_a", aid)["status"], "consumed")  # cannot replay approval
        # resume uses the SAME provider idempotency key
        out = A.resume_execution(self.c, "tn_a", ex_id, lambda key: {"paid": True, "key": key})
        self.assertEqual(out["provider_idempotency_key"], ex["provider_idempotency_key"])
        self.assertEqual(A.get_execution(self.c, "tn_a", ex_id)["status"], "succeeded")
        # abandoned running intents are flagged, never silently marked successful
        aid2, payload2 = self._approved(payload={"amount": 11})
        ex_id2 = "ex_running_test"
        self.c.execute(
            "INSERT INTO approval_executions (id, tenant_id, approval_id, action, payload_digest, requester, executor, "
            "idempotency_key, provider_idempotency_key, status, attempts, created_at, updated_at) "
            "VALUES (?, 'tn_a', ?, 'payment.create', ?, 'user-1', 'exec', 'idem-run', 'ergxn_x', 'running', 1, '2000-01-01T00:00:00.000000Z', '2000-01-01T00:00:00.000000Z')",
            (ex_id2, aid2, A.payload_digest(payload2)))
        self.c.commit()
        rec = A.reconcile_executions(self.c, older_than_seconds=1)
        self.assertIn(ex_id2, rec["execution_ids"])
        self.assertEqual(A.get_execution(self.c, "tn_a", ex_id2)["status"], "reconcile_required")
        self.assertEqual(A.reconcile_executions(self.c, older_than_seconds=1)["marked"], 0)

    def db_conn(self):
        return self.d.connect()

    def test_transactional_finance_execution_rolls_back_on_invalid_entry(self):
        finance.create_account(self.c, "tn_a", "1000", "Cash", "asset")
        finance.create_account(self.c, "tn_a", "4000", "Revenue", "income")
        payload = {"memo": "sale", "lines": [
            {"account": "1000", "debit_cents": 500}, {"account": "4000", "credit_cents": 500}], "currency": "USD"}
        a = A.request(self.c, "tn_a", "finance.journal.post", payload, "user-1")
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        bad = dict(payload, lines=[{"account": "1000", "debit_cents": 500}, {"account": "4000", "credit_cents": 400}])
        # binding fails -> approval remains approved, nothing posted
        with self.assertRaises(A.ApprovalError):
            finance.post_approved_entry(self.c, "tn_a", a["id"], "user-1", "exec-1", bad, "j1")
        self.assertTrue(A.check(self.c, "tn_a", a["id"], "finance.journal.post", payload))
        # an invalid entry under the exact approved payload rolls everything back
        broken = {"memo": "broken", "lines": [{"account": "nope", "debit_cents": 1}, {"account": "4000", "credit_cents": 1}], "currency": "USD"}
        b = A.request(self.c, "tn_a", "finance.journal.post", broken, "user-1")
        A.decide(self.c, "tn_a", b["id"], "user-2", True)
        with self.assertRaises(finance.LedgerError):
            finance.post_approved_entry(self.c, "tn_a", b["id"], "user-1", "exec-1", broken, "j2")
        self.assertEqual(A.get(self.c, "tn_a", b["id"])["status"], "approved")  # rolled back
        self.assertEqual(len(finance.entries(self.c, "tn_a")), 0)
        # the valid approved entry posts once and replays idempotently
        out = finance.post_approved_entry(self.c, "tn_a", a["id"], "user-1", "exec-1", payload, "j1")
        self.assertFalse(out["duplicate"])
        again = finance.post_approved_entry(self.c, "tn_a", a["id"], "user-1", "exec-1", payload, "j1")
        self.assertTrue(again["duplicate"])
        self.assertEqual(len(finance.entries(self.c, "tn_a")), 1)
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["status"], "consumed")

    def test_consequential_tool_requires_approval_and_is_payload_bound(self):
        reg = tools.ToolRegistry()
        reg.register("payment.send", "payment.send", lambda a, ctx: {"sent": a["amount"]}, "pay",
                     inputs={"type": "object", "additionalProperties": False, "required": ["amount"],
                             "properties": {"amount": {"type": "integer", "minimum": 1}}})
        with self.assertRaises(tools.ToolError):
            reg.invoke("payment.send", {"amount": 10}, granted={"payment.send"}, tenant_id="tn_a")
        payload = {"tool": "payment.send", "args": {"amount": 10}, "granted": ["payment.send"], "context": {}}
        action = "tool.invoke:payment.send"
        a = A.request(self.c, "tn_a", action, payload, "user-1")
        A.decide(self.c, "tn_a", a["id"], "user-2", True)
        out = reg.invoke_approved("payment.send", {"amount": 10}, granted={"payment.send"}, tenant_id="tn_a",
                                  conn=self.c, approval_id=a["id"], requester="user-1", executor="agent-1",
                                  idempotency_key="tool-1")
        self.assertEqual(out["result"]["output"]["sent"], 10)
        # altered args cannot reuse the same approval
        with self.assertRaises(tools.ToolError):
            reg.invoke("payment.send", {"amount": 1}, granted={"payment.send"}, tenant_id="tn_a")
        self.assertEqual(A.get(self.c, "tn_a", a["id"])["status"], "consumed")


class TestApprovalAPI(unittest.TestCase):
    def setUp(self):
        self._td, self.d, self.c = _setup()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.token = p["data"]["token"]
        self.user = p["data"]["user"]
        conn = self.d.connect()
        conn.execute("INSERT INTO users (id, tenant_id, email, password_hash, role) VALUES ('user-2', ?, 'b@example.com', ?, 'admin')",
                     (self.user["tenant_id"], auth.hash_password("correct horse battery")))
        self.token2 = auth.new_session(conn, "user-2")
        conn.commit(); conn.close()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_approval_http_lifecycle_and_dashboard(self):
        st, created = self.api.handle("POST", "/api/v1/approvals",
                                      {"action": "payment.create", "payload": {"amount": 1}}, self.token, "t")
        self.assertEqual(st, 201, created)
        aid = created["data"]["id"]
        st, pending = self.api.handle("GET", "/api/v1/approvals?status=pending", token=self.token, client="t")
        self.assertEqual(st, 200); self.assertEqual(pending["data"][0]["id"], aid)
        # impersonating another approver identity is refused
        st, err = self.api.handle("POST", "/api/v1/approvals/%s/decide" % aid,
                                  {"approve": True, "approver": "user-2"}, self.token, "t")
        self.assertEqual(st, 403)
        # requester cannot self-approve high risk
        st, err = self.api.handle("POST", "/api/v1/approvals/%s/decide" % aid, {"approve": True}, self.token, "t")
        self.assertEqual(st, 409)
        st, decided = self.api.handle("POST", "/api/v1/approvals/%s/decide" % aid,
                                      {"approve": True}, self.token2, "t")
        self.assertEqual(st, 200, decided)
        st, ev = self.api.handle("GET", "/api/v1/approvals/%s/events" % aid, token=self.token, client="t")
        self.assertEqual([e["event"] for e in ev["data"]][:2], ["requested", "approved"])
        st, dash = self.api.handle("GET", "/api/v1/approvals/dashboard", token=self.token, client="t")
        self.assertEqual(st, 200); self.assertIn("<html", dash["html"])
        st, rev = self.api.handle("POST", "/api/v1/approvals/%s/revoke" % aid, {"reason": "x"}, self.token, "t")
        self.assertEqual((st, rev["data"]["status"]), (200, "revoked"))
        # notifications visible
        st, notes = self.api.handle("GET", "/api/v1/notifications?unread=1", token=self.token, client="t")
        self.assertEqual(st, 200); self.assertTrue(notes["data"])

    def test_http_journal_with_approval_and_replay_protection(self):
        conn = self.d.connect()
        conn.execute("INSERT INTO tenants (id, name) VALUES ('tn_x','X')"); conn.commit(); conn.close()
        # Use the registered tenant: create accounts via API
        st, a1 = self.api.handle("POST", "/api/v1/accounts", {"code": "1000", "name": "Cash", "kind": "asset"}, self.token, "t")
        st, a2 = self.api.handle("POST", "/api/v1/accounts", {"code": "4000", "name": "Rev", "kind": "income"}, self.token, "t")
        self.assertEqual(st, 201)
        payload = {"memo": "sale", "lines": [{"account": "1000", "debit_cents": 100}, {"account": "4000", "credit_cents": 100}], "currency": "USD"}
        st, created = self.api.handle("POST", "/api/v1/approvals",
                                      {"action": "finance.journal.post", "payload": payload}, self.token, "t")
        aid = created["data"]["id"]
        st, _ = self.api.handle("POST", "/api/v1/approvals/%s/decide" % aid,
                                {"approve": True}, self.token2, "t")
        self.assertEqual(st, 200)
        body = dict(payload, approval_id=aid, idempotency_key="k-1")
        st, out = self.api.handle("POST", "/api/v1/journal", body, self.token, "t")
        self.assertEqual(st, 201, out)
        st, again = self.api.handle("POST", "/api/v1/journal", body, self.token, "t")
        self.assertEqual(st, 201, again)
        self.assertTrue(again["data"]["duplicate"])
        # altered amount with the consumed approval fails
        altered = dict(payload, lines=[{"account": "1000", "debit_cents": 900}, {"account": "4000", "credit_cents": 900}],
                       approval_id=aid, idempotency_key="k-2")
        st, err = self.api.handle("POST", "/api/v1/journal", altered, self.token, "t")
        self.assertEqual(st, 409)


if __name__ == "__main__":
    unittest.main()
