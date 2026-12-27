"""Focused deterministic regression tests for the scoped agent authority batch."""
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
import threading
import unittest
from pathlib import Path

from server import agents, db, jobs, planner


class AgentAuthorityBatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = db.Database(str(Path(self.tmp.name) / "authority.db"))
        self.db.migrate()
        self.c = self.db.connect()
        self.addCleanup(self.c.close)
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('a','Tenant A'),('b','Tenant B')")
        self.c.commit()
        self.a1 = agents.register_agent(self.c, "a", "worker-one", "researcher", ["crm.read", "report.render"])["agent_id"]
        self.a2 = agents.register_agent(self.c, "a", "worker-two", "researcher", ["crm.read", "report.render"])["agent_id"]
        self.b1 = agents.register_agent(self.c, "b", "worker-one", "researcher", ["crm.read"])["agent_id"]

    @staticmethod
    def plan(dependency=False):
        return {"schema": planner.PLAN_SCHEMA, "objective": "Gather account evidence", "steps": [
            {"key": "gather", "title": "Gather accounts", "capability": "crm.read", "depends_on": [], "acceptance_criteria": ["Account list present"]},
            {"key": "second", "title": "Render report", "capability": "report.render", "depends_on": ["gather"] if dependency else [], "acceptance_criteria": ["Report present"]},
        ]}

    def save(self, status="approved", dependency=False):
        return planner.save_plan(self.c, "a", "Gather account evidence", self.plan(dependency), ["crm.read", "report.render"], status=status)["plan_id"]

    def grant(self, pid, job, *, revision=1, step="gather", capability="crm.read", tenant="a", worker_id=None, fence=None):
        return agents.authorize_step(self.c, tenant, pid, revision, step, capability, job["id"],
                                     worker_id=job["worker_id"] if worker_id is None else worker_id,
                                     fence=job["fence"] if fence is None else fence)

    def lease(self, pid):
        planner.decompose(self.c, "a", pid)
        job = jobs.lease(self.c, "actual-worker", lease_seconds=60, kinds=["plan.step"])
        self.assertEqual(job["payload"]["step_key"], "gather")
        return job

    def test_assignment_must_match_real_approved_tenant_revision_and_capability(self):
        draft = self.save("draft")
        with self.assertRaises(agents.AgentError):
            agents.assign(self.c, "a", draft, 1, self.a1, "gather", "crm.read")
        with self.assertRaises(agents.AgentError):
            agents.coordinator_assign(self.c, "a", draft)
        planner.approve(self.c, "a", draft)
        for tenant, revision, aid, step, cap in [
            ("b", 1, self.b1, "gather", "crm.read"),
            ("a", 2, self.a1, "gather", "crm.read"),
            ("a", None, self.a1, "gather", "crm.read"),
            ("a", 1, self.b1, "gather", "crm.read"),
            ("a", 1, self.a1, "absent", "crm.read"),
            ("a", 1, self.a1, "gather", "report.render"),
        ]:
            with self.subTest(tenant=tenant, revision=revision, aid=aid, step=step, cap=cap):
                with self.assertRaises(agents.AgentError):
                    agents.assign(self.c, tenant, draft, revision, aid, step, cap)
                self.assertFalse(self.c.in_transaction)
        self.assertEqual(agents.history(self.c, "a", draft), [])
        first = agents.assign(self.c, "a", draft, 1, self.a1, "gather", "crm.read")
        second = agents.assign(self.c, "a", draft, 1, self.a1, "gather", "crm.read")
        self.assertEqual(first, second)
        with self.assertRaises(agents.AgentError):
            agents.assign(self.c, "a", draft, 1, self.a2, "gather", "crm.read")
        self.assertEqual(len(agents.history(self.c, "a", draft)), 1)

    def test_parallel_coordinator_serialises_duplicate_check_and_insert(self):
        pid = self.save(dependency=True)
        start = threading.Barrier(4)

        def run():
            conn = self.db.connect()
            try:
                start.wait(timeout=5)
                return agents.coordinator_assign(conn, "a", pid)
            finally:
                conn.close()

        with ThreadPoolExecutor(max_workers=4) as executor:
            futures = [executor.submit(run) for _ in range(4)]
            results = [f.result(timeout=15) for f in futures]
        self.assertEqual(sum(len(x["assigned"]) for x in results), 2)
        history = agents.history(self.c, "a", pid)
        self.assertEqual(len(history), 2)
        # The dependent step may be preassigned, although only its predecessor
        # is ready for a job. The load calculation distributes both assignments.
        self.assertEqual({a["step_key"] for a in history}, {"gather", "second"})
        self.assertEqual({a["agent_id"] for a in history}, {self.a1, self.a2})

    def test_authority_rejects_unassigned_stale_lease_or_revoked_agent(self):
        pid = self.save(dependency=True)
        agent = agents.assign(self.c, "a", pid, 1, self.a1, "gather", "crm.read")
        job = self.lease(pid)
        self.assertEqual(self.grant(pid, job), {"agent_id": self.a1, "granted": {"crm.read"}, "assignment_id": agent["assignment_id"]})
        self.assertEqual(agents.history(self.c, "a", pid)[0]["job_id"], job["id"])
        for kwargs in [{"worker_id": "impostor"}, {"fence": job["fence"] + 1}, {"tenant": "b"}, {"revision": 2}, {"step": "second"}, {"capability": "report.render"}]:
            with self.subTest(kwargs=kwargs), self.assertRaises(agents.AgentError):
                self.grant(pid, job, **kwargs)
        self.c.execute("UPDATE agents SET status='disabled' WHERE id=?", (self.a1,)); self.c.commit()
        with self.assertRaises(agents.AgentError):
            self.grant(pid, job)
        report = agents.coordinator_assign(self.c, "a", pid)
        self.assertIn({"step": "gather", "capability": "crm.read", "reason": "active job lease"}, report["unassigned"])
        with self.assertRaises(agents.AgentError):
            agents.assign(self.c, "a", pid, 1, self.a2, "gather", "crm.read")
        self.assertTrue(jobs.cancel(self.c, "a", job["id"]))
        with self.assertRaises(agents.AgentError):
            self.grant(pid, job)

    def test_unassigned_or_legacy_ambiguous_assignment_does_not_grant(self):
        pid = self.save(dependency=True)
        # Simulate legacy corruption independently of the new serialised API.
        self.c.execute("INSERT INTO agent_assignments (tenant_id,plan_id,revision,step_key,capability,agent_id,status,created_at,updated_at) VALUES ('a',?,1,'gather','crm.read',?,'assigned','now','now'),('a',?,1,'gather','crm.read',?,'assigned','now','now')", (pid, self.a1, pid, self.a2))
        self.c.commit()
        with self.assertRaises(agents.AgentError):
            agents.coordinator_assign(self.c, "a", pid)
        job = self.lease(pid)
        with self.assertRaises(agents.AgentError):
            self.grant(pid, job)
        self.assertIsNone(agents.agent_for_step(self.c, "a", pid, 1, "gather"))
        self.c.execute("UPDATE agent_assignments SET status='cancelled' WHERE tenant_id='a' AND plan_id=?", (pid,)); self.c.commit()
        with self.assertRaises(agents.AgentError):
            self.grant(pid, job)

    def test_complete_job_payload_and_dependency_binding_before_tool(self):
        pid = self.save(dependency=True)
        agents.coordinator_assign(self.c, "a", pid)
        job = self.lease(pid)
        grant = agents.authorize_step(self.c, "a", pid, 1, "gather", "crm.read", job["id"],
                                      worker_id=job["worker_id"], fence=job["fence"], expected_payload=job["payload"])
        self.assertEqual(grant["granted"], {"crm.read"})
        for mod in ({"args": {"unexpected": "value"}}, {"revision": True}, {"acceptance_criteria": ["changed"]}):
            tampered = {**job["payload"], **mod}
            self.c.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(tampered), job["id"])); self.c.commit()
            with self.subTest(mod=mod), self.assertRaises(agents.AgentError):
                self.grant(pid, job)
        self.c.execute("UPDATE jobs SET payload=? WHERE id=?", (json.dumps(job["payload"]), job["id"])); self.c.commit()
        with self.assertRaises(agents.AgentError):
            agents.authorize_step(self.c, "a", pid, 1, "gather", "crm.read", job["id"],
                                  worker_id=job["worker_id"], fence=job["fence"], expected_payload={**job["payload"], "args": {"altered": 1}})

        # A manually corrupted DB can simulate a dependent job being linked
        # too early. Even that exact leased job must not acquire authority.
        plan = planner.get_plan(self.c, "a", pid)
        second = next(s for s in plan["steps"] if s["key"] == "second")
        premature = jobs.enqueue(self.c, "a", "plan.step", planner._step_job_payload(plan, second))
        self.c.execute("UPDATE plan_steps SET status='queued',job_id=? WHERE plan_id=? AND step_key='second'", (premature, pid)); self.c.commit()
        leased = jobs.lease(self.c, "second-worker", lease_seconds=60, kinds=["plan.step"])
        self.assertEqual(leased["id"], premature)
        with self.assertRaises(agents.AgentError):
            self.grant(pid, leased, step="second", capability="report.render")

    def test_stale_revision_history_retained_and_agent_capability_rechecked(self):
        pid = self.save(dependency=True)
        agents.assign(self.c, "a", pid, 1, self.a1, "gather", "crm.read")
        new = self.plan(dependency=True)
        new["steps"][0]["title"] = "Gather new evidence"
        revised = planner.revise(self.c, "a", pid, new, ["crm.read", "report.render"])
        self.assertEqual(revised["revision"], 2)
        with self.assertRaises(agents.AgentError):
            agents.coordinator_assign(self.c, "a", pid)
        self.assertIsNone(agents.agent_for_step(self.c, "a", pid, 1, "gather"))
        planner.approve(self.c, "a", pid)
        self.c.execute("UPDATE agents SET capabilities=? WHERE id=?", (json.dumps([]), self.a1)); self.c.commit()
        result = agents.coordinator_assign(self.c, "a", pid)
        self.assertEqual({a["agent_id"] for a in result["assigned"]}, {self.a2})
        history = agents.history(self.c, "a", pid)
        self.assertEqual(len(history), 3)
        self.assertEqual((history[0]["revision"], history[0]["status"]), (1, "cancelled"))
        self.assertEqual(agents.history(self.c, "b", pid), [])

    def test_registration_and_failed_assignment_leave_connection_usable(self):
        with self.assertRaises(agents.AgentError):
            agents.register_agent(self.c, "a", "worker-one", "test", ["crm.read"])
        self.assertFalse(self.c.in_transaction)
        with self.assertRaises(agents.AgentError):
            agents.register_agent(self.c, "a", "bad-caps", "test", "crm.read")
        with self.assertRaises(agents.AgentError):
            agents.register_agent(self.c, "missing-tenant", "valid", "test", [])
        self.assertFalse(self.c.in_transaction)
        agent = agents.register_agent(self.c, "a", "another-worker", "test", ["crm.read"])
        self.assertTrue(agent["agent_id"])


if __name__ == "__main__":
    unittest.main()
