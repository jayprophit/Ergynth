"""Universal Creation Engine deterministic vertical slice tests."""
from __future__ import annotations

import base64
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, creation as C, db


class TestCreationEngine(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "creation.db"))
        self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A'), ('tn_b','B')"); self.c.commit()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.token = p["data"]["token"]; self.tenant = p["data"]["user"]["tenant_id"]

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_create_edit_test_export_and_idempotency(self):
        out = C.create_project(self.c, "tn_a", "Idea Notes", "Build a lightweight note taking web application",
                               idempotency_key="idea-1")
        self.assertFalse(out["duplicate"])
        self.assertEqual(out["provenance"]["generator"], "ergynth.creation.deterministic/1")
        self.assertFalse(out["provenance"]["ai_executed"])
        files = out["files"]
        for name in ("index.html", "styles.css", "app.js", "README.md", "requirements.json"):
            self.assertIn(name, files)
        self.assertIn('src="app.js"', files["index.html"])
        self.assertIn("note taking web application", files["index.html"])
        self.assertEqual(out["checkpoint"], 1)
        # idempotent retry
        dup = C.create_project(self.c, "tn_a", "Idea Notes", "Build a lightweight note taking web application",
                               idempotency_key="idea-1")
        self.assertTrue(dup["duplicate"]); self.assertEqual(dup["project_id"], out["project_id"])
        # editable files bump checkpoint and digest
        ed = C.update_file(self.c, "tn_a", out["project_id"], "styles.css", "body{background:#fff;color:#111}")
        self.assertEqual(ed["checkpoint"], 2); self.assertNotEqual(ed["digest"], out["digest"])
        # deterministic test pass
        tested = C.test_project(self.c, "tn_a", out["project_id"])
        self.assertTrue(tested["passed"]); self.assertTrue(tested["browser_executed"] is False)
        # zip export is valid and contains edited file
        ex = C.export_archive(self.c, "tn_a", out["project_id"])
        raw = base64.b64decode(ex["archive_base64"])
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            self.assertIn("index.html", zf.namelist())
            self.assertIn("background:#fff", zf.read("styles.css").decode())
        # cross-tenant isolation
        with self.assertRaises(C.CreationError):
            C.get_project(self.c, "tn_b", out["project_id"])
        with self.assertRaises(C.CreationError):
            C.create_project(self.c, "tn_a", "x", "short", idempotency_key="bad")

    def test_http_creation_and_escaping(self):
        call = lambda method, path, body=None: self.api.handle(method, "/api/v1" + path, body, self.token, "t")
        st, out = call("POST", "/creation/projects", {
            "name": "My <Idea>", "idea": "Create a <script>alert(1)</script> landing page for a bakery",
            "kind": "website", "idempotency_key": "http-1"})
        self.assertEqual(st, 201, out)
        pid = out["data"]["project_id"]
        self.assertNotIn("<script>alert(1)</script>", out["data"]["files"]["index.html"])
        self.assertIn("&lt;script&gt;", out["data"]["files"]["index.html"])
        st, got = call("GET", "/creation/projects/%s" % pid)
        self.assertEqual(st, 200); self.assertEqual(got["data"]["id"], pid)
        st, upd = call("POST", "/creation/projects/%s/files" % pid, {"path": "app.js", "content": "console.log('ok');"})
        self.assertEqual(st, 200, upd)
        st, test = call("POST", "/creation/projects/%s/test" % pid, {})
        self.assertEqual(st, 200, test); self.assertTrue(test["data"]["passed"])
        st, exp = call("GET", "/creation/projects/%s/export" % pid)
        self.assertEqual(st, 200); self.assertGreater(exp["data"]["bytes"], 100)


if __name__ == "__main__":
    unittest.main()
