"""Mission Control backend APIs: Hive, ecosystem, requirements, providers."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, db


class TestMissionControlAPI(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "mc.db"))
        self.d.migrate()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.assertEqual(st, 201)
        self.token = p["data"]["token"]; self.user = p["data"]["user"]
        self.call = lambda method, path, body=None: self.api.handle(method, "/api/v1" + path, body, self.token, "t")

    def tearDown(self):
        self._td.cleanup()

    def test_hive_agent_task_memory_and_requirements_ecosystem(self):
        st, h = self.call("GET", "/hive")
        self.assertEqual(st, 200); self.assertFalse(h["data"]["exists"])
        st, h = self.call("POST", "/hive/init", {"name": "Mission Hive"})
        self.assertEqual(st, 201, h); hid = h["data"]["hive_id"]
        st, ag = self.call("POST", "/hive/agents", {"name": "researcher", "specialist": "research",
                                                    "capabilities": ["research", "mat.read"]})
        self.assertEqual(st, 201, ag)
        st, h = self.call("GET", "/hive")
        self.assertEqual(st, 200); self.assertTrue(h["data"]["exists"]); self.assertEqual(len(h["data"]["agents"]), 1)
        st, task = self.call("POST", "/hive/tasks", {"capability": "research", "payload": {"q": "aluminium"}})
        self.assertEqual(st, 201, task); self.assertEqual(task["data"]["status"], "pending")
        st, tasks = self.call("GET", "/hive/tasks")
        self.assertEqual(st, 200); self.assertEqual(tasks["data"][0]["capability"], "research")
        # lifecycle change
        st, lc = self.call("POST", "/hive/agents/%s/lifecycle" % ag["data"]["agent_id"], {"status": "paused"})
        self.assertEqual(st, 200, lc)
        # ecosystem + requirements + provider readiness
        st, eco = self.call("GET", "/ecosystem/capabilities")
        self.assertEqual(st, 200); self.assertIn("ergynth.capabilities/1", eco["data"]["manifests"]["schema"])
        self.assertEqual(eco["data"]["mat"]["records"], 119)
        st, req = self.call("GET", "/requirements/summary")
        import json as _json
        _reg = _json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "requirements", "registry.json")))
        _expected_total = sum(len(wp["requirements"]) for wp in _reg["work_packages"])
        self.assertEqual(st, 200); self.assertEqual(req["data"]["total"], _expected_total)
        self.assertIn("IMPLEMENTED", req["data"]["statuses"])
        st, prov = self.call("GET", "/providers/readiness")
        self.assertEqual(st, 200); self.assertIn(prov["data"]["status"], ("blocked_no_live_provider", "ready_for_live_probe"))
        # unknown route still 404
        st, _ = self.call("GET", "/hive/does-not-exist")
        self.assertEqual(st, 404)


if __name__ == "__main__":
    unittest.main()
