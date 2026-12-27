"""Wave 7 conversational creation, immutable versions, restore and progress."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, creation as C, db


class TestCreationV2(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "c2.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); self.c.commit()
        self.p = C.create_project(self.c, "tn_a", "Atlas App", "Build a lightweight task planning web application",
                                  idempotency_key="v2-1")
        self.pid = self.p["project_id"]

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_versions_messages_conversation_changes_and_restore(self):
        versions = C.list_versions(self.c, "tn_a", self.pid)
        self.assertEqual([v["version"] for v in versions], [1])
        msgs = C.messages(self.c, "tn_a", self.pid)
        self.assertEqual(msgs[0]["role"], "assistant")
        # dark mode change creates candidate version and invalidates tests
        out = C.converse(self.c, "tn_a", self.pid, "Make it dark mode")
        self.assertTrue(out["applied"]); self.assertEqual(out["version"], 2)
        self.assertEqual(out["engine"], "deterministic-change-engine"); self.assertFalse(out["ai_executed"])
        self.assertIn("styles.css", out["changed_paths"])
        p = C.get_project(self.c, "tn_a", self.pid)
        self.assertIn("dark theme", p["files"]["styles.css"])
        self.assertEqual(len(C.list_versions(self.c, "tn_a", self.pid)), 2)
        # accent + button + title changes stack into new immutable versions
        out2 = C.converse(self.c, "tn_a", self.pid, "Make the primary colour green")
        self.assertTrue(out2["applied"]); self.assertEqual(out2["version"], 3)
        self.assertIn("#16a34a", C.get_project(self.c, "tn_a", self.pid)["files"]["styles.css"])
        out3 = C.converse(self.c, "tn_a", self.pid, "Add a footer")
        self.assertTrue(out3["applied"]); self.assertIn("Built with Ergynth", C.get_project(self.c, "tn_a", self.pid)["files"]["index.html"])
        out4 = C.converse(self.c, "tn_a", self.pid, "Change the title to Ops Hub")
        self.assertTrue(out4["applied"]); self.assertIn("<h1>Ops Hub</h1>", C.get_project(self.c, "tn_a", self.pid)["files"]["index.html"])
        # unsupported request is honest and does not create a version
        no = C.converse(self.c, "tn_a", self.pid, "Integrate a quantum telemetry backend magically")
        self.assertFalse(no["applied"]); self.assertIn("Supported deterministic directives", no["reason"])
        self.assertEqual(no["version"], 5)
        # progress blocks track dimensions with explicit denominators
        prog = C.progress(self.c, "tn_a", self.pid)
        self.assertGreater(prog["denominator"], 5)
        self.assertIn("implementation", prog["numerators"])
        tested = C.test_project(self.c, "tn_a", self.pid)
        self.assertTrue(tested["passed"])
        prog2 = C.progress(self.c, "tn_a", self.pid)
        self.assertGreater(prog2["numerators"]["tested"], 0)
        self.assertEqual(prog2["numerators"]["verified"], 0)  # deterministic tests != independent verification
        # restore original version creates new version, preserves history and invalidates tests
        restored = C.restore_version(self.c, "tn_a", self.pid, 1)
        self.assertEqual(restored["version"], 6)
        self.assertIn("dark theme", C.get_project(self.c, "tn_a", self.pid)["files"]["styles.css"] and "" or "dark theme")
        # actually version 1 styles should NOT contain dark patch
        self.assertNotIn("dark theme", C.get_project(self.c, "tn_a", self.pid)["files"]["styles.css"])
        self.assertEqual(len(C.list_versions(self.c, "tn_a", self.pid)), 6)
        prog3 = C.progress(self.c, "tn_a", self.pid)
        self.assertEqual(prog3["numerators"]["tested"], 0)
        # tenant isolation of conversation/versions
        with self.assertRaises(C.CreationError):
            C.list_versions(self.c, "tn_b", self.pid)
        with self.assertRaises(C.CreationError):
            C.restore_version(self.c, "tn_b", self.pid, 1)


class TestCreationV2API(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "c2api.db")); self.d.migrate()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.token = p["data"]["token"]
        self.call = lambda m, path, body=None: self.api.handle(m, "/api/v1" + path, body, self.token, "t")

    def tearDown(self):
        self._td.cleanup()

    def test_http_conversation_versions_restore_progress(self):
        st, out = self.call("POST", "/creation/projects", {"name": "API App", "idea": "Build a study planner application",
                                                          "idempotency_key": "api-1"})
        self.assertEqual(st, 201, out); pid = out["data"]["project_id"]
        st, msg = self.call("POST", f"/creation/projects/{pid}/conversation", {"message": "Make it dark mode"})
        self.assertEqual(st, 200, msg); self.assertTrue(msg["data"]["applied"])
        st, conv = self.call("GET", f"/creation/projects/{pid}/conversation")
        self.assertEqual(st, 200); self.assertGreaterEqual(len(conv["data"]), 3)
        st, vers = self.call("GET", f"/creation/projects/{pid}/versions")
        self.assertEqual(st, 200); self.assertEqual([v["version"] for v in vers["data"]], [1, 2])
        st, prog = self.call("GET", f"/creation/projects/{pid}/progress")
        self.assertEqual(st, 200); self.assertIn("percentages", prog["data"])
        st, rest = self.call("POST", f"/creation/projects/{pid}/restore", {"version": 1})
        self.assertEqual(st, 200, rest); self.assertEqual(rest["data"]["version"], 3)


if __name__ == "__main__":
    unittest.main()
