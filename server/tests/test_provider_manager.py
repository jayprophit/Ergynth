"""Secure provider connection manager tests: env references only, honest states."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, db, provider_manager as PM


class TestProviderManager(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "pm.db")); self.d.migrate()
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenants (id, name) VALUES ('tn_a','A')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_reference_only_configuration_honest_states_and_rotation(self):
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": ""}, clear=False):
            conn = PM.add_connection(self.c, "tn_a", name="OpenRouter free", kind="openrouter",
                                     model="free-model", key_env="OPENROUTER_API_KEY")
            self.assertEqual(conn["status"], "DISCONNECTED")
            self.assertFalse(conn["authenticated"]); self.assertFalse(conn["inference_verified"])
            self.assertNotIn("secret", json.dumps(conn).lower())
        with mock.patch.dict(os.environ, {"OPENROUTER_API_KEY": "super-secret-value"}, clear=False):
            test = PM.test_connection(self.c, "tn_a", conn["id"])
            self.assertEqual(test["status"], "CONFIGURED")
            self.assertFalse(test["authenticated"]); self.assertFalse(test["inference_verified"])
            self.assertNotIn("super-secret-value", json.dumps(test))
            specs = PM.resolve_specs(self.c, "tn_a")
            self.assertEqual(specs[0]["key_env"], "OPENROUTER_API_KEY")
            self.assertNotIn("super-secret-value", json.dumps(specs))
            rot = PM.rotate_reference(self.c, "tn_a", conn["id"], "ALT_OPENROUTER_KEY")
            self.assertEqual(rot["key_env"], "ALT_OPENROUTER_KEY")
            self.assertEqual(rot["status"], "DISCONNECTED")
        for bad in ({"key_env": "sk-raw-secret!"}, {"url": "http://example.com"}):
            kw = dict(name="bad", kind="openrouter", model="m", key_env="OPENROUTER_API_KEY")
            kw.update(bad)
            with self.assertRaises(PM.ProviderManagerError):
                PM.add_connection(self.c, "tn_a", **kw)
        with self.assertRaises(PM.ProviderManagerError):
            PM.add_connection(self.c, "tn_a", name="local", kind="ollama", model="m", local=True,
                              url="http://example.com")
        loc = PM.add_connection(self.c, "tn_a", name="Ollama", kind="ollama", model="llama3", local=True,
                                url="http://127.0.0.1:11434")
        self.assertEqual(loc["status"], "CONFIGURED")
        self.assertFalse(loc["inference_verified"])
        dis = PM.set_enabled(self.c, "tn_a", loc["id"], False)
        self.assertEqual(dis["status"], "DISABLED")
        rev = PM.revoke(self.c, "tn_a", conn["id"])
        self.assertEqual(rev["status"], "REVOKED")
        with self.assertRaises(PM.ProviderManagerError):
            PM.add_connection(self.c, "tn_a", name="OpenRouter free", kind="openrouter", model="m", key_env="K")

    def test_api_rejects_raw_secret_fields_and_lists_sanitized(self):
        api = api_mod.Api(self.d, auth_limit=1000)
        st, p = api.handle("POST", "/api/v1/auth/register",
                           {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = p["data"]["token"]
        st, e = api.handle("POST", "/api/v1/providers/connections",
                           {"name": "x", "kind": "openrouter", "model": "m", "key": "sk-raw"}, tok, "t")
        self.assertEqual(st, 422)
        st, ok = api.handle("POST", "/api/v1/providers/connections",
                            {"name": "OR", "kind": "openrouter", "model": "m", "key_env": "OPENROUTER_API_KEY"}, tok, "t")
        self.assertEqual(st, 201, ok); cid = ok["data"]["id"]
        st, lst = api.handle("GET", "/api/v1/providers/connections", token=tok, client="t")
        self.assertEqual(st, 200); self.assertEqual(lst["data"][0]["id"], cid)
        st, t = api.handle("POST", f"/api/v1/providers/connections/{cid}/test", {}, tok, "t")
        self.assertEqual(st, 200); self.assertFalse(t["data"]["inference_verified"])


if __name__ == "__main__":
    unittest.main()
