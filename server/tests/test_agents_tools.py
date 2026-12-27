"""WP-052c/d (agents, coordinator, worker plan.step), WP-067 tools boundary, revision recovery."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import agents, db, jobs, planner as P, providers, tools, worker

CAPS = ["crm.read", "report.render"]
def plan(rev_obj="research competitors"):
    return {"schema": P.PLAN_SCHEMA, "objective": rev_obj, "steps": [
        {"key": "gather", "title": "Gather accounts", "capability": "crm.read", "depends_on": [], "acceptance_criteria": ["account list returned"], "agent": "researcher"},
        {"key": "report", "title": "Render report", "capability": "report.render", "depends_on": ["gather"], "acceptance_criteria": ["report artifact exists"], "agent": "writer"}]}


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "a.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); self.c.commit()
    def tearDown(self):
        self.c.close(); self._td.cleanup()


class TestTools(unittest.TestCase):
    def test_registry_permissions_and_receipt(self):
        r = tools.default_registry()
        self.assertIn("report.render", r.names())
        out = r.invoke("report.render", {"title": "Q1", "lines": ["ok"]}, granted={"report.render"}, tenant_id="tn_a")
        self.assertRegex(out["evidence_digest"], r"^sha256:[0-9a-f]{100}$"[:0] or r"^sha256:[0-9a-f]{64}$")
        self.assertEqual(out["receipt"]["tool"], "report.render"); self.assertEqual(out["output"]["report"], "Q1")
        with self.assertRaises(tools.ToolError): r.invoke("report.render", {}, granted={"crm.read"}, tenant_id="tn_a")
        with self.assertRaises(tools.ToolError): r.invoke("no.such", {}, granted={"crm.read"}, tenant_id="tn_a")
        with self.assertRaises(tools.ToolError): r.invoke("report.render", "notdict", granted={"report.render"}, tenant_id="tn_a")
        with self.assertRaises(tools.ToolError): r.register("BAD NAME", "x", lambda a, c: 1)
        other = r.invoke("report.render", {"title": "Q1", "lines": ["ok"]}, granted={"report.render"}, tenant_id="tn_b")
        self.assertNotEqual(other["evidence_digest"], out["evidence_digest"])   # tenant-bound digest
        r2 = tools.ToolRegistry()
        def boom(a, c): raise RuntimeError("secret detail")
        r2.register("x.fail", "cap.x", boom)
        with self.assertRaises(tools.ToolError) as cm: r2.invoke("x.fail", {}, granted={"cap.x"}, tenant_id="t")
        self.assertNotIn("secret detail", str(cm.exception))


class TestAgents(Base):
    def test_register_list_and_tenant_isolation(self):
        a = agents.register_agent(self.c, "tn_a", "alice", "researcher", ["crm.read"], model="local:llama")
        self.assertRegex(a["agent_id"], r"^ag_[0-9a-f]{16}$")
        self.assertEqual([x["name"] for x in agents.list_agents(self.c, "tn_a")], ["alice"])
        self.assertEqual(agents.list_agents(self.c, "tn_b"), [])
        with self.assertRaises(agents.AgentError): agents.register_agent(self.c, "tn_a", "alice", "x", [])
        with self.assertRaises(agents.AgentError):
            agents.assign(self.c, "tn_b", "pl_x", 1, a["agent_id"], "gather", "crm.read")   # cross-tenant agent refused

    def test_coordinator_assigns_least_loaded_capable_agent(self):
        a1 = agents.register_agent(self.c, "tn_a", "a1", "researcher", ["crm.read"])["agent_id"]
        a2 = agents.register_agent(self.c, "tn_a", "a2", "researcher", ["crm.read"])["agent_id"]
        w = agents.register_agent(self.c, "tn_a", "w1", "writer", ["report.render"])["agent_id"]
        pid = P.save_plan(self.c, "tn_a", "research competitors", plan(), CAPS)["plan_id"]
        res = agents.coordinator_assign(self.c, "tn_a", pid)
        self.assertEqual(len(res["assigned"]), 2); self.assertEqual(res["unassigned"], [])
        self.assertEqual({x["agent_id"] for x in res["assigned"]}, {a1, a2, w} - {a1 if res["assigned"][0]["agent_id"] == a2 else a2})
        self.assertEqual(agents.coordinator_assign(self.c, "tn_a", pid)["assigned"], [])   # idempotent
        # another tenant cannot see assignments
        self.assertEqual(agents.history(self.c, "tn_b", pid), [])
        # capability missing on agent → refused
        with self.assertRaises(agents.AgentError):
            agents.assign(self.c, "tn_a", pid, 1, w, "gather", "crm.read")

    def test_worker_executes_plan_step_end_to_end(self):
        agents.register_agent(self.c, "tn_a", "researcher", "researcher", ["crm.read"])
        agents.register_agent(self.c, "tn_a", "writer", "writer", ["report.render"])
        saved = P.save_plan(self.c, "tn_a", "research competitors", plan(), CAPS)
        pid = saved["plan_id"]
        agents.coordinator_assign(self.c, "tn_a", pid)
        enq = P.decompose(self.c, "tn_a", pid)["enqueued"]
        self.assertEqual([e["step"] for e in enq], ["gather"])
        w = worker.Worker(self.d, provider=providers.MockProvider())
        out = w.run_once()
        self.assertIsNotNone(out)
        j1 = self.c.execute("SELECT status, result FROM jobs WHERE id = ?", (enq[0]["job_id"],)).fetchone()
        self.assertEqual(j1["status"], "done")
        digest = json.loads(j1["result"])["evidence_digest"]
        # step completion accepts the job's own evidence...
        r1 = P.complete_step(self.c, "tn_a", pid, "gather", job_id=enq[0]["job_id"], evidence_digest=digest)
        self.assertEqual([e["step"] for e in r1["unblocked"]], ["report"])
        # ...and refuses any other digest (independent evidence verification)
        enq2 = r1["unblocked"]
        w.run_once()
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "report", job_id=enq2[0]["job_id"], evidence_digest="sha256:" + "0" * 64)
        j2 = self.c.execute("SELECT result FROM jobs WHERE id = ?", (enq2[0]["job_id"],)).fetchone()
        r2 = P.complete_step(self.c, "tn_a", pid, "report", job_id=enq2[0]["job_id"], evidence_digest=json.loads(j2["result"])["evidence_digest"])
        self.assertTrue(r2["plan_completed"])
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["status"], "completed")

    def test_revision_cancels_obsolete_jobs_and_needs_approval(self):
        sel = agents.register_agent(self.c, "tn_a", "r", "researcher", ["crm.read"])["agent_id"]
        pid = P.save_plan(self.c, "tn_a", "research competitors", plan(), CAPS)["plan_id"]
        enq = P.decompose(self.c, "tn_a", pid)["enqueued"]
        p2 = plan(); p2["steps"][0]["title"] = "Gather accounts (revised)"
        rr = P.revise(self.c, "tn_a", pid, p2, CAPS)
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["status"], "draft")
        self.assertEqual(self.c.execute("SELECT status FROM jobs WHERE id = ?", (enq[0]["job_id"],)).fetchone()["status"], "cancelled")
        # stale job can no longer be completed against the revised plan
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "gather", job_id=enq[0]["job_id"], evidence_digest="sha256:" + "a" * 64)
        P.approve(self.c, "tn_a", pid)
        self.assertEqual(P.decompose(self.c, "tn_a", pid)["enqueued"][0]["step"], "gather")
        self.assertEqual(len(agents.history(self.c, "tn_a", pid)), 0)

    def test_reconcile_recovers_queued_step_with_dead_job(self):
        pid = P.save_plan(self.c, "tn_a", "research competitors", plan(), CAPS)["plan_id"]
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        self.c.execute("UPDATE jobs SET status = 'dead' WHERE id = ?", (jid,)); self.c.commit()
        rec = P.reconcile(self.c, "tn_a", pid)
        self.assertIn("gather", rec["reset"])
        self.assertEqual([e["step"] for e in rec["enqueued"]], ["gather"])
        self.assertNotEqual(rec["enqueued"][0]["job_id"], jid)


if __name__ == "__main__":
    unittest.main()
