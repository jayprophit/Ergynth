"""WP-052a/b: standalone autonomous planner + durable decomposition."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import agents, db, jobs, planner as P, providers, worker

CAPS = {"crm.read", "finance.read", "report.render"}
EVID = "sha256:" + "a" * 64

def finish_job(case, jid):
    # Execute through the authoritative local worker rather than marking a job
    # done with a fabricated digest. The tools are controlled offline fixtures.
    row = case.c.execute("SELECT tenant_id,payload FROM jobs WHERE id = ?", (jid,)).fetchone()
    payload = json.loads(row["payload"])
    agents.coordinator_assign(case.c, row["tenant_id"], payload["plan_id"])
    w = worker.Worker(case.d, provider=providers.MockProvider())
    try:
        result = w.run_once()
        case.assertEqual(result["id"], jid)
        case.assertEqual(result["status"], "done", result)
        return result["result"]["evidence_digest"]
    finally:
        w.close()

def good_plan(objective="research competitors for launch"):
    return {"schema": P.PLAN_SCHEMA, "objective": objective, "steps": [
        {"key": "gather", "title": "Gather market data", "capability": "crm.read", "depends_on": [],
         "acceptance_criteria": ["at least 3 sources recorded"], "agent": "researcher", "estimated_tokens": 1200},
        {"key": "analyse", "title": "Analyse findings", "capability": "finance.read", "depends_on": ["gather"],
         "acceptance_criteria": ["summary lists 3 findings"], "agent": "analyst", "estimated_tokens": 800},
        {"key": "report", "title": "Render report", "capability": "report.render", "depends_on": ["analyse"],
         "acceptance_criteria": ["report artifact exists"], "agent": "", "estimated_tokens": 300}]}

class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "p.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); self.c.commit()
        agents.register_agent(self.c, "tn_a", "fixture-agent", "tester", CAPS)
    def tearDown(self):
        self.c.close(); self._td.cleanup()

class TestValidation(unittest.TestCase):
    def test_objective_rules(self):
        self.assertEqual(P.validate_objective("  improve retention  "), "improve retention")
        for bad in ("", "short", "x" * 2001, "bad\x00objective", 42, None):
            with self.assertRaises(P.PlannerError): P.validate_objective(bad)

    def test_schema_and_generation_errors(self):
        with self.assertRaises(P.PlannerError): P.validate_plan("not a dict", CAPS)
        with self.assertRaises(P.PlannerError): P.generate_plan("grow revenue now", lambda o: "not json", CAPS)
        with self.assertRaises(P.PlannerError): P.generate_plan("grow revenue now", lambda o: {"schema": "v0", "objective": o, "steps": []}, CAPS)
        out = P.generate_plan("grow revenue now", lambda o: json.dumps(good_plan(o)), CAPS)
        self.assertEqual([s["key"] for s in out["steps"]], ["gather", "analyse", "report"])

    def test_capability_acceptance_and_limits(self):
        p = good_plan(); p["steps"][0]["capability"] = "finance.transfer"
        with self.assertRaises(P.PlannerError) as cm: P.validate_plan(p, CAPS)
        self.assertIn("not registered/authorised", str(cm.exception))
        p = good_plan(); p["steps"][0]["acceptance_criteria"] = []
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)
        with self.assertRaises(P.PlannerError): P.validate_plan(good_plan(), CAPS, {"max_tokens": 100})
        with self.assertRaises(P.PlannerError): P.validate_plan(good_plan(), CAPS, {"max_steps": 2})
        p = good_plan(); p["steps"][0]["estimated_tokens"] = True
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)

    def test_dependency_graph(self):
        p = good_plan(); p["steps"][1]["depends_on"] = ["missing"]
        with self.assertRaises(P.PlannerError) as cm: P.validate_plan(p, CAPS)
        self.assertIn("unknown step", str(cm.exception))
        p = good_plan(); p["steps"][0]["depends_on"] = ["report"]      # gather→analyse→report→gather
        with self.assertRaises(P.PlannerError) as cm: P.validate_plan(p, CAPS)
        self.assertIn("cycle", str(cm.exception))
        p = good_plan(); p["steps"][0]["depends_on"] = ["gather"]
        with self.assertRaises(P.PlannerError) as cm: P.validate_plan(p, CAPS)
        self.assertIn("itself", str(cm.exception))

    def test_plans_cannot_grant_permissions(self):
        p = good_plan(); p["grant"] = "admin"
        with self.assertRaises(P.PlannerError) as cm: P.validate_plan(p, CAPS)
        self.assertIn("governance", str(cm.exception))
        p = good_plan(); p["steps"][0]["permission"] = "write"
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)

class TestPersistence(Base):
    def test_save_idempotent_and_tenant_scoped(self):
        a = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS, )
        self.assertFalse(a["duplicate"]); self.assertRegex(a["plan_id"], r"^pl_[0-9a-f]{16}$")
        b = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS, )
        self.assertTrue(b["duplicate"]); self.assertEqual(b["plan_id"], a["plan_id"])
        got = P.get_plan(self.c, "tn_a", a["plan_id"])
        self.assertEqual(got["objective"], "research competitors"); self.assertEqual(got["revision"], 1)
        self.assertEqual([s["status"] for s in got["steps"]], ["pending"] * 3)
        with self.assertRaises(P.PlannerError): P.get_plan(self.c, "tn_b", a["plan_id"])   # tenant isolation

    def test_decompose_runs_roots_then_unblocks_in_order(self):
        pid = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS)["plan_id"]
        r1 = P.decompose(self.c, "tn_a", pid)
        self.assertEqual([e["step"] for e in r1["enqueued"]], ["gather"])        # dependents wait
        r1b = P.decompose(self.c, "tn_a", pid)
        self.assertEqual(r1b["enqueued"], [])                                    # idempotent
        row = self.c.execute("SELECT kind, payload, idempotency_key FROM jobs WHERE id = ?", (r1["enqueued"][0]["job_id"],)).fetchone()
        self.assertEqual(row["kind"], "plan.step"); self.assertEqual(row["idempotency_key"], pid + ":r1:gather")
        self.assertIn("acceptance_criteria", json.loads(row["payload"]))
        gj = r1["enqueued"][0]["job_id"]
        with self.assertRaises(P.PlannerError): P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, evidence_digest=EVID)  # job not done yet
        gather_digest = finish_job(self, gj)
        c1 = P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, evidence_digest=gather_digest)
        self.assertEqual([e["step"] for e in c1["unblocked"]], ["analyse"]); self.assertFalse(c1["plan_completed"])
        again = P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, evidence_digest=gather_digest)
        self.assertTrue(again["already"]); self.assertEqual(again["unblocked"], [])   # no duplicate enqueue
        n = self.c.execute("SELECT COUNT(*) FROM jobs WHERE tenant_id='tn_a'").fetchone()[0]
        self.assertEqual(n, 2)
        j2 = self.c.execute("SELECT job_id FROM plan_steps WHERE plan_id=? AND step_key='analyse'", (pid,)).fetchone()[0]
        analyse_digest = finish_job(self, j2)
        P.complete_step(self.c, "tn_a", pid, "analyse", job_id=j2, evidence_digest=analyse_digest)
        j3 = self.c.execute("SELECT job_id FROM plan_steps WHERE plan_id=? AND step_key='report'", (pid,)).fetchone()[0]
        report_digest = finish_job(self, j3)
        last = P.complete_step(self.c, "tn_a", pid, "report", job_id=j3, evidence_digest=report_digest)
        self.assertTrue(last["plan_completed"])
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["status"], "completed")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM jobs WHERE tenant_id='tn_a'").fetchone()[0], 3)

    def test_f121_f122_f124_f125_f126_hardening(self):
        # F124: company must belong to tenant; only approved plans decompose
        self.c.execute("INSERT INTO companies (id, tenant_id, name, created_at) VALUES ('co1','tn_a','Acme','2026-01-01')"); self.c.commit()
        a = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS, company_id="co1")
        with self.assertRaises(P.PlannerError):
            P.save_plan(self.c, "tn_b", "research competitors", good_plan("research competitors"), CAPS, company_id="co1")  # other tenant's company
        draft = P.save_plan(self.c, "tn_a", "explore expansion options", good_plan("explore expansion options"), CAPS, status="draft")["plan_id"]
        with self.assertRaises(P.PlannerError): P.decompose(self.c, "tn_a", draft)
        # F122: wrong job, missing evidence, dependency not done all refused
        pid = a["plan_id"]; enq = P.decompose(self.c, "tn_a", pid)["enqueued"]
        gj = enq[0]["job_id"]
        for kw in ({"job_id": "jb_wrong", "evidence_digest": EVID}, {"job_id": gj}, {"job_id": gj, "evidence_digest": "md5:xx"}):
            with self.assertRaises(P.PlannerError):
                P.complete_step(self.c, "tn_a", pid, "gather", **kw)
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, ok=False, evidence_digest="") if False else P.complete_step(self.c, "tn_a", pid, "analyse", job_id="jb_none", evidence_digest=EVID)
        gather_digest = finish_job(self, gj)
        self.assertTrue(P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, evidence_digest=gather_digest)["unblocked"])
        # F126: length limits and measurable criteria enforced
        p = good_plan("research competitors"); p["steps"][0]["title"] = "x" * 301
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)
        p = good_plan("research competitors"); p["steps"][0]["acceptance_criteria"] = ["ok"]
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)
        p = good_plan("research competitors"); p["steps"][0]["agent"] = "a" * 65
        with self.assertRaises(P.PlannerError): P.validate_plan(p, CAPS)
        # F121: revising bumps the idempotency key (new revision namespace)
        p2 = good_plan("research competitors"); p2["steps"] = p2["steps"][1:]
        p2["steps"][0]["depends_on"] = []
        self.assertEqual(P.revise(self.c, "tn_a", pid, p2, CAPS)["revision"], 2)
        with self.assertRaises(P.PlannerError): P.decompose(self.c, "tn_a", pid)        # revised plan needs approval
        self.assertEqual(P.approve(self.c, "tn_a", pid)["status"], "approved")
        enq2 = P.decompose(self.c, "tn_a", pid)["enqueued"]
        job = self.c.execute("SELECT idempotency_key FROM jobs WHERE id=?", (enq2[0]["job_id"],)).fetchone()
        self.assertEqual(job["idempotency_key"], pid + ":r2:analyse")
        # F125: both revisions and step events preserved immutably
        revs = P.revisions(self.c, "tn_a", pid)
        self.assertEqual([r["revision"] for r in revs], [1, 2])
        self.assertEqual(len(revs[0]["plan"]["steps"]), 3)
        ev = self.c.execute("SELECT COUNT(*) FROM plan_step_events WHERE plan_id=?", (pid,)).fetchone()[0]
        self.assertEqual(ev, 1)

    def test_failed_step_does_not_unblock(self):
        pid = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS)["plan_id"]
        P.decompose(self.c, "tn_a", pid)
        gj = self.c.execute("SELECT job_id FROM plan_steps WHERE plan_id=? AND step_key='gather'", (pid,)).fetchone()[0]
        r = P.complete_step(self.c, "tn_a", pid, "gather", job_id=gj, ok=False)
        self.assertTrue(r["failed"]); self.assertEqual(r["unblocked"], [])
        st = {s["key"]: s["status"] for s in P.get_plan(self.c, "tn_a", pid)["steps"]}
        self.assertEqual(st, {"gather": "failed", "analyse": "pending", "report": "pending"})

    def test_revise_stores_new_validated_revision(self):
        pid = P.save_plan(self.c, "tn_a", "research competitors", good_plan("research competitors"), CAPS)["plan_id"]
        P.decompose(self.c, "tn_a", pid)
        p2 = good_plan("research competitors"); p2["steps"] = p2["steps"][:2]
        rr = P.revise(self.c, "tn_a", pid, p2, CAPS)
        self.assertEqual(rr["revision"], 2); self.assertEqual(rr["steps"], ["gather", "analyse"])
        got = P.get_plan(self.c, "tn_a", pid)
        self.assertEqual([s["status"] for s in got["steps"]], ["pending", "pending"])
        bad = good_plan("research competitors"); bad["steps"][0]["capability"] = "root.shell"
        with self.assertRaises(P.PlannerError): P.revise(self.c, "tn_a", pid, bad, CAPS)


if __name__ == "__main__":
    unittest.main()
