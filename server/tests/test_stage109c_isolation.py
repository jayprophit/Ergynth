"""Stage 109C-P1: OS-level sandbox qualification for engineering.test_execute.

On platforms that cannot spawn child processes (e.g. iOS) the capability reports
execution_unavailable and these tests skip; they run for real on the clean Linux runner.
"""
import os
import random
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from server import engineering_capabilities as ec

TEST_RUNNER = 'import unittest\n\nclass T(unittest.TestCase):\n    def test_ok(self):\n        self.assertTrue(True)\n\nif __name__ == "__main__":\n    unittest.main()\n'


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.root = Path(self.td.name)
        (self.root / "tests").mkdir()
        (self.root / "tests" / "test_ok.py").write_text(TEST_RUNNER, encoding="utf-8")
        probe = ec.dispatch("engineering.test_execute",
                            {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                             "timeout_seconds": 30, "include_paths": ["tests"]}, root=str(self.root))
        self.assertTrue(probe.get("ok"), probe)
        self.can_exec = probe["result"].get("status") not in ("execution_unavailable", "isolation_unavailable")
        self.probe_status = probe["result"].get("status")

    def _require_exec(self):
        if not self.can_exec:
            self.skipTest("child execution/isolation unavailable on this platform: " + str(self.probe_status))

    def tearDown(self):
        self.td.cleanup()

    def run_tests(self, timeout=30, extra_env=None):
        old = {}
        for k, v in (extra_env or {}).items():
            old[k] = os.environ.get(k)
            os.environ[k] = v
        try:
            out = ec.dispatch("engineering.test_execute",
                              {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                               "timeout_seconds": timeout, "include_paths": ["tests"]}, root=str(self.root))
        finally:
            for k, v in old.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.assertTrue(out.get("ok"), out)
        return out["result"]

    def test_sandbox_mode_reported_and_tests_pass(self):
        self._require_exec()
        r = self.run_tests()
        self.assertEqual(r["status"], "passed")
        self.assertIn("mode", r["sandbox"])
        self.assertIn(r["sandbox"]["network"], ("isolated", "not_isolated"))
        self.assertTrue(r["sandbox"]["workspace"] == "copy")

    def test_writes_contained_in_sandbox_copy(self):
        self._require_exec()
        (self.root / "tests" / "test_write.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_write(self):\n"
            "        open('leak.txt', 'w').write('x')\n        self.assertTrue(os.path.exists('leak.txt'))\n",
            encoding="utf-8")
        try:
            r = self.run_tests()
            self.assertEqual(r["status"], "passed", r.get("stderr_tail"))
            self.assertFalse((self.root / "leak.txt").exists(), "child write escaped the sandbox copy")
            self.assertFalse((self.root / "tests" / "leak.txt").exists())
        finally:
            os.unlink(self.root / "tests" / "test_write.py")

    def test_secret_environment_not_exposed_to_child(self):
        self._require_exec()
        sentinel = "sentinel-secret-value-" + str(random.randint(1000, 9999))
        (self.root / "tests" / "test_env.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_env(self):\n"
            "        print('ENVKEYS', sorted(os.environ))\n"
            "        print('HAS', os.environ.get('OPENCODE_GO_API_KEY', 'absent'))\n"
            "        self.assertNotIn('OPENCODE_GO_API_KEY', os.environ)\n",
            encoding="utf-8")
        try:
            r = self.run_tests(extra_env={"OPENCODE_GO_API_KEY": sentinel})
            self.assertEqual(r["status"], "passed", r.get("stderr_tail"))
            combined = r["stdout_tail"] + r["stderr_tail"]
            self.assertNotIn(sentinel, combined)
            self.assertNotIn("OPENCODE_GO_API_KEY", combined)
        finally:
            os.unlink(self.root / "tests" / "test_env.py")

    def test_git_and_aetherius_state_excluded_from_sandbox(self):
        self._require_exec()
        (self.root / ".git").mkdir()
        (self.root / ".git" / "config").write_text("secret-config", encoding="utf-8")
        (self.root / ".aetherius" / "checkpoints").mkdir(parents=True)
        (self.root / ".aetherius" / "checkpoints" / "cp.json").write_text("{}", encoding="utf-8")
        (self.root / "tests" / "test_excluded.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_excluded(self):\n"
            "        self.assertFalse(os.path.exists('.git'))\n"
            "        self.assertFalse(os.path.exists('.aetherius'))\n"
            "        self.assertFalse(os.path.exists('git_config_leak'))\n",
            encoding="utf-8")
        try:
            r = self.run_tests()
            self.assertEqual(r["status"], "passed", r.get("stderr_tail"))
            self.assertTrue(r["sandbox"]["git_dir_absent"])
            self.assertTrue(r["sandbox"]["aetherius_state_absent"])
        finally:
            os.unlink(self.root / "tests" / "test_excluded.py")

    def test_timeout_terminates_process_tree(self):
        self._require_exec()
        (self.root / "tests" / "test_hang.py").write_text(
            "import subprocess, sys, time, unittest\nclass T(unittest.TestCase):\n    def test_hang(self):\n"
            "        subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "        time.sleep(60)\n",
            encoding="utf-8")
        try:
            started = time.time()
            out = ec.dispatch("engineering.test_execute",
                              {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                               "timeout_seconds": 2, "include_paths": ["tests"]}, root=str(self.root))
            elapsed = time.time() - started
            self.assertTrue(out.get("ok"), out)
            self.assertEqual(out["result"]["status"], "timeout")
            self.assertLess(elapsed, 20, "process tree was not terminated promptly")
        finally:
            os.unlink(self.root / "tests" / "test_hang.py")

    def test_combined_native_output_limit_is_a_failed_execution(self):
        self._require_exec()
        (self.root / "tests" / "test_output_limit.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n"
            "    def test_output(self):\n"
            "        os.write(1, b'A' * 600000)\n"
            "        os.write(2, b'B' * 600000)\n", encoding="utf-8")
        r = self.run_tests()
        self.assertEqual(r["status"], "sandbox_limit_exceeded", r)
        self.assertEqual(r["error_code"], "output_limit_exceeded")
        self.assertTrue(r["executed"])
        self.assertFalse(r["verified"])
        self.assertLessEqual(r["sandbox"]["observed_output_bytes"], ec.MAX_TEST_OUTPUT_BYTES + 1)
        self.assertEqual(r["sandbox"]["max_combined_output_bytes"], ec.MAX_TEST_OUTPUT_BYTES)
        self.assertLessEqual(len(r["stdout_tail"]), ec.TEST_OUTPUT_TAIL_BYTES)
        self.assertLessEqual(len(r["stderr_tail"]), ec.TEST_OUTPUT_TAIL_BYTES)

    def test_network_isolation_when_bwrap_active(self):
        self._require_exec()
        (self.root / "tests" / "test_net.py").write_text(
            "import socket, unittest\nclass T(unittest.TestCase):\n    def test_net(self):\n"
            "        s = socket.socket()\n        s.settimeout(3)\n"
            "        try:\n            s.connect(('1.1.1.1', 80))\n            blocked = False\n"
            "        except OSError:\n            blocked = True\n        finally:\n            s.close()\n"
            "        self.assertTrue(blocked)\n",
            encoding="utf-8")
        try:
            r = self.run_tests()
            if r["sandbox"]["mode"] != "bwrap":
                self.skipTest("bubblewrap not active in this environment (mode=%s)" % r["sandbox"]["mode"])
            self.assertEqual(r["sandbox"]["network"], "isolated")
            self.assertEqual(r["status"], "passed", r.get("stderr_tail") or r.get("stdout_tail"))
        finally:
            os.unlink(self.root / "tests" / "test_net.py")

    def test_argv_validation_remains_defence_in_depth(self):
        for argv in (["bash", "-c", "id"], ["python3", "-c", "import os"],
                     ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "*; rm -rf /"]):
            r = ec.dispatch("engineering.test_execute", {"argv": argv}, root=str(self.root))
            self.assertFalse(r.get("ok"), argv)
            self.assertEqual(r["error"]["code"], "permission_denied")

    def test_fail_closed_when_isolation_unavailable(self):
        old = os.environ.get("ERG_CAP_REQUIRE_ISOLATION")
        os.environ["ERG_CAP_REQUIRE_ISOLATION"] = "1"
        try:
            import unittest.mock as mock
            with mock.patch.object(ec, "_sandbox_available", return_value=None):
                out = ec.dispatch("engineering.test_execute",
                                  {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                                   "include_paths": ["tests"]}, root=str(self.root))
            self.assertTrue(out.get("ok"), out)
            r = out["result"]
            self.assertEqual(r["status"], "isolation_unavailable")
            self.assertFalse(r["executed"])
            self.assertFalse(r["verified"])
            self.assertEqual(r["sandbox"]["mode"], "none")
            self.assertTrue(r["sandbox"]["required_isolation"])
        finally:
            if old is None:
                os.environ.pop("ERG_CAP_REQUIRE_ISOLATION", None)
            else:
                os.environ["ERG_CAP_REQUIRE_ISOLATION"] = old

    def test_explicit_input_selection_and_credential_exclusion(self):
        self._require_exec()
        (self.root / ".env").write_text("SECRET_TOKEN=abc", encoding="utf-8")
        (self.root / "server.pem").write_text("-----BEGIN PRIVATE KEY-----", encoding="utf-8")
        (self.root / "extra").mkdir()
        (self.root / "extra" / "data.txt").write_text("extra-data", encoding="utf-8")
        (self.root / "tests" / "test_selection.py").write_text(
            "import os, unittest\nclass T(unittest.TestCase):\n    def test_selection(self):\n"
            "        self.assertTrue(os.path.isdir('tests'))\n"
            "        self.assertFalse(os.path.exists('.env'))\n"
            "        self.assertFalse(os.path.exists('server.pem'))\n"
            "        self.assertFalse(os.path.exists('extra'))\n",
            encoding="utf-8")
        try:
            out = ec.dispatch("engineering.test_execute",
                              {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                               "timeout_seconds": 30, "include_paths": ["tests"]}, root=str(self.root))
            self.assertTrue(out.get("ok"), out)
            r = out["result"]
            self.assertEqual(r["status"], "passed", r.get("stderr_tail") or r.get("stdout_tail"))
            sb = r["sandbox"]
            self.assertTrue(sb["explicit_selection"])
            self.assertGreaterEqual(sb["files_copied"], 1)
        finally:
            for f in (".env", "server.pem"):
                try:
                    os.unlink(self.root / f)
                except OSError:
                    pass
            shutil.rmtree(self.root / "extra", ignore_errors=True)
            try:
                os.unlink(self.root / "tests" / "test_selection.py")
            except OSError:
                pass

    def test_symlink_in_workspace_skipped_not_followed(self):
        self._require_exec()
        outside = tempfile.TemporaryDirectory()
        try:
            target = Path(outside.name) / "outside.txt"
            target.write_text("outside-secret", encoding="utf-8")
            os.symlink(target, self.root / "tests" / "link_out.txt")
            (self.root / "tests" / "test_nolink.py").write_text(
                "import os, unittest\nclass T(unittest.TestCase):\n    def test_nolink(self):\n"
                "        self.assertFalse(os.path.lexists('tests/link_out.txt'))\n", encoding="utf-8")
            try:
                r = self.run_tests()
                self.assertEqual(r["status"], "passed", r.get("stderr_tail") or r.get("stdout_tail"))
                self.assertGreaterEqual(r["sandbox"]["symlinks_skipped"], 1)
            finally:
                os.unlink(self.root / "tests" / "link_out.txt")
                os.unlink(self.root / "tests" / "test_nolink.py")
        finally:
            outside.cleanup()

    def test_missing_selection_fails_before_isolation_or_process_probe(self):
        import unittest.mock as mock
        with mock.patch.object(ec,"_sandbox_available") as probe:
            r=ec.dispatch("engineering.test_execute",{"argv":["python3","-m","unittest","discover","-s","tests"]},root=str(self.root))
            self.assertFalse(r["ok"])
            self.assertEqual(r["error"]["code"],"input_selection_required")
            probe.assert_not_called()

    def test_unsafe_missing_or_overlapping_selection_never_dispatches(self):
        import unittest.mock as mock
        (self.root/".env").write_text("DUMMY=fixture")
        (self.root/"link").symlink_to(self.root/"tests",target_is_directory=True)
        for paths in (["."],["missing"],[".env"],["link"],["tests","tests/test_ok.py"],["tests","tests"]):
            with self.subTest(paths=paths), mock.patch.object(ec,"_sandbox_available") as probe:
                r=ec.dispatch("engineering.test_execute",
                    {"argv":["python3","-m","unittest","discover","-s","tests"],"include_paths":paths},root=str(self.root))
                self.assertFalse(r["ok"],r)
                self.assertIn(r["error"]["code"],("invalid_request","invalid_path","permission_denied"))
                probe.assert_not_called()

    def test_aggregate_input_limit_enforced(self):
        self._require_exec()
        import unittest.mock as mock
        with mock.patch.object(ec, "MAX_SANDBOX_FILES", 0):
            out = ec.dispatch("engineering.test_execute",
                              {"argv": ["python3", "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
                               "include_paths": ["tests"]}, root=str(self.root))
        self.assertTrue(out.get("ok"), out)
        r = out["result"]
        self.assertEqual(r["status"], "sandbox_limit_exceeded")
        self.assertFalse(r["executed"])
        self.assertEqual(r["error_code"], "sandbox_limit_exceeded")


if __name__ == "__main__":
    unittest.main()
