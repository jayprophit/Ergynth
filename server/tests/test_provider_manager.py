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


    def test_opencode_go_genuine_probe_evidence_and_honest_failure(self):
        from server import providers
        with mock.patch.dict(os.environ, {"OPENCODE_GO_API_KEY": "secret-go-value",
                                          "POLSIA_LIVE_INFERENCE": "1"}, clear=False):
            prov = providers.build_provider("opencode_go", "iceman-contributor-free", "secret-go-value")
            req = prov.build_request([{"role": "user", "content": "hi"}], stream=False)
            self.assertEqual(req.url, "https://opencode.ai/inference/go/v1/chat/completions")
            self.assertIn("x-opencode-session", req.headers)
            self.assertEqual(req.headers["Authorization"], "Bearer secret-go-value")
            self.assertEqual(providers.billing_class(prov), "free_tier")
            self.assertFalse(providers.requires_payment(prov))
            sub = providers.build_provider("opencode_go", "gpt-5.6-luna", "secret-go-value")
            self.assertEqual(providers.billing_class(sub), "subscription")
            self.assertFalse(providers.requires_payment(sub))
            c2 = PM.add_connection(self.c, "tn_a", name="Go", kind="opencode_go",
                                   model="iceman-contributor-free", key_env="OPENCODE_GO_API_KEY")
            fake = {"text": "ERGYNTH_LIVE_OK", "usage": {"prompt_tokens": 10, "completion_tokens": 3,
                                                          "total_tokens": 13, "cost": 0},
                    "provenance": {"provider": "opencode-go", "model": "iceman-contributor-free",
                                   "simulated": False}}
            with mock.patch.object(providers, "infer", return_value=fake) as inf:
                out = PM.probe_connection(self.c, "tn_a", c2["id"])
            self.assertTrue(out["ok"]); self.assertTrue(out["genuine_inference"])
            self.assertEqual(out["status"], "INFERENCE_VERIFIED")
            self.assertNotIn("secret-go-value", json.dumps(out))
            listed = PM.list_connections(self.c, "tn_a")[0]
            self.assertEqual(listed["status"], "INFERENCE_VERIFIED")
            self.assertTrue(listed["authenticated"]); self.assertTrue(listed["inference_verified"])
            self.assertNotIn("secret-go-value", json.dumps(listed))
            with mock.patch.object(providers, "infer", side_effect=providers.ProviderError("HTTP 429 rate limit")):
                failed = PM.probe_connection(self.c, "tn_a", c2["id"])
            self.assertFalse(failed["ok"]); self.assertEqual(failed["status"], "RATE_LIMITED")
            self.assertFalse(failed["inference_verified"])
            with mock.patch.object(providers, "list_models", return_value={"provider": "opencode-go", "count": 2,
                    "models": [{"id": "iceman-contributor-free", "owned_by": ""}, {"id": "kimi-k3", "owned_by": ""}]}):
                md = PM.discover_models(self.c, "tn_a", c2["id"])
            self.assertTrue(md["ok"]); self.assertEqual(md["status"], "AVAILABLE"); self.assertEqual(md["count"], 2)
            with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "0"}, clear=False):
                # live provider.infer would refuse; a fresh connection has no verified flags yet
                c3 = PM.add_connection(self.c, "tn_a", name="Go2", kind="opencode_go",
                                       model="iceman-contributor-free", key_env="OPENCODE_GO_API_KEY")
                with mock.patch.object(providers, "infer", side_effect=providers.ProviderError("live inference is disabled")):
                    blocked = PM.probe_connection(self.c, "tn_a", c3["id"])
                self.assertFalse(blocked["ok"]); self.assertFalse(blocked["inference_verified"])


if __name__ == "__main__":
    unittest.main()
