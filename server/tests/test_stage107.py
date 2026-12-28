"""Stage 107/108 remediation tests: scheduler eligibility, leases, self-dev integrity."""
from __future__ import annotations
import json, os, sys, tempfile, time, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, project_profiles as pp, requirements_scheduler as rs, self_development as sd


class TestHiveProfile(unittest.TestCase):
    def test_hive_repo_is_not_still_blocked(self):
        p = pp.get_profile("hive_mind")
        self.assertEqual(p["repository"], "jayprophit/hive-mind-rea-template")
        self.assertEqual(p["observed_revision"], "082d6d8c7466a57b61008259e843dc39291b9249")
        self.assertEqual(p["status"], "profile_ready"); self.assertEqual(p["license"], "AGPL-3.0-or-later")
        plan = pp.plan("hive_mind", "test")
        self.assertTrue(plan["commands"]); self.assertTrue(pp.validate_manifest()["ok"])
        self.assertEqual(pp.profile_for_repository("jayprophit/hive-mind-rea-template")["id"], "hive_mind")

    def test_profile_runner_uses_minimal_environment(self):
        os.environ["ERG_SECRET_SENTINEL"] = "do-not-leak"
        env = pp.build_minimal_env({"AGENT_BRIDGE_DIR": "/tmp/ab"})
        self.assertNotIn("ERG_SECRET_SENTINEL", env); self.assertEqual(env["AGENT_BRIDGE_DIR"], "/tmp/ab")
        self.assertNotIn("OPENCODE_GO_API_KEY", env)
        captured = {}
        def fake(argv, cwd, timeout, env=None):
            captured.update(env or {}); return {"exit_code": 0, "stdout": "", "stderr": "", "duration_ms": 1, "timed_out": False}
        with tempfile.TemporaryDirectory() as td:
            out = pp.execute_plan({"project_id": "x", "phase": "test", "commands": [["python3", "-c", "pass"]],
                                   "environment": {"runtime_env": {"AGENT_BRIDGE_DIR": "/tmp/ab"}}}, td, runner=fake)
        self.assertTrue(out["ok"]); self.assertNotIn("ERG_SECRET_SENTINEL", captured)
        self.assertEqual(captured.get("AGENT_BRIDGE_DIR"), "/tmp/ab")


