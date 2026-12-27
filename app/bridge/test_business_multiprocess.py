"""Multi-process concurrency qualification for the Ergynth business bridge."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent


class BusinessMultiProcessTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.store = os.path.join(self.td.name, "business_journey.json")
        self.env = dict(os.environ, BRIDGE_BUSINESS_STORE=self.store, PYTHONPATH=str(ROOT))

    def tearDown(self):
        self.td.cleanup()

    def test_four_processes_writing_same_store_are_serialized_atomically(self):
        # Skip only where the environment cannot spawn subprocesses (e.g. iPad Python).
        try:
            probe = subprocess.run([sys.executable, "-c", "print('ok')"], capture_output=True,
                                   text=True, timeout=10)
        except Exception as exc:  # noqa: BLE001
            self.skipTest("subprocess unavailable: " + type(exc).__name__)
        if probe.returncode != 0:
            self.skipTest("subprocess execution unavailable")
        workers = 4
        per_worker = 12
        script = r'''
import json, os, sys
sys.path.insert(0, os.environ["BRIDGE_DIR"])
import business_api as biz
worker = int(sys.argv[1])
for i in range(int(sys.argv[2])):
    r = biz.action({"action":"receive_enquiry","enquiry_id":f"ENQ-W{worker}-{i}",
        "customer_name":f"Customer {worker}-{i}","contact":f"w{worker}-{i}@test",
        "description":"concurrent write","channel":"api"})
    if not r["ok"]:
        print(json.dumps(r)); sys.exit(2)
# duplicate id from another worker must be rejected
d = biz.action({"action":"receive_enquiry","enquiry_id":"ENQ-W0-0",
    "customer_name":"duplicate","contact":"dup@test","description":"dup","channel":"api"})
print(json.dumps({"duplicate_rejected": (not d["ok"] and d.get("error")=="business_validation")}))
'''
        procs = []
        for w in range(workers):
            env = dict(self.env, BRIDGE_DIR=str(ROOT))
            procs.append(subprocess.Popen([sys.executable, "-c", script, str(w), str(per_worker)],
                                          cwd=str(ROOT), env=env, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True))
        outputs = []
        for p in procs:
            out, err = p.communicate(timeout=60)
            self.assertEqual(p.returncode, 0, out + "\n" + err)
            outputs.append(json.loads(out.strip().splitlines()[-1]))
        self.assertTrue(all(o["duplicate_rejected"] for o in outputs), outputs)
        saved = json.loads(Path(self.store).read_text(encoding="utf-8"))
        self.assertEqual(len(saved["enquiries"]), workers * per_worker)
        self.assertEqual(len(saved["customers"]), workers * per_worker)
        self.assertEqual(len(saved["enquiries"]), len(set(saved["enquiries"])))
        self.assertTrue(os.path.exists(self.store + ".lock"))
        self.assertEqual(oct(os.stat(self.store).st_mode & 0o777), "0o600")


if __name__ == "__main__":
    unittest.main()
