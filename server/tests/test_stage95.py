"""Stage 95: imported-repository OS-contained execution and Genesis V3 adapter checks."""
from __future__ import annotations
import hashlib, json, os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import containment, db, repo_execution, repo_intel, genesis_predictive as gp


class TestRepoExecution(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "r.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()
        self.files = {"tests/__init__.py": "", "tests/test_smoke.py": "import unittest\nclass T(unittest.TestCase):\n    def test_ok(self): self.assertEqual(2+2, 4)\n",
                      "src/core.py": "def value(): return 2\n", "README.md": "# Demo\n"}
        self.out = repo_intel.import_repository(self.c, "t", "demo", self.files, provider="github",
                                                 source_url="https://example.test/demo", commit_sha="deadbeef")
        self.rid = self.out["repository_id"]

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_snapshot_pinned_and_integrity_checked(self):
        snap = repo_execution.stage_repository(self.c, "t", self.rid, commit_sha="deadbeef")
        self.assertEqual(snap["commit_sha"], "deadbeef"); self.assertEqual(snap["file_count"], 4)
        self.assertTrue(snap["snapshot_sha256"].startswith("sha256:"))
        with self.assertRaises(repo_execution.RepoExecutionError):
            repo_execution.stage_repository(self.c, "t", self.rid, commit_sha="other")
        self.c.execute("UPDATE repository_files SET content=? WHERE repository_id=? AND path=?", ("tampered", self.rid, "src/core.py")); self.c.commit()
        with self.assertRaises(repo_execution.RepoExecutionError):
            repo_execution.stage_repository(self.c, "t", self.rid)

    def test_no_fallback_when_os_containment_unavailable(self):
        with mock.patch.object(containment, "status", return_value={"available": True, "backend": "restricted-subprocess", "os_containment": False}):
            r = repo_execution.run_repository_tests(self.c, "t", self.rid)
        self.assertFalse(r["ran"]); self.assertFalse(r["passed"]); self.assertFalse(r["available"])
        self.assertIn("OS containment unavailable", r["reason"])
        self.assertIsNone(r["execution"])

    def test_require_os_containment_blocks_restricted_runner(self):
        with mock.patch.object(containment, "status", return_value={"available": True, "backend": "restricted-subprocess", "os_containment": False, "filesystem_boundary": "x", "network_isolation": "y"}):
            r = containment.run_script({"a.py": "print(1)"}, "a.py", require_os_containment=True)
        self.assertFalse(r["available"]); self.assertFalse(r["ran"]); self.assertIn("OS containment required", r["reason"])

    def test_requested_test_file_cannot_escape_snapshot(self):
        with self.assertRaises(repo_execution.RepoExecutionError):
            repo_execution.select_test_files(self.files, ["../outside.py"])
        self.assertEqual(repo_execution.select_test_files(self.files), ["tests/test_smoke.py"])

    def test_namespace_path_invokes_contained_runner_and_evidence(self):
        fake_status = {"available": True, "backend": "linux-namespace", "os_containment": True,
                       "filesystem_boundary": "ro", "network_isolation": "private"}
        fake_exec = {"available": True, "ran": True, "backend": "linux-namespace", "os_containment": True,
                     "reason": None, "exit_code": 0, "stdout": "OK", "stderr": "", "timed_out": False,
                     "workspace_cleaned": True, "stdout_sha256": "sha256:x", "stderr_sha256": "sha256:y",
                     "filesystem_boundary": "ro", "network_isolation": "private", "duration_ms": 4}
        with mock.patch.object(containment, "status", return_value=fake_status), \
             mock.patch.object(containment, "run_script", return_value=fake_exec) as run:
            r = repo_execution.run_repository_tests(self.c, "t", self.rid, test_files=["tests/test_smoke.py"])
        self.assertTrue(r["passed"]); self.assertTrue(r["ran"]); self.assertTrue(r["os_containment"])
        kw = run.call_args.kwargs
        self.assertTrue(kw["require_os_containment"])
        self.assertIn("src/core.py", run.call_args.args[0])
        self.assertEqual(r["evidence"]["stdout_sha256"], "sha256:x")


class TestGenesisAdapter(unittest.TestCase):
    def test_verify_executable_and_reject_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            good = os.path.join(td, "good.json")
            json.dump({"schema": gp.CHECKPOINT_SCHEMA, "name": "v3", "version": "3", "cost": 1.0,
                       "predictor": {"kind": "movement_rule", "table": {"0": [0, 0]}}}, open(good, "w"))
            info = gp.verify_checkpoint(good)
            self.assertTrue(info["ok"]); self.assertEqual(info["kind"], "movement_rule")
            self.assertTrue(info["sha256"].startswith("sha256:"))
            legacy = os.path.join(td, "legacy.json")
            json.dump({"name": "movement_rule", "version": "1"}, open(legacy, "w"))
            with self.assertRaises(gp.GenesisCheckpointError):
                gp.verify_checkpoint(legacy)
            bad = os.path.join(td, "bad.json")
            open(bad, "w").write('{"schema":"%s","predictor":{"kind":"movement_rule"},"x":NaN}' % gp.CHECKPOINT_SCHEMA)
            with self.assertRaises(gp.GenesisCheckpointError):
                gp.verify_checkpoint(bad)
            self.assertEqual([x for x in gp.discover_checkpoints([td]) if x["ok"]], [info])
            hybrid = os.path.join(td, "hybrid.json")
            json.dump({"schema": gp.CHECKPOINT_SCHEMA, "name": "genesis_hybrid_v3", "version": "v3",
                       "predictor": {"kind": "genesis_hybrid_v3", "selection": {"selected": "movement_rule"},
                                     "selected": {"kind": "movement_rule", "table": {"0": [0, 0]}}}}, open(hybrid, "w"))
            self.assertEqual(gp.verify_checkpoint(hybrid)["kind"], "genesis_hybrid_v3")

    def test_no_inference_without_genesis_checkout(self):
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, "c.json")
            json.dump({"schema": gp.CHECKPOINT_SCHEMA, "name": "v3", "version": "3",
                       "predictor": {"kind": "persistence"}}, open(p, "w"))
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("GENESIS_ROOT", None)
                with self.assertRaises(gp.GenesisAdapterUnavailable):
                    gp.run_predictive_inference(p, [])
            with self.assertRaises(gp.GenesisAdapterUnavailable):
                gp.load_genesis_module(td)

    def test_adapter_invokes_canonical_loader_and_reports_baseline(self):
        with tempfile.TemporaryDirectory() as td:
            os.makedirs(os.path.join(td, "world_model"))
            open(os.path.join(td, "world_model", "__init__.py"), "w").write("")
            open(os.path.join(td, "world_model", "jepa_v3.py"), "w").write(
                "CHECKPOINT_SCHEMA=%r\n"
                "class PersistencePredictor:\n    def fit(self, x): return self\n    def predict(self, obs, a): return obs\n"
                "class HybridPredictor:\n    def load_checkpoint(self, p): self.p=p\n    def predict(self, obs, a): return [obs[0]+1, obs[1]]\n"
                "    def estimate_uncertainty(self, obs, a): return {'confidence': 1.0}\n"
                "    def predict_distribution(self, obs, a): return {tuple([obs[0]+1, obs[1]]): 1.0}\n" % gp.CHECKPOINT_SCHEMA)
            cp = os.path.join(td, "c.json")
            json.dump({"schema": gp.CHECKPOINT_SCHEMA, "name": "fake-test-stub", "version": "test",
                       "predictor": {"kind": "persistence"}}, open(cp, "w"))
            r = gp.run_predictive_inference(cp, [{"obs": [1, 2], "action": 0, "next_state": [2, 2]}], genesis_root=td)
            self.assertTrue(r["advisory_only"]); self.assertEqual(r["evaluation"]["correct"], 1)
            self.assertEqual(r["evaluation"]["persistence_accuracy"], 0.0)
            self.assertFalse(r["independence"]["independent_model_verified"])
            # Clean imported test module namespace for other tests.
            sys.modules.pop("world_model.jepa_v3", None); sys.modules.pop("world_model", None)
            if td in sys.path: sys.path.remove(td)


if __name__ == "__main__":
    unittest.main()