class TestRequirementsScheduler(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, "s.db")
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def _synthetic_registry(self):
        return {
            "status_weights": {"NOT_STARTED": 0.0, "PARTIAL": 0.5, "IMPLEMENTED": 0.75, "TESTED": 0.9,
                               "SIMULATED": 0.9, "INTEGRATED": 0.95, "LIVE_VERIFIED": 1.0,
                               "INDEPENDENTLY_VERIFIED": 1.0, "COMPLETE": 1.0, "SPECIFIED": 0.2,
                               "RESEARCHED": 0.1, "BLOCKED": 0.0},
            "work_packages": [
                {"id": "WP-A", "title": "A", "priority": "P0", "requirements": [
                    {"id": "A-1", "title": "base", "status": "NOT_STARTED", "depends_on": []},
                    {"id": "A-2", "title": "dep", "status": "PARTIAL", "depends_on": ["A-1"]},
                    {"id": "A-3", "title": "unresolved", "status": "NOT_STARTED", "depends_on": ["NOPE-1"]},
                    {"id": "A-4", "title": "done", "status": "TESTS", "depends_on": []},
                ]},
                {"id": "WP-B", "title": "B", "priority": "P1", "depends_on": ["WP-A"], "requirements": [
                    {"id": "B-1", "title": "wp dep", "status": "NOT_STARTED", "depends_on": []}]},
            ]}

    def test_dependency_eligibility_unresolved_and_wp_prerequisites(self):
        reg = self._synthetic_registry()
        out = rs.select_candidates(self.c, "t", registry=reg, limit=10, persist=False)
        selected = {c["id"]: c for c in out["selected"]}
        self.assertIn("A-1", selected); self.assertTrue(selected["A-1"]["ready"])
        self.assertNotIn("A-2", selected)  # A-1 incomplete
        self.assertNotIn("B-1", selected)  # WP-A incomplete
        blocked = {c["id"]: c for c in out["blocked_sample"]}
        self.assertIn("prerequisite_incomplete:A-1:NOT_STARTED", blocked["A-2"]["readiness_reasons"])
        self.assertTrue(any("unresolved_prerequisite:NOPE-1" in x for x in blocked["A-3"]["readiness_reasons"]))
        self.assertTrue(any("work_package_prerequisite_incomplete:WP-A" in x for x in blocked["B-1"]["readiness_reasons"]))
        # Completion propagation: once A-1 is complete, A-2 becomes ready.
        reg["work_packages"][0]["requirements"][0]["status"] = "COMPLETE"
        out2 = rs.select_candidates(self.c, "t", registry=reg, limit=10, persist=False)
        self.assertIn("A-2", {c["id"] for c in out2["selected"]})
        self.assertNotIn("B-1", {c["id"] for c in out2["selected"]})

    def test_atomic_claim_duplicate_prevention_heartbeat_and_expiry_recovery(self):
        claim = rs.claim_requirement(self.c, "t", "POL-LIC-001b", "worker-a", lease_seconds=0.2)
        self.assertTrue(claim["claimed"], claim)
        dup = rs.claim_requirement(self.c, "t", "POL-LIC-001b", "worker-b", lease_seconds=60)
        self.assertFalse(dup["claimed"]); self.assertEqual(dup["reason"], "already_claimed")
        # active lease excluded from selection
        out = rs.select_candidates(self.c, "t", limit=50, persist=False)
        self.assertNotIn("POL-LIC-001b", {c["id"] for c in out["selected"]})
        self.assertTrue(rs.heartbeat_requirement_lease(self.c, "t", "POL-LIC-001b", claim["lease_id"], lease_seconds=0.1)["ok"])
        time.sleep(0.15)
        rec = rs.recover_requirement_leases(self.c, "t")
        self.assertIn("POL-LIC-001b", rec["recovered"])
        claim2 = rs.claim_requirement(self.c, "t", "POL-LIC-001b", "worker-b", lease_seconds=30)
        self.assertTrue(claim2["claimed"])
        rel = rs.release_requirement(self.c, "t", "POL-LIC-001b", claim2["lease_id"], status="queued", note="done")
        self.assertTrue(rel["released"])

    def test_deferred_requirement_not_permanently_starved_and_state_errors_explicit(self):
        rid = "POL-LIC-001b"
        for _ in range(5):
            rs.record_attempt(self.c, "t", rid, note="deferred", defer=True)
        reg = rs.req_mod.load_registry()
        rwp = next(wp for wp in reg["work_packages"] if any(x["id"] == rid for x in wp["requirements"]))
        custom = {"status_weights": reg["status_weights"], "work_packages": [rwp]}
        out = rs.select_candidates(self.c, "t", registry=custom, limit=10, persist=False)
        match = [c for c in out["selected"] + out["blocked_sample"] if c["id"] == rid]
        self.assertTrue(match)
        self.assertTrue(match[0]["escalated"]); self.assertTrue(match[0]["eligible"])
        # Missing state table must raise, not silently reset state.
        self.c.execute("DROP TABLE requirement_work_state"); self.c.commit()
        with self.assertRaises(rs.SchedulerError):
            rs.select_candidates(self.c, "t", limit=5, persist=False)

    def test_scheduling_never_changes_registry_and_report_scope(self):
        rep = rs.completion_report(); self.assertEqual(rep["scope"], 630)
        v = rs.validate_dependency_graph(); self.assertTrue(v["ok"])
        out = rs.select_candidates(self.c, "t", limit=3, persist=True)
        self.assertTrue(out["no_false_completion"])
        for c in out["selected"]:
            self.assertNotIn(c["status"], rs.COMPLETE_STATES)
        row = self.c.execute("SELECT status FROM requirement_work_state WHERE tenant_id=? AND requirement_id=?", ("t", out["selected"][0]["id"])).fetchone()
        self.assertEqual(row["status"], "selected")
        with self.assertRaises(rs.SchedulerError):
            rs.record_attempt(self.c, "t", "NOPE-1")


