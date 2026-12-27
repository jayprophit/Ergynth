"""Planner transaction, revision fencing and bounded evidence-recovery tests."""
from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import unittest

from server import agents, db, jobs, planner as P, tools


CAPS = ["report.render"]


def plan(second=False):
    steps = [{"key": "one", "title": "Prepare report", "capability": "report.render",
              "acceptance_criteria": ["report returned"], "depends_on": []}]
    if second:
        steps.append({"key": "two", "title": "Prepare dependent report", "capability": "report.render",
                      "acceptance_criteria": ["report returned"], "depends_on": ["one"]})
    return {"schema": P.PLAN_SCHEMA, "objective": "prepare research report", "steps": steps}


class TestPlannerBatchRecovery(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self.tmp.name, "test.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants(id,name) VALUES ('tn_a','A')")
        self.c.commit()

    def tearDown(self):
        self.c.close()
        self.d.close()
        self.tmp.cleanup()

    def make_plan(self, second=False):
        return P.save_plan(self.c, "tn_a", "prepare research report", plan(second),
                           CAPS, status="approved")["plan_id"]

    def jobs_count(self):
        return self.c.execute("SELECT COUNT(*) FROM jobs").fetchone()[0]

    def attach_agent(self, pid):
        aid = agents.register_agent(self.c, "tn_a", "reporter", "researcher", CAPS)["agent_id"]
        agents.coordinator_assign(self.c, "tn_a", pid)
        return aid

    def finish_job(self, pid, jid, aid, key="one", mutate=None):
        """Build a real local receipt and persist the job, simulating a crash before step linking."""
        claim = jobs.lease(self.c, "test-worker")
        self.assertEqual(claim["id"], jid)
        context = {"plan_id": pid, "revision": claim["payload"]["revision"],
                   "step_key": key, "job_id": jid, "agent_id": aid}
        args = claim["payload"]["args"]
        receipt = tools.default_registry().invoke("report.render", args, granted=set(CAPS),
                                                   tenant_id="tn_a", context=context)
        result = {**context, "capability": CAPS[0], **receipt}
        if mutate:
            mutate(result)
        self.assertTrue(jobs.complete(self.c, jid, "test-worker", claim["fence"], result))
        return result["evidence_digest"]

    def test_enqueue_and_step_link_rollback_together(self):
        pid = self.make_plan()
        self.c.execute("""CREATE TRIGGER reject_step_link BEFORE UPDATE ON plan_steps
                          WHEN NEW.status='queued' BEGIN SELECT RAISE(ABORT,'injected fault'); END""")
        self.c.commit()
        with self.assertRaises(sqlite3.Error):
            P.decompose(self.c, "tn_a", pid)
        self.assertEqual(self.jobs_count(), 0)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM job_events").fetchone()[0], 0)
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["steps"][0]["status"], "pending")
        self.c.execute("DROP TRIGGER reject_step_link")
        self.c.commit()
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["steps"][0]["job_id"], jid)

    def test_concurrent_decompose_links_once(self):
        pid = self.make_plan()
        barrier = threading.Barrier(4)
        results = []
        errors = []
        lock = threading.Lock()

        def run():
            conn = self.d.connect()
            try:
                barrier.wait(timeout=10)
                result = P.decompose(conn, "tn_a", pid)
                with lock:
                    results.append(result)
            except Exception as exc:
                with lock:
                    errors.append(exc)
            finally:
                conn.close()

        ts = [threading.Thread(target=run) for _ in range(4)]
        for t in ts:
            t.start()
        for t in ts:
            t.join(15)
        self.assertFalse(any(t.is_alive() for t in ts))
        self.assertEqual(errors, [])
        self.assertEqual(sum(len(x["enqueued"]) for x in results), 1)
        self.assertEqual(self.jobs_count(), 1)

    def test_preseeded_wrong_job_kind_is_rejected(self):
        pid = self.make_plan()
        jobs.enqueue(self.c, "tn_a", "task.execute", {}, idempotency_key=pid + ":r1:one")
        with self.assertRaises(P.PlannerError):
            P.decompose(self.c, "tn_a", pid)
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["steps"][0]["status"], "pending")
        self.assertEqual(self.jobs_count(), 1)

    def test_revision_revokes_running_lease_and_requires_expected_revision(self):
        pid = self.make_plan()
        self.attach_agent(pid)
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        claim = jobs.lease(self.c, "w")
        self.assertEqual(claim["payload"]["revision"], 1)
        self.assertEqual(P.revise(self.c, "tn_a", pid, plan(), CAPS, expected_revision=1)["revision"], 2)
        self.assertTrue(jobs.cancel_requested(self.c, jid, worker_id="w", fence=claim["fence"]))
        self.assertEqual(jobs.get(self.c, "tn_a", jid)["status"], "cancelled")
        self.assertFalse(jobs.heartbeat(self.c, jid, "w", claim["fence"]))
        self.assertFalse(jobs.complete(self.c, jid, "w", claim["fence"], {"stale": True}))
        self.assertEqual(agents.history(self.c, "tn_a", pid)[0]["status"], "cancelled")
        with self.assertRaises(P.PlannerError):
            P.approve(self.c, "tn_a", pid, expected_revision=1)
        with self.assertRaises(P.PlannerError):
            P.revise(self.c, "tn_a", pid, plan(), CAPS, expected_revision=1)
        self.assertEqual(P.approve(self.c, "tn_a", pid, expected_revision=2)["revision"], 2)

    def test_bounded_dead_job_generations(self):
        pid = self.make_plan()
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        for generation in range(P.MAX_STEP_JOB_GENERATIONS):
            for attempt in range(3):
                claim = jobs.lease(self.c, "w")
                self.assertEqual(claim["id"], jid)
                state = jobs.fail(self.c, jid, "w", claim["fence"], "controlled failure", retry_delay=0)
                self.assertEqual(state, "retrying" if attempt < 2 else "dead")
            rec = P.reconcile(self.c, "tn_a", pid)
            if generation < P.MAX_STEP_JOB_GENERATIONS - 1:
                jid = rec["enqueued"][0]["job_id"]
            else:
                self.assertEqual(rec["enqueued"], [])
                self.assertIn("one", rec["failed"])
        self.assertEqual(self.jobs_count(), P.MAX_STEP_JOB_GENERATIONS)
        self.assertEqual(P.reconcile(self.c, "tn_a", pid)["enqueued"], [])
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["steps"][0]["status"], "failed")

    def test_explicit_cancellation_is_not_retried(self):
        pid = self.make_plan()
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        self.assertTrue(jobs.cancel(self.c, "tn_a", jid))
        rec = P.reconcile(self.c, "tn_a", pid)
        self.assertEqual(rec["cancelled"], ["one"])
        self.assertEqual(rec["enqueued"], [])
        self.assertEqual(self.jobs_count(), 1)

    def test_done_job_recovers_and_completion_is_atomic(self):
        pid = self.make_plan(second=True)
        aid = self.attach_agent(pid)
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        digest = self.finish_job(pid, jid, aid)
        self.c.execute("""CREATE TRIGGER reject_dependent_link BEFORE UPDATE ON plan_steps
                          WHEN NEW.step_key='two' AND NEW.status='queued'
                          BEGIN SELECT RAISE(ABORT,'injected fault'); END""")
        self.c.commit()
        with self.assertRaises(sqlite3.Error):
            P.complete_step(self.c, "tn_a", pid, "one", job_id=jid, evidence_digest=digest)
        self.assertEqual(self.jobs_count(), 1)
        self.assertEqual(P.get_plan(self.c, "tn_a", pid)["steps"][0]["status"], "queued")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM plan_step_events").fetchone()[0], 0)
        self.c.execute("DROP TRIGGER reject_dependent_link")
        self.c.commit()

        rec = P.reconcile(self.c, "tn_a", pid)
        self.assertEqual(rec["completed"], ["one"])
        self.assertEqual(rec["enqueued"][0]["step"], "two")
        self.assertEqual(self.jobs_count(), 2)
        self.assertEqual(P.reconcile(self.c, "tn_a", pid)["enqueued"], [])
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "one", job_id=jid, evidence_digest="sha256:" + "0"*64)

    def test_wrong_outer_job_id_with_intact_receipt_refused(self):
        pid = self.make_plan()
        aid = self.attach_agent(pid)
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        digest = self.finish_job(pid, jid, aid, mutate=lambda result: result.update(job_id="jb_other"))
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "one", job_id=jid, evidence_digest=digest)
        self.assertIn("one", P.reconcile(self.c, "tn_a", pid)["failed"])

    def test_invalid_link_does_not_cancel_unrelated_job(self):
        pid = self.make_plan()
        P.decompose(self.c, "tn_a", pid)
        other = jobs.enqueue(self.c, "tn_a", "task.execute", {"title": "unrelated"})
        self.c.execute("UPDATE plan_steps SET job_id=? WHERE plan_id=? AND step_key='one'", (other, pid))
        self.c.commit()
        self.assertIn("one", P.reconcile(self.c, "tn_a", pid)["failed"])
        self.assertEqual(jobs.get(self.c, "tn_a", other)["status"], "queued")
        P.revise(self.c, "tn_a", pid, plan(), CAPS)
        self.assertEqual(jobs.get(self.c, "tn_a", other)["status"], "queued")

    def test_mutated_output_with_old_digest_refused(self):
        pid = self.make_plan()
        aid = self.attach_agent(pid)
        jid = P.decompose(self.c, "tn_a", pid)["enqueued"][0]["job_id"]
        digest = self.finish_job(pid, jid, aid, mutate=lambda result: result["output"].update(report="tampered"))
        with self.assertRaises(P.PlannerError):
            P.complete_step(self.c, "tn_a", pid, "one", job_id=jid, evidence_digest=digest)
        rec = P.reconcile(self.c, "tn_a", pid)
        self.assertEqual(rec["failed"], ["one"])
        self.assertFalse(rec["plan_completed"])
        self.assertEqual(rec["enqueued"], [])
        self.assertEqual(self.jobs_count(), 1)


if __name__ == "__main__":
    unittest.main()
