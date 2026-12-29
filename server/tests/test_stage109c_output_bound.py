"""Real, bounded child-output qualification; no untrusted workspace execution."""
import os
import subprocess
import sys
import time
import unittest

from server import engineering_capabilities as ec


@unittest.skipUnless(os.name == "posix", "POSIX pipe selection required")
class OutputBoundTests(unittest.TestCase):
    def capture(self, code, timeout=3, limit=65536):
        start = time.monotonic()
        proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, start_new_session=True)
        try:
            result = ec._capture_bounded(proc, timeout, limit)
            self.assertIsNotNone(proc.poll(), "child must be reaped")
            self.assertTrue(proc.stdout.closed and proc.stderr.closed)
            self.assertLess(time.monotonic() - start, timeout + 6)
            return result
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=3)
            proc.stdout.close()
            proc.stderr.close()

    def test_small_success_and_both_streams(self):
        r = self.capture("import sys; print('ok'); print('error', file=sys.stderr)")
        self.assertEqual(r["status"], "finished")
        self.assertEqual(r["exit_code"], 0)
        self.assertEqual(r["stdout_tail"], "ok\n")
        self.assertEqual(r["stderr_tail"], "error\n")
        self.assertEqual(r["output_bytes"], 9)

    def test_combined_stream_limit_not_per_stream(self):
        r = self.capture("import os; os.write(1, b'A'*40000); os.write(2, b'B'*40000)")
        self.assertEqual(r["status"], "output_limit_exceeded")
        self.assertLessEqual(r["output_bytes"], 65537)
        self.assertLessEqual(len(r["stdout_tail"]), 2000)
        self.assertLessEqual(len(r["stderr_tail"]), 2000)

    def test_output_below_limit_but_tail_bounded(self):
        r = self.capture("import os; os.write(1, b'x'*50000+b'end')")
        self.assertEqual(r["status"], "finished")
        self.assertEqual(r["output_bytes"], 50003)
        self.assertEqual(len(r["stdout_tail"]), 2000)
        self.assertTrue(r["stdout_tail"].endswith("end"))

    def test_timeout_with_inherited_pipe_and_exited_leader(self):
        code = ("import subprocess, sys;"
                "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(10)']);"
                "print('parent exited')")
        r = self.capture(code, timeout=1)
        self.assertEqual(r["status"], "timeout")
        self.assertIn("parent exited", r["stdout_tail"])


if __name__ == "__main__":
    unittest.main()