class TestSelfDevelopmentSafety(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.base = os.path.join(self.td.name, "base"); os.makedirs(self.base)
        os.makedirs(os.path.join(self.base, "server"))
        with open(os.path.join(self.base, "feature.py"), "w") as f: f.write("def value():\n    return 1\n")
        with open(os.path.join(self.base, "server", "auth.py"), "w") as f: f.write("SECRET = 1\n")
        self.ws = os.path.join(self.td.name, "workspace")
        self.manifest = sd.snapshot_manifest(self.base)

    def tearDown(self): self.td.cleanup()

    def _workspace_change(self, content="def value():\n    return 2\n"):
        sd.copy_snapshot(self.base, self.ws, self.manifest)
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write(content)
        return sd.compute_changes(self.manifest, self.ws)

    def test_snapshot_streaming_large_file_protected_secret_rollback(self):
        # >2 MiB binary-safe asset must be supported with streaming hashing.
        big = os.path.join(self.base, "asset.bin")
        with open(big, "wb") as f: f.write(b"\x00\xffAB" * 700000)  # 2.8 MB
        m = sd.snapshot_manifest(self.base)
        self.assertIn("asset.bin", m["files"]); self.assertEqual(m["files"]["asset.bin"]["bytes"], 2800000)
        self.assertIn("total_bytes", m)
        sd.copy_snapshot(self.base, self.ws, m)
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 3\n")
        ch = sd.compute_changes(m, self.ws)
        self.assertEqual(ch["changed_paths"], ["feature.py"])
        with open(os.path.join(self.ws, "server", "auth.py"), "w") as f: f.write("SECRET = 0\n")
        with self.assertRaises(sd.SelfDevelopmentError): sd.compute_changes(m, self.ws)
        with open(os.path.join(self.ws, "server", "auth.py"), "w") as f: f.write("SECRET = 1\n")
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("TOKEN = ghp_" + "A" * 24 + "\n")
        with self.assertRaises(sd.SelfDevelopmentError): sd.compute_changes(m, self.ws)
        rb = sd.rollback_workspace(self.base, self.ws)
        self.assertTrue(rb["ok"])

    def test_missing_mismatched_stale_failing_test_evidence_rejected(self):
        ch = self._workspace_change()
        self.assertIsNotNone(sd.publish_changeset)
        ev = sd.build_test_evidence(repository="jayprophit/Ergynth", base_commit="base1", changeset=ch,
                                    environment="linux-ci", commands=["python3 -m unittest"], exit_codes=[0], tests_run=3)
        self.assertEqual(sd.validate_test_evidence([ev], "jayprophit/Ergynth", "base1", ch), [])
        for bad in (None, [], [dict(ev, tests_run=0)], [dict(ev, changeset_digest="sha256:bad")],
                    [dict(ev, tested_tree_digest="sha256:other")], [dict(ev, repository="other/repo")],
                    [dict(ev, failures=1)], [dict(ev, exit_codes=[1])], [dict(ev, started_at="not-a-time")]):
            self.assertTrue(sd.validate_test_evidence(bad, "jayprophit/Ergynth", "base1", ch))

    def _adapter(self, head="base1", check_state="success", required=None, pr_head="sha_pr"):
        class A:
            def __init__(self): self.committed = None; self.merged = False
            def verify_repository(self, repo, base): return True
            def get_head(self, repo): return head
            def create_branch(self, repo, branch, base): return True
            def commit_files(self, repo, branch, files, title): self.committed = files; return "sha_new"
            def open_pull_request(self, repo, branch, title, body): return {"number": 7, "sha": "sha_pr"}
            def get_checks(self, repo, sha):
                return {"checks": [{"name": "ci", "conclusion": check_state, "head_sha": sha},
                                   {"name": "docs", "conclusion": "skipped", "head_sha": sha}], "pending": []}
            def get_pr_head(self, repo, n): return pr_head
            def get_required_checks(self, repo, branch): return required if required is not None else ["ci"]
            def merge_pull_request(self, repo, n, sha): self.merged = True; return {"merged": True, "sha": "merge_sha"}
        return A()

    def test_publication_stages_exact_bytes_requires_evidence_and_heads(self):
        ch = self._workspace_change("def value():\n    return 7\n")
        ev = sd.build_test_evidence(repository="jayprophit/Ergynth", base_commit="base1", changeset=ch,
                                    environment="linux-ci", commands=["pytest"], exit_codes=[0], tests_run=1)
        a = self._adapter()
        pub = sd.publish_changeset(a, repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                   manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                   expected_tests=[ev])
        self.assertEqual(a.committed["feature.py"], b"def value():\n    return 7\n")
        self.assertEqual(pub["published_blob_digests"]["feature.py"], sd._sha_bytes(b"def value():\n    return 7\n"))
        # mutate workspace after changeset verified -> exact staged race rejection
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 999\n")
        with self.assertRaises((sd.SelfDevelopmentError, sd.PublicationError)):
            sd.publish_changeset(self._adapter(), repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                 manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                 expected_tests=[ev])
        # restore for head/tests tests
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 7\n")
        for adapter, tests in ((self._adapter(head="other"), [ev]), (self._adapter(), None), (self._adapter(), [])):
            with self.assertRaises(sd.PublicationError):
                sd.publish_changeset(adapter, repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                     manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                     expected_tests=tests)

    def test_merge_requires_explicit_required_checks_success_and_head(self):
        ch = self._workspace_change()
        ev = sd.build_test_evidence(repository="jayprophit/Ergynth", base_commit="base1", changeset=ch,
                                    environment="linux-ci", commands=["pytest"], exit_codes=[0], tests_run=1)
        a = self._adapter(); pub = sd.publish_changeset(a, repository="jayprophit/Ergynth", base_commit="base1",
                                                         branch="dev/x", manifest=self.manifest, workspace_root=self.ws,
                                                         changeset=ch, title="x", body="y", expected_tests=[ev])
        pr = pub["pull_request"]
        ok = sd.merge_if_green(a, "jayprophit/Ergynth", pr); self.assertTrue(ok["merged"])
        # Required skipped check fails; explicit policy only for optional docs is fine.
        skip = self._adapter(check_state="skipped")
        self.assertFalse(sd.merge_if_green(skip, "jayprophit/Ergynth", pr)["merged"])
        # Neutral/skipped behavior only allowed with explicit authoritative policy.
        neutral = self._adapter(check_state="neutral")
        self.assertFalse(sd.merge_if_green(neutral, "jayprophit/Ergynth", pr)["merged"])
        self.assertTrue(sd.merge_if_green(self._adapter(check_state="skipped"), "jayprophit/Ergynth", pr,
                                          policy={"allowed_non_success": {"ci": ["skipped"]}})["merged"])
        # Missing required checks specification fails closed.
        nd = self._adapter(); nd.get_required_checks = None
        self.assertFalse(sd.merge_if_green(nd, "jayprophit/Ergynth", pr)["merged"])
        # PR head changed before merge is refused.
        self.assertFalse(sd.merge_if_green(self._adapter(pr_head="changed"), "jayprophit/Ergynth", pr)["merged"])


if __name__ == "__main__":
    unittest.main()
