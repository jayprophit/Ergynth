"""Stage 107/108: Hive profile reconciliation, requirements scheduler and self-development safety."""
from __future__ import annotations
import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, project_profiles as pp, requirements_scheduler as rs, self_development as sd


class TestHiveProfile(unittest.TestCase):
    def test_hive_repo_is_not_still_blocked(self):
        p = pp.get_profile("hive_mind")
        self.assertEqual(p["repository"], "jayprophit/hive-mind-rea-template")
        self.assertEqual(p["observed_revision"], "082d6d8c7466a57b61008259e843dc39291b9249")
        self.assertEqual(p["status"], "profile_ready"); self.assertEqual(p["license"], "AGPL-3.0-or-later")
        plan = pp.plan("hive_mind", "test")
        self.assertTrue(any("test_federation.py" in " ".join(c) or "unittest" in " ".join(c) for c in plan["commands"]))
        self.assertEqual(pp.profile_for_repository("jayprophit/hive-mind-rea-template")["id"], "hive_mind")
        self.assertTrue(pp.validate_manifest()["ok"])


class TestRequirementsScheduler(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self.td.name, "s.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def test_scope_validation_and_candidates_never_mark_complete(self):
        v = rs.validate_dependency_graph(); self.assertTrue(v["ok"], v)
        rep = rs.completion_report(); self.assertEqual(rep["scope"], 630)
        out = rs.select_candidates(self.c, "t", limit=5, persist=True)
        self.assertEqual(out["scope"], 630); self.assertGreater(out["eligible"], 0)
        self.assertLessEqual(len(out["selected"]), 5)
        for c in out["selected"]:
            self.assertNotIn(c["status"], rs.COMPLETE_STATES)
            self.assertTrue(c["next_action"]); self.assertIn("score", c)
        # registry status remains unchanged by scheduling; state row is selected
        reg = rs.req_mod.load_registry()
        chosen_id = out["selected"][0]["id"]
        before = next(r["status"] for r in rs.inventory(reg) if r["id"] == chosen_id)
        self.assertNotIn(before, rs.COMPLETE_STATES)
        row = self.c.execute("SELECT status FROM requirement_work_state WHERE tenant_id=? AND requirement_id=?", ("t", chosen_id)).fetchone()
        self.assertEqual(row["status"], "selected")

    def test_attempt_deferral_escalation_and_invalid_status(self):
        rid = rs.select_candidates(self.c, "t", limit=1, persist=False)["selected"][0]["id"]
        for i in range(3):
            row = rs.record_attempt(self.c, "t", rid, note="attempt", defer=True)
        self.assertEqual(row["attempts"], 3); self.assertEqual(row["deferrals"], 3); self.assertEqual(row["status"], "deferred")
        with self.assertRaises(rs.SchedulerError):
            rs.record_attempt(self.c, "t", "NOPE-1", note="x")
        with self.assertRaises(rs.SchedulerError):
            rs.record_attempt(self.c, "t", rid, status="bad")

    def test_completion_report_and_operational_vs_simulated(self):
        rep = rs.completion_report()
        self.assertEqual(rep["scope"], 630)
        self.assertAlmostEqual(rep["weighted_completion_pct"] + rep["remaining_pct"], 100.0, places=1)
        self.assertIn("SIMULATED", rep["by_status"])
        self.assertIn("operational_complete_states", rep)


class TestSelfDevelopmentSafety(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.base = os.path.join(self.td.name, "base"); os.makedirs(self.base)
        os.makedirs(os.path.join(self.base, "server"))
        open(os.path.join(self.base, "feature.py"), "w").write("def value():\n    return 1\n")
        open(os.path.join(self.base, "server", "auth.py"), "w").write("SECRET = 1\n")
        self.ws = os.path.join(self.td.name, "workspace")
        self.manifest = sd.snapshot_manifest(self.base)

    def tearDown(self): self.td.cleanup()

    def test_snapshot_protected_paths_secret_and_rollback(self):
        sd.copy_snapshot(self.base, self.ws, self.manifest)
        open(os.path.join(self.ws, "feature.py"), "w").write("def value():\n    return 2\n")
        ch = sd.compute_changes(self.manifest, self.ws)
        self.assertEqual(ch["changed_paths"], ["feature.py"]); self.assertEqual(ch["changes"][0]["action"], "modified")
        self.assertTrue(sd.verify_changeset(ch, self.manifest, self.ws)["ok"])
        # protected governance path cannot be changed
        open(os.path.join(self.ws, "server", "auth.py"), "w").write("SECRET = 0\n")
        with self.assertRaises(sd.SelfDevelopmentError):
            sd.compute_changes(self.manifest, self.ws)
        # restore protected file, attempt apparent secret in feature change
        open(os.path.join(self.ws, "server", "auth.py"), "w").write("SECRET = 1\n")
        open(os.path.join(self.ws, "feature.py"), "w").write("TOKEN = ghp_" + "A" * 24 + "\n")
        with self.assertRaises(sd.SelfDevelopmentError):
            sd.compute_changes(self.manifest, self.ws)
        rb = sd.rollback_workspace(self.base, self.ws)
        self.assertTrue(rb["ok"]); self.assertEqual(open(os.path.join(self.ws, "feature.py")).read(), "def value():\n    return 1\n")

    def test_publication_adapter_expected_head_tests_and_green_checks(self):
        sd.copy_snapshot(self.base, self.ws, self.manifest)
        open(os.path.join(self.ws, "feature.py"), "w").write("def value():\n    return 3\n")
        ch = sd.compute_changes(self.manifest, self.ws)
        class FakeAdapter:
            def __init__(self, head="base1", check_state="green"):
                self.head = head; self.check_state = check_state; self.calls = []
            def verify_repository(self, repo, base): self.calls.append(("verify", repo, base)); return True
            def get_head(self, repo): return self.head
            def create_branch(self, repo, branch, base): self.calls.append(("branch", branch, base)); return True
            def commit_files(self, repo, branch, files, title): self.calls.append(("commit", sorted(files))); return "sha_new"
            def open_pull_request(self, repo, branch, title, body): self.calls.append(("pr", branch)); return {"number": 7, "sha": "sha_pr"}
            def get_checks(self, repo, sha):
                return {"checks": [{"name": "ci", "conclusion": "success" if self.check_state == "green" else "failure"}], "pending": []}
            def merge_pull_request(self, repo, number, sha): self.calls.append(("merge", number, sha)); return {"merged": True, "sha": "merge_sha"}
        a = FakeAdapter()
        pub = sd.publish_changeset(a, repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                   manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                   expected_tests=[{"passed": True}])
        self.assertEqual(pub["status"], "pr_opened_checks_pending")
        m = sd.merge_if_green(a, "jayprophit/Ergynth", pub["pull_request"]); self.assertTrue(m["merged"])
        # expected-head conflict blocks publication
        with self.assertRaises(sd.PublicationError):
            sd.publish_changeset(FakeAdapter(head="other"), repository="jayprophit/Ergynth", base_commit="base1",
                                 branch="dev/x", manifest=self.manifest, workspace_root=self.ws, changeset=ch,
                                 title="x", body="y", expected_tests=[{"passed": True}])
        # failing tests block publication
        with self.assertRaises(sd.PublicationError):
            sd.publish_changeset(FakeAdapter(), repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                 manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                 expected_tests=[{"passed": False}])
        # failing CI does not merge
        bad = FakeAdapter(check_state="failure")
        self.assertFalse(sd.merge_if_green(bad, "jayprophit/Ergynth", pub["pull_request"])["merged"])


if __name__ == "__main__":
    unittest.main()
