import subprocess
import sys
import unittest
from pathlib import Path
from scripts import reproduce_candidate as profile


class ReproductionTests(unittest.TestCase):
    def test_profile_reproduces_all_protected_cases(self):
        root = Path(__file__).resolve().parents[2]
        ids, files = profile.inventory(root)
        self.assertEqual(len(files), 4)
        self.assertGreaterEqual(len(ids), 12)
        result = subprocess.run([sys.executable, "-B", "-m", "unittest", "-v", *ids],
                                cwd=root, capture_output=True, timeout=60, check=True)
        profile.confirm(result.stderr, ids)
        for bad in (result.stderr.replace(b"... ok", b"... skipped", 1),
                    result.stderr + b"token=examplefakevalue123456", b"OK\n"):
            with self.assertRaises(ValueError):
                profile.confirm(bad, ids)
