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

    def _ev(self, ch, **kw):
        payload = dict(repository="jayprophit/Ergynth", base_commit="base1", changeset=ch,
                       environment="linux-ci", commands=["pytest"], exit_codes=[0], tests_run=1)
        payload.update(kw)
        return sd.build_test_evidence(**payload)

    def test_snapshot_streaming_large_file_protected_secret_rollback_and_env_allowlist(self):
        big = os.path.join(self.base, "asset.bin")
        with open(big, "wb") as f: f.write(b"\x00\xffAB" * 700000)  # 2.8 MB
        m = sd.snapshot_manifest(self.base)
        self.assertIn("asset.bin", m["files"]); self.assertEqual(m["files"]["asset.bin"]["bytes"], 2800000)
        self.assertIn("mode", m["files"]["feature.py"])
        sd.copy_snapshot(self.base, self.ws, m)
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 3\n")
        ch = sd.compute_changes(m, self.ws); self.assertEqual(ch["changed_paths"], ["feature.py"])
        with open(os.path.join(self.ws, "server", "auth.py"), "w") as f: f.write("SECRET = 0\n")
        with self.assertRaises(sd.SelfDevelopmentError): sd.compute_changes(m, self.ws)
        with open(os.path.join(self.ws, "server", "auth.py"), "w") as f: f.write("SECRET = 1\n")
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("TOKEN = ghp_" + "A" * 24 + "\n")
        with self.assertRaises(sd.SelfDevelopmentError): sd.compute_changes(m, self.ws)
        self.assertTrue(sd.rollback_workspace(self.base, self.ws)["ok"])
        # Untrusted runtime_env cannot override PATH or inject loader/preload variables.
        for bad in ({"PATH": "/tmp/evil"}, {"LD_PRELOAD": "x.so"}, {"OPENCODE_GO_API_KEY": "x"}, {"PYTHONPATH": "/tmp"}):
            with self.assertRaises(pp.ProfileError): pp.build_minimal_env(bad)
        self.assertEqual(pp.build_minimal_env({"AGENT_BRIDGE_DIR": "/tmp/ab"})["AGENT_BRIDGE_DIR"], "/tmp/ab")

    def test_receipt_runner_freshness_and_superseded_evidence_rejected(self):
        ch = self._workspace_change()
        ev = self._ev(ch)
        args = dict(trusted_runner_ids=["ergynth-trusted-runner"])
        self.assertEqual(sd.validate_test_evidence([ev], "jayprophit/Ergynth", "base1", ch, **args), [])
        bad_cases = [
            dict(ev, receipt="sha256:" + "0" * 64),                # F010 digest-shaped but wrong
            dict(ev, runner_id="model-supplied-runner"),          # untrusted runner
            dict(ev, tests_run=0), dict(ev, changeset_digest="sha256:bad"),
            dict(ev, tested_tree_digest="sha256:other"), dict(ev, repository="other/repo"),
            dict(ev, failures=1), dict(ev, exit_codes=[1]), dict(ev, started_at="not-a-time"),
            dict(ev, started_at="2026-01-01T00:00:00Z", finished_at="2026-01-01T00:00:01Z"), # expired
            dict(ev, started_at="2099-01-01T00:00:00Z", finished_at="2099-01-01T00:00:01Z"), # future
        ]
        for bad in bad_cases:
            self.assertTrue(sd.validate_test_evidence([bad], "jayprophit/Ergynth", "base1", ch, **args), bad)
        # missing trusted runner allowlist fails closed; superseded attempt rejected
        self.assertTrue(sd.validate_test_evidence([ev], "jayprophit/Ergynth", "base1", ch))
        self.assertEqual(sd.validate_test_evidence([ev], "jayprophit/Ergynth", "base1", ch,
                                                    trusted_runner_ids=["ergynth-trusted-runner"],
                                                    current_attempt_id="attempt-1", now=sd.datetime.now(sd.timezone.utc)), [])
        self.assertTrue(sd.validate_test_evidence([ev], "jayprophit/Ergynth", "base1", ch,
                                                   trusted_runner_ids=["ergynth-trusted-runner"],
                                                   current_attempt_id="attempt-2", now=sd.datetime.now(sd.timezone.utc)))

    def _adapter(self, *, head="base1", check_state="success", required=None, pr_head=None,
                 bad_remote_tree=False, bad_pr_base=False, missing_head_sha=False, target_head="base1",
                 check_issuer=None, checks_override=None):
        outer = self
        class A:
            def __init__(self):
                self.committed = None; self.merged = False; self.commit_sha = "sha_new"; self.branch = None; self.files = {}
            def verify_repository(self, repo, base): return True
            def get_head(self, repo, branch="main"): return head
            def create_branch(self, repo, branch, base): self.branch = branch; return True
            def commit_files(self, repo, branch, files, title): self.files = self.committed = files; return self.commit_sha
            def get_branch_head(self, repo, branch): return self.commit_sha
            def get_remote_tree_manifest(self, repo, sha):
                tree = {p: dict(v) for p, v in outer.manifest["files"].items()}
                for p, data in self.files.items():
                    if data is None: tree.pop(p, None)
                    else: tree[p] = {"sha256": sd._sha_bytes(data), "bytes": len(data), "mode": "100644"}
                if bad_remote_tree and tree: tree[sorted(tree)[0]] = dict(tree[sorted(tree)[0]], sha256="sha256:" + "0"*64)
                return tree
            def open_pull_request(self, repo, branch, target, title, body):
                return {"number": 7, "sha": self.commit_sha}
            def get_pull_request(self, repo, n):
                base_sha = "wrongbase" if bad_pr_base else "base1"
                return {"number": 7, "head": {"ref": self.branch, "sha": self.commit_sha},
                        "base": {"ref": "main", "sha": base_sha}}
            def get_checks(self, repo, sha):
                if checks_override is not None: return checks_override
                chk = {"name": "ci", "conclusion": check_state, "head_sha": sha, "repository": repo}
                if check_issuer: chk["issuer"] = check_issuer
                if missing_head_sha: chk.pop("head_sha")
                return {"repository": repo, "head_sha": sha,
                        "checks": [chk, {"name": "docs", "conclusion": "skipped", "head_sha": sha, "repository": repo}],
                        "pending": []}
            def get_pr_head(self, repo, n): return pr_head if pr_head is not None else self.commit_sha
            def get_required_checks(self, repo, branch): return required if required is not None else ["ci"]
            def merge_pull_request(self, repo, n, sha): self.merged = True; return {"merged": True, "sha": "merge_sha"}
        return A()

    def _publish(self, adapter, ch, ev, **kw):
        return sd.publish_changeset(adapter, repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                    manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                    expected_tests=[ev], trusted_runner_ids=["ergynth-trusted-runner"],
                                    target_branch="main", **kw)

    def test_publication_stages_exact_bytes_checks_remote_integrity_and_heads(self):
        ch = self._workspace_change("def value():\n    return 7\n"); ev = self._ev(ch)
        a = self._adapter(); pub = self._publish(a, ch, ev)
        self.assertEqual(a.committed["feature.py"], b"def value():\n    return 7\n")
        self.assertEqual(pub["published_blob_digests"]["feature.py"], sd._sha_bytes(b"def value():\n    return 7\n"))
        self.assertEqual(pub["pull_request"]["sha"], "sha_new")
        # mutate workspace after verification -> rejected
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 999\n")
        with self.assertRaises((sd.SelfDevelopmentError, sd.PublicationError)):
            self._publish(self._adapter(), ch, ev)
        with open(os.path.join(self.ws, "feature.py"), "w") as f: f.write("def value():\n    return 7\n")
        for adapter, tests in ((self._adapter(head="other"), [ev]), (self._adapter(), None), (self._adapter(), []),
                               (self._adapter(bad_remote_tree=True), [ev]), (self._adapter(bad_pr_base=True), [ev]),
                               (self._adapter(head="changed"), [ev]),
                               (self._adapter(pr_head="other"), [ev])):
            with self.assertRaises(sd.PublicationError):
                sd.publish_changeset(adapter, repository="jayprophit/Ergynth", base_commit="base1", branch="dev/x",
                                     manifest=self.manifest, workspace_root=self.ws, changeset=ch, title="x", body="y",
                                     expected_tests=tests, trusted_runner_ids=["ergynth-trusted-runner"])

    def test_merge_requires_required_checks_identity_issuer_and_current_heads(self):
        ch = self._workspace_change(); ev = self._ev(ch)
        a = self._adapter(); pub = self._publish(a, ch, ev); pr = pub["pull_request"]
        self.assertTrue(sd.merge_if_green(a, "jayprophit/Ergynth", pr)["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(check_state="skipped"), "jayprophit/Ergynth", pr)["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(check_state="neutral"), "jayprophit/Ergynth", pr)["merged"])
        self.assertTrue(sd.merge_if_green(self._adapter(check_state="skipped"), "jayprophit/Ergynth", pr,
                                          policy={"allowed_non_success": {"ci": ["skipped"]}})["merged"])
        # Missing head_sha on required check fails (F012), as do stale PR head and moved target branch.
        self.assertFalse(sd.merge_if_green(self._adapter(missing_head_sha=True), "jayprophit/Ergynth", pr)["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(pr_head="other"), "jayprophit/Ergynth", pr)["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(head="newmain"), "jayprophit/Ergynth", pr)["merged"])
        # Trusted issuer policy enforced when specified/required.
        self.assertTrue(sd.merge_if_green(self._adapter(check_issuer="github-actions"), "jayprophit/Ergynth", pr,
                                          policy={"require_issuer": True, "trusted_issuers": ["github-actions"]})["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(check_issuer="unknown"), "jayprophit/Ergynth", pr,
                                           policy={"require_issuer": True, "trusted_issuers": ["github-actions"]})["merged"])
        self.assertFalse(sd.merge_if_green(self._adapter(check_issuer=None), "jayprophit/Ergynth", pr,
                                           policy={"require_issuer": True, "trusted_issuers": ["github-actions"]})["merged"])
        # Duplicate same-name jobs: one failed run must prevent merge.
        dup = {"repository": "jayprophit/Ergynth", "head_sha": pr["sha"], "pending": [],
               "checks": [{"name": "ci", "conclusion": "success", "head_sha": pr["sha"]},
                          {"name": "ci", "conclusion": "failure", "head_sha": pr["sha"]}]}
        self.assertFalse(sd.merge_if_green(self._adapter(checks_override=dup), "jayprophit/Ergynth", pr)["merged"])
        # Missing required-check discovery fails closed.
        nd = self._adapter(); nd.get_required_checks = None
        self.assertFalse(sd.merge_if_green(nd, "jayprophit/Ergynth", pr)["merged"])

if __name__ == "__main__":
    unittest.main()
