"""Authenticated remote Hive worker protocol qualification (Workstream B).

Uses two independent worker identities over the transport-free API. This is a
protocol + evidence qualification; genuinely separate-host operation requires a
deployed API endpoint and is not claimed here.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, db, hive, remote_workers, tools


class TestRemoteWorkers(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "rw.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        self.owner_token, self.owner = self._register("owner@example.com", "Acme")
        self.hive = hive.identity(self.c, self.owner["tenant_id"])["hive_id"]

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def _register(self, email, tenant):
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": email, "password": "correct horse battery", "tenant_name": tenant}, None, "t")
        self.assertEqual(st, 201, p)
        return p["data"]["token"], p["data"]["user"]

    def _register_worker(self, name, caps):
        st, p = self.api.handle("POST", "/api/v1/workers/remote",
                                {"name": name, "capabilities": caps}, self.owner_token, "t")
        self.assertEqual(st, 201, p)
        return p["data"]

    def _transport(self):
        return lambda method, path, body, token: self.api.handle(method, path, body, token, "remote")

    def test_registration_stores_only_hash_and_lists_without_secret(self):
        w = self._register_worker("rw-1", ["report.render"])
        self.assertTrue(w["token"].startswith("rwt_"))
        row = self.c.execute("SELECT token_hash FROM remote_workers WHERE worker_id=?", (w["worker_id"],)).fetchone()
        self.assertNotEqual(row["token_hash"], w["token"])
        self.assertEqual(len(row["token_hash"]), 64)
        st, listing = self.api.handle("GET", "/api/v1/workers/remote", token=self.owner_token, client="t")
        self.assertEqual(st, 200)
        text = json.dumps(listing)
        self.assertNotIn(w["token"], text)
        self.assertNotIn(row["token_hash"], text)
        self.assertEqual(listing["data"][0]["worker_id"], w["worker_id"])

    def test_remote_worker_claims_executes_and_server_verifies_receipt(self):
        w = self._register_worker("renderer", ["report.render"])
        task = hive.dispatch_task(self.c, self.hive, "report.render",
                                  {"title": "Weekly", "lines": ["a", "b"]})
        client = remote_workers.RemoteWorker(w["worker_id"], w["token"], w["tenant_id"],
                                             transport=self._transport())
        out = client.run_once(self.hive, lease_seconds=30)
        self.assertEqual(out["status"], "completed")
        t = self.c.execute("SELECT status, evidence_digest, verified_by, worker_id, attempts FROM hive_tasks WHERE id=?",
                           (task["task_id"],)).fetchone()
        self.assertEqual(t["status"], "completed")
        self.assertTrue(t["evidence_digest"].startswith("sha256:"))
        self.assertEqual(t["worker_id"], w["worker_id"])
        self.assertEqual(t["attempts"], 1)
        # a second poll finds no work
        self.assertIsNone(client.run_once(self.hive))

    def test_capability_negotiation_skips_unsupported_tasks(self):
        w = self._register_worker("renderer", ["report.render"])
        hive.dispatch_task(self.c, self.hive, "research", {"q": "x"})
        client = remote_workers.RemoteWorker(w["worker_id"], w["token"], w["tenant_id"],
                                             transport=self._transport())
        self.assertIsNone(client.run_once(self.hive))

    def test_tampered_evidence_rejected_and_lease_can_fail(self):
        w = self._register_worker("renderer", ["report.render"])
        task = hive.dispatch_task(self.c, self.hive, "report.render", {"title": "T", "lines": []})
        client = remote_workers.RemoteWorker(w["worker_id"], w["token"], w["tenant_id"],
                                             transport=self._transport())
        client.heartbeat()
        claimed = client.claim(self.hive, 30)
        reg = tools.default_registry()
        context = {"hive_id": self.hive, "task_id": task["task_id"], "agent_id": ""}
        res = reg.invoke("report.render", {"title": "T", "lines": []}, granted={"report.render"},
                         tenant_id=w["tenant_id"], context=context)
        tampered = {"output": {"report": "tampered"}, "receipt": res["receipt"],
                    "evidence_digest": res["evidence_digest"]}
        with self.assertRaises(remote_workers.RemoteWorkerError) as cm:
            client.complete(self.hive, task["task_id"], claimed["lease_token"], tampered)
        self.assertIn("422", str(cm.exception))
        self.assertEqual(self.c.execute("SELECT status FROM hive_tasks WHERE id=?", (task["task_id"],)).fetchone()[0], "running")
        # wrong context/receipt also rejected
        res2 = reg.invoke("report.render", {"title": "T", "lines": []}, granted={"report.render"},
                          tenant_id=w["tenant_id"], context={"hive_id": self.hive, "task_id": "other", "agent_id": ""})
        badctx = {"output": res2["output"], "receipt": res2["receipt"], "evidence_digest": res2["evidence_digest"]}
        with self.assertRaises(remote_workers.RemoteWorkerError):
            client.complete(self.hive, task["task_id"], claimed["lease_token"], badctx)
        fail = client.fail(self.hive, task["task_id"], claimed["lease_token"], "cannot execute")
        self.assertEqual(fail["status"], "pending")
        # lease token was fenced by fail
        good = {"output": res["output"], "receipt": res["receipt"], "evidence_digest": res["evidence_digest"]}
        with self.assertRaises(remote_workers.RemoteWorkerError):
            client.complete(self.hive, task["task_id"], claimed["lease_token"], good)

    def test_stale_lease_fencing_and_reap(self):
        w = self._register_worker("renderer", ["report.render"])
        task = hive.dispatch_task(self.c, self.hive, "report.render", {"title": "T", "lines": []})
        client = remote_workers.RemoteWorker(w["worker_id"], w["token"], w["tenant_id"],
                                             transport=self._transport())
        claimed = client.claim(self.hive, 1)
        self.c.execute("UPDATE hive_tasks SET lease_expires='2000-01-01T00:00:00.000000Z' WHERE id=?",
                       (task["task_id"],)); self.c.commit()
        reaped = hive.reap_stale(self.c, self.hive)
        self.assertIn(task["task_id"], reaped["requeued"])
        reg = tools.default_registry()
        res = reg.invoke("report.render", {"title": "T", "lines": []}, granted={"report.render"},
                         tenant_id=w["tenant_id"],
                         context={"hive_id": self.hive, "task_id": task["task_id"], "agent_id": ""})
        with self.assertRaises(remote_workers.RemoteWorkerError) as cm:
            client.complete(self.hive, task["task_id"], claimed["lease_token"],
                            {"output": res["output"], "receipt": res["receipt"], "evidence_digest": res["evidence_digest"]})
        self.assertIn("409", str(cm.exception))

    def test_revocation_and_cross_tenant_isolation(self):
        w1 = self._register_worker("renderer-a", ["report.render"])
        t2, u2 = self._register("other@example.com", "Other")
        st, p2 = self.api.handle("POST", "/api/v1/workers/remote",
                                 {"name": "renderer-b", "capabilities": ["report.render"]}, t2, "t")
        w2 = p2["data"]
        hive_b = hive.identity(self.c, u2["tenant_id"])["hive_id"]
        task_b = hive.dispatch_task(self.c, hive_b, "report.render", {"title": "B", "lines": []})
        # worker A cannot claim or touch tenant B's hive/task
        c1 = remote_workers.RemoteWorker(w1["worker_id"], w1["token"], w1["tenant_id"],
                                         transport=self._transport())
        with self.assertRaises(remote_workers.RemoteWorkerError):
            c1.claim(hive_b, 30)
        with self.assertRaises(remote_workers.RemoteWorkerError):
            c1.fail(hive_b, task_b["task_id"], "bogus", "x")
        # worker B executes its own tenant's task
        c2 = remote_workers.RemoteWorker(w2["worker_id"], w2["token"], w2["tenant_id"],
                                         transport=self._transport())
        out = c2.run_once(hive_b)
        self.assertEqual(out["status"], "completed")
        # revocation stops the worker token
        st, rev = self.api.handle("POST", "/api/v1/workers/remote/%s/revoke" % w1["worker_id"], {}, self.owner_token, "t")
        self.assertEqual(st, 200)
        with self.assertRaises(remote_workers.RemoteWorkerError) as cm:
            c1.heartbeat()
        self.assertIn("401", str(cm.exception))
        # worker token cannot use session routes
        st, p = self.api.handle("GET", "/api/v1/approvals", token=w2["token"], client="t")
        self.assertEqual(st, 401)

    def test_empty_registration_and_capability_validation(self):
        st, p = self.api.handle("POST", "/api/v1/workers/remote",
                                {"name": "", "capabilities": ["report.render"]}, self.owner_token, "t")
        self.assertEqual(st, 422)
        st, p = self.api.handle("POST", "/api/v1/workers/remote",
                                {"name": "w", "capabilities": "not-a-list"}, self.owner_token, "t")
        self.assertEqual(st, 422)
        st, p = self.api.handle("POST", "/api/v1/workers/remote",
                                {"name": "w", "capabilities": []}, self.owner_token, "t")
        self.assertEqual(st, 422)


if __name__ == "__main__":
    unittest.main()
