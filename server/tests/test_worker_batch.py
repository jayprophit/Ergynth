"""Standalone controlled four-worker qualification; no live AI or external services."""
import json
import os
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock

from server import agents, api, db, planner, providers, tools, worker


CAP = "report.render"


class TestWorkerBatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.database = db.Database(os.path.join(self.tmp.name, "batch.db"))
        self.database.migrate()
        self.conn = self.database.connect()
        self.conn.execute("INSERT INTO tenants (id,name) VALUES ('tn_batch','Batch')")
        self.conn.commit()

    def tearDown(self):
        self.conn.close()
        self.database.close()
        self.tmp.cleanup()

    def create_plan(self, n):
        p = {
            "schema": planner.PLAN_SCHEMA,
            "objective": "Render controlled local reports",
            "steps": [
                {"key": f"step_{i}", "title": f"Report {i}", "capability": CAP,
                 "depends_on": [], "acceptance_criteria": ["report returned"]}
                for i in range(n)
            ],
        }
        return planner.save_plan(self.conn, "tn_batch", p["objective"], p, {CAP})["plan_id"]

    def test_unassigned_step_cannot_grant_itself_capability(self):
        pid = self.create_plan(1)
        jid = planner.decompose(self.conn, "tn_batch", pid)["enqueued"][0]["job_id"]
        w = worker.Worker(self.database, provider=providers.MockProvider())
        try:
            with mock.patch("server.tools.default_registry") as factory:
                result = w.run_once()
                factory.assert_not_called()
            self.assertIn(result["status"], ("retrying", "dead"))
            row = self.conn.execute("SELECT status,result FROM jobs WHERE id=?", (jid,)).fetchone()
            self.assertNotEqual(row["status"], "done")
            self.assertFalse(row["result"])
        finally:
            w.close()

    def test_four_distinct_leases_and_overlapping_deterministic_tools(self):
        pid = self.create_plan(4)
        for i in range(4):
            agents.register_agent(self.conn, "tn_batch", f"agent-{i}", "reporter", [CAP])
        assigned = agents.coordinator_assign(self.conn, "tn_batch", pid)
        self.assertEqual(len(assigned["assigned"]), 4)
        job_ids = {x["job_id"] for x in planner.decompose(self.conn, "tn_batch", pid)["enqueued"]}
        self.assertEqual(len(job_ids), 4)

        # Deliberate controlled tool fixture: all four must enter independently
        # before any can finish. This qualifies concurrency, not live AI.
        barrier = threading.Barrier(4, timeout=8)
        lock = threading.Lock()
        active = 0
        peak = 0

        def render(args, ctx):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                barrier.wait()
                return {"report": "Controlled concurrency fixture", "lines": ["verified overlap"]}
            finally:
                with lock:
                    active -= 1

        registry = tools.ToolRegistry()
        registry.register("report.render", CAP, render)
        workers = [worker.Worker(self.database, worker_id=f"batch-{i}",
                                 provider=providers.MockProvider(), tenant_quota=4)
                   for i in range(4)]
        try:
            with mock.patch("server.tools.default_registry", return_value=registry):
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(lambda w: w.run_once(), workers))
            self.assertEqual(peak, 4)
            self.assertEqual({x["id"] for x in results}, job_ids)
            self.assertEqual({x["status"] for x in results}, {"done"})
            rows = self.conn.execute("SELECT id,worker_id,result FROM jobs WHERE tenant_id=?", ("tn_batch",)).fetchall()
            self.assertEqual(len({r["worker_id"] for r in rows}), 4)
            self.assertEqual(len({json.loads(r["result"])["agent_id"] for r in rows}), 4)
            for r in rows:
                result = json.loads(r["result"])
                self.assertTrue(tools.verify_receipt(result, tenant_id="tn_batch",
                                                    capability=CAP,
                                                    context={k: result[k] for k in
                                                             ("plan_id", "revision", "step_key", "job_id", "agent_id")}))
            recovered = planner.reconcile(self.conn, "tn_batch", pid)
            self.assertEqual(planner.get_plan(self.conn, "tn_batch", pid)["status"], "completed", recovered)
            self.assertEqual({a["status"] for a in agents.history(self.conn, "tn_batch", pid)}, {"completed"})
        finally:
            for w in workers:
                w.close()

    def test_worker_refuses_tampered_leased_payload_and_event_cancels(self):
        from server import jobs
        pid = self.create_plan(1)
        agents.register_agent(self.conn, "tn_batch", "fixture-agent", "reporter", [CAP])
        agents.coordinator_assign(self.conn, "tn_batch", pid)
        planner.decompose(self.conn, "tn_batch", pid)
        w = worker.Worker(self.database, provider=providers.MockProvider())
        try:
            job = jobs.lease(self.conn, w.worker_id, kinds=["plan.step"])
            changed = {**job, "payload": {**job["payload"], "args": {"title": "unapproved"}}}
            with mock.patch("server.tools.default_registry") as factory:
                with self.assertRaisesRegex(RuntimeError, "payload"):
                    w.handle(self.conn, changed)
                factory.assert_not_called()
            event = threading.Event()
            event.set()
            with self.assertRaises(tools.ToolError):
                w.handle(self.conn, job, signal=event)
            event.clear()
            self.assertTrue(tools.verify_receipt(w.handle(self.conn, job, signal=event),
                                                 tenant_id="tn_batch", capability=CAP))
        finally:
            w.close()

    def test_public_jobs_api_refuses_reserved_plan_steps(self):
        app = api.Api(self.database, auth_limit=1000)
        status, payload = app.handle("POST", "/api/v1/auth/register",
                                     {"email": "batch@example.invalid", "password": "correct horse battery",
                                      "tenant_name": "API batch"}, None, "local-test")
        self.assertEqual(status, 201, payload)
        token = payload["data"]["token"]
        status, payload = app.handle("POST", "/api/v1/jobs",
                                     {"kind": "plan.step", "payload": {"capability": CAP}}, token, "local-test")
        self.assertEqual(status, 403, payload)


if __name__ == "__main__":
    unittest.main()
