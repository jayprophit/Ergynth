"""Offline qualification of the optional Linux namespace backend."""
import os
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server import containment as runner


class RunnerTests(unittest.TestCase):
    def test_missing_backend_never_falls_back(self):
        for mode in ("unknown", runner.NAMESPACE):
            with patch.dict(os.environ, ERGYNTH_CONTAINMENT=mode), patch.object(
                    runner, "_namespace_probe", return_value=(False, "disabled")):
                result = runner.run_script({"a.py": "print(1)"}, "a.py")
                self.assertFalse(result["available"])
                self.assertFalse(result["ran"])

    def test_reject_noncanonical_paths_before_execution(self):
        with patch.dict(os.environ, ERGYNTH_CONTAINMENT=runner.BACKEND), patch.object(
                runner, "_probe", return_value=(True, None)):
            for name in ("/abs.py", "../outside.py", "./x.py", "d//x.py", "C:/x.py", "d\\a.py"):
                result = runner.run_script({name: "pass"}, name)
                self.assertFalse(result["ran"])
                self.assertEqual(result["reason"], "unsafe workspace path")

    def test_output_limit_and_cleanup(self):
        with patch.dict(os.environ, ERGYNTH_CONTAINMENT=runner.BACKEND):
            if not runner.status()["available"]:
                self.skipTest("no child processes")
            result = runner.run_script({"a.py": "print('x'*1000000)"}, "a.py", max_output_bytes=64)
            self.assertEqual(result["stdout"], "x"*64)
            self.assertTrue(result["workspace_cleaned"])

    @patch.dict(os.environ, ERGYNTH_CONTAINMENT=runner.NAMESPACE, ERG_PARENT_ONLY="sentinel")
    def test_namespace_boundaries(self):
        st = runner.status()
        if not st["available"]:
            if os.getenv("ERGYNTH_REQUIRE_NAMESPACE") == "1":
                self.fail(st["reason_unavailable"])
            self.skipTest(st["reason_unavailable"])
        with tempfile.TemporaryDirectory() as td, socket.socket() as listener:
            host = Path(td) / "host-only"
            host.write_text("parent")
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            port = listener.getsockname()[1]
            with socket.create_connection(("127.0.0.1", port), timeout=2):
                pass
            script = """
import os, socket, sys, pathlib
assert not os.path.exists(sys.argv[1])
assert 'ERG_PARENT_ONLY' not in os.environ
assert not os.path.exists('/proc/1/root')
assert pathlib.Path('input.txt').read_text() == 'input'
try:
    pathlib.Path('input.txt').write_text('overwritten')
except OSError:
    pass
else:
    raise AssertionError('workspace writable')
pathlib.Path('/tmp/scratch').write_text('private')
with socket.socket() as client:
    client.settimeout(1)
    assert client.connect_ex(('127.0.0.1', int(sys.argv[2]))) != 0
print('isolated')
"""
            result = runner.run_script({"probe.py": script, "input.txt": "input"}, "probe.py", str(host), str(port))
            self.assertEqual(result["exit_code"], 0, result)
            self.assertEqual(result["stdout"].strip(), "isolated")
            self.assertTrue(result["workspace_cleaned"])
            self.assertTrue(result["os_containment"])
            self.assertEqual(host.read_text(), "parent")
        result = runner.run_script({"slow.py": "import time;time.sleep(10)"}, "slow.py", timeout=0.5)
        self.assertTrue(result["timed_out"], result)
        self.assertTrue(result["workspace_cleaned"])
