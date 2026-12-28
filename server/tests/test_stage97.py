"""Stage 97: executable seven-project profile contracts and fail-closed execution."""
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import project_profiles as pp


class TestProjectProfiles(unittest.TestCase):
    def test_manifest_covers_seven_projects_with_honest_blocker(self):
        v = pp.validate_manifest()
        self.assertTrue(v["ok"], v); self.assertEqual(v["profile_count"], 7)
        m = pp.manifest(); self.assertEqual(m["schema"], pp.MANIFEST_SCHEMA)
        self.assertEqual(m["ownership"]["Aetherius-OS"], ["IDE-Workspace", "Poietek", "Universal-Bridge"])
        self.assertEqual(m["ownership"]["Genesis"], ["Genesis-Model"])
        hive = pp.get_profile("hive_mind")
        self.assertEqual(hive["repository"], "jayprophit/hive-mind-rea-template")
        self.assertEqual(hive["status"], "profile_ready"); self.assertEqual(hive["license"], "AGPL-3.0-or-later")
        self.assertTrue(any("test_federation.py" in f for f in hive["required_files"]))
        hplan = pp.plan("hive_mind", "test")
        self.assertTrue(hplan["commands"] and hplan["fail_closed"] and not hplan["shell"])
        self.assertEqual(pp.profile_for_repository("jayprophit/hive-mind-rea-template")["id"], "hive_mind")
        self.assertEqual(pp.profile_for_repository("jayprophit/Genesis")["id"], "genesis")

    def test_plans_are_argv_only_and_toolchain_preflighted(self):
        p = pp.plan("ergynth", "test")
        self.assertFalse(p["shell"]); self.assertTrue(p["fail_closed"])
        for cmd in p["commands"]:
            self.assertIsInstance(cmd, list); self.assertTrue(all(isinstance(x, str) and x for x in cmd))
        with self.assertRaises(pp.ProfileError):
            pp.plan("ergynth", "not-a-phase")
        with self.assertRaises(pp.ProfileError):
            pp.get_profile("missing")
        avail = pp.toolchain_readiness([["definitely-no-such-executable-xyz"]], [])
        self.assertFalse(avail["available"]); self.assertIn("definitely-no-such-executable-xyz", avail["missing"])

    def test_execute_plan_records_hashes_and_stops_on_failure(self):
        calls = []
        def fake_runner(argv, cwd, timeout):
            calls.append((argv, cwd, timeout))
            return {"exit_code": 0 if argv[0] == "python3" else 3, "stdout": "ok " + argv[-1],
                    "stderr": "", "duration_ms": 1.5, "timed_out": False}
        plan = {"project_id": "ergynth", "phase": "test", "repository": "jayprophit/Ergynth",
                "observed_revision": "abc", "commands": [["python3", "-m", "unittest"], ["npm", "test"]]}
        with tempfile.TemporaryDirectory() as td:
            ev = pp.execute_plan(plan, td, runner=fake_runner, commit_sha="commit1")
        self.assertFalse(ev["ok"]); self.assertEqual(ev["status"], "failed")
        self.assertEqual(ev["steps_executed"], 2); self.assertEqual(len(calls), 2)
        self.assertTrue(ev["evidence"][0]["passed"]); self.assertFalse(ev["evidence"][1]["passed"])
        self.assertTrue(ev["evidence"][0]["stdout_sha256"].startswith("sha256:"))
        self.assertFalse(ev["shell"])
        ev2 = pp.execute_plan({"project_id": "x", "phase": "test", "commands": [["python3", "-c", "pass"]]},
                              os.path.dirname(os.path.abspath(__file__)),
                              runner=lambda a, c, t: {"exit_code": 0, "stdout": "", "stderr": "", "duration_ms": 1, "timed_out": False})
        self.assertTrue(ev2["ok"]); self.assertEqual(ev2["steps_executed"], 1)

    def test_no_commands_phase_is_explicit_not_passed(self):
        with tempfile.TemporaryDirectory() as td:
            ev = pp.execute_plan({"project_id": "aetherius_os", "phase": "test", "commands": []}, td)
        self.assertFalse(ev["ok"]); self.assertEqual(ev["status"], "no_commands_for_phase")


if __name__ == "__main__": unittest.main()
