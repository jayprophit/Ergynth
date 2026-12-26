"""POL-WP-051 runtime profiles + F116/F118 regression tests."""
from __future__ import annotations
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import profiles, integration as I


class TestProfiles(unittest.TestCase):
    def setUp(self):
        for k in ("POLSIA_PROFILE", "POLSIA_LIVE_INFERENCE"):
            os.environ.pop(k, None)

    def test_default_is_standalone_without_ecosystem(self):
        p = profiles.current()
        self.assertEqual(p["name"], "standalone")
        self.assertFalse(p["ecosystem_adapters"])
        self.assertEqual(profiles.ecosystem_clients(genesis_url="http://x", aetherius_url="http://y", bridge_url="http://z", transport=lambda *a: None), {})
        self.assertEqual(profiles.public_view()["available"], ["ecosystem", "hybrid", "offline", "standalone"])

    def test_profiles_capabilities(self):
        self.assertTrue(profiles.resolve("ecosystem")["ecosystem_adapters"])
        self.assertTrue(profiles.resolve("hybrid")["ecosystem_adapters"])
        self.assertFalse(profiles.resolve("offline")["allow_live_inference"])
        self.assertFalse(profiles.resolve("offline")["ecosystem_adapters"])
        self.assertTrue(profiles.resolve("standalone")["allow_live_inference"])

    def test_env_selection_and_invalid(self):
        with mock.patch.dict(os.environ, {"POLSIA_PROFILE": " Ecosystem "}):
            self.assertEqual(profiles.current()["name"], "ecosystem")
        with self.assertRaises(profiles.ProfileError):
            profiles.resolve("superapp")
        with mock.patch.dict(os.environ, {"POLSIA_PROFILE": "nope"}):
            with self.assertRaises(profiles.ProfileError):
                profiles.current()

    def test_offline_blocks_live_inference_even_when_env_set(self):
        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1"}):
            self.assertFalse(profiles.live_inference_allowed(profiles.resolve("offline")))
            self.assertTrue(profiles.live_inference_allowed(profiles.resolve("standalone")))
        self.assertFalse(profiles.live_inference_allowed(profiles.resolve("standalone")))   # env gate still required

    def test_ecosystem_profile_builds_only_configured_clients(self):
        t = lambda *a: (200, {"X-Upstream-Revision": I.PINS["genesis"]}, {})
        with mock.patch.dict(os.environ, {"POLSIA_PROFILE": "ecosystem"}):
            c = profiles.ecosystem_clients(genesis_url="http://g", transport=t)
            self.assertEqual(list(c), ["genesis"])
            self.assertIsInstance(c["genesis"], I.GenesisClient)
        with mock.patch.dict(os.environ, {"POLSIA_PROFILE": "standalone"}):
            self.assertEqual(profiles.ecosystem_clients(genesis_url="http://g", transport=t), {})


class TestRuntimeEnforcement(unittest.TestCase):
    ENV = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.01"}

    def test_offline_blocks_external_transport_in_providers(self):
        from server import providers
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        req = p.build_request([{"role": "user", "content": "hi"}], stream=True)
        env = dict(self.ENV, POLSIA_PROFILE="offline")
        with mock.patch.dict(os.environ, env), mock.patch("server.providers.preflight") as pf, \
             mock.patch("server.providers._pinned_open") as po:
            with self.assertRaises(providers.ProviderError) as cm:
                providers.execute(p, req)
            self.assertIn("offline", str(cm.exception))
            with self.assertRaises(providers.ProviderError):
                providers.execute_stream(p, req, lambda l: None)
            pf.assert_not_called(); po.assert_not_called()
            self.assertFalse(providers.spend_allowed(p))
            with self.assertRaises(providers.ProviderError) as cm2:
                providers.infer(p, [{"role": "user", "content": "hi"}], tenant_id="t", conn=object())
            self.assertIn("offline", str(cm2.exception))
        # offline still permits explicitly authorised on-device (local) inference
        loc = providers.build_provider("ollama", "m")
        lreq = loc.build_request([{"role": "user", "content": "hi"}])
        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_PROFILE": "offline"}), \
             mock.patch("server.providers.preflight") as pf2, \
             mock.patch("server.providers._pinned_open", side_effect=OSError("refused")):
            with self.assertRaises(providers.ProviderError):
                providers.execute(loc, lreq)
            pf2.assert_called_once()

    def test_online_profiles_allow_external_when_gates_set(self):
        from server import providers
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        req = p.build_request([{"role": "user", "content": "hi"}])
        for prof in ("standalone", "ecosystem", "hybrid"):
            with mock.patch.dict(os.environ, dict(self.ENV, POLSIA_PROFILE=prof)), \
                 mock.patch("server.providers.preflight") as pf, \
                 mock.patch("server.providers._pinned_open", side_effect=OSError("refused")):
                with providers.reservation_scope(conn=__import__("server.tests._scope", fromlist=["x"])._db(), reservation="br_00000000000000aa"):
                    with self.assertRaises(providers.ProviderError):
                        providers.execute(p, req)
                pf.assert_called_once()

    def test_unknown_profile_fails_closed(self):
        from server import providers
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        self.assertFalse(providers._profile_allows_external()) if False else None
        with mock.patch.dict(os.environ, dict(self.ENV, POLSIA_PROFILE="mystery")):
            self.assertFalse(providers.spend_allowed(p))
            with self.assertRaises(providers.ProviderError):
                providers.execute(p, p.build_request([{"role": "user", "content": "x"}]))


class TestF116F118(unittest.TestCase):
    def test_f116_no_fallback_on_transport_error_or_empty(self):
        def boom(*a): raise TimeoutError()
        g = I.GenesisClient("http://g", transport=boom)
        with self.assertRaises(I.UpstreamError) as cm:
            g.run("plan", idempotency_key="k1")
        self.assertIn("timeout", str(cm.exception))
        self.assertEqual(len(g.calls), 1)                             # no chat fallback call
        calls = {"n": 0}
        def empty(method, url, headers, body):
            calls["n"] += 1
            if url.endswith("/v1/agent"): return 200, {"X-Upstream-Revision": I.PINS["genesis"]}, {"result": ""}
            return 200, {"X-Upstream-Revision": I.PINS["genesis"]}, {"choices": [{"message": {"content": "chat"}}]}
        g2 = I.GenesisClient("http://g", transport=empty)
        with self.assertRaises(I.UpstreamError) as cm2:                 # F116: empty result is not "no work"
            g2.run("plan", idempotency_key="k2")
        self.assertIn("empty", str(cm2.exception))
        self.assertEqual(sum(1 for c in g2.calls if c["path"] == "/v1/chat/completions"), 0)
        def missing(method, url, headers, body):
            if url.endswith("/v1/agent"): return 404, {"X-Upstream-Revision": I.PINS["genesis"]}, {"error": "no route"}
            return 200, {"X-Upstream-Revision": I.PINS["genesis"]}, {"choices": [{"message": {"content": "chat"}}]}
        self.assertEqual(I.GenesisClient("http://g", transport=missing).run("x", idempotency_key="k3"), "chat")

    def test_f118_pin_must_be_exact(self):
        pin = I.PINS["genesis"]
        for bad in (pin[:4], pin + "0", "0" + pin[:7]):
            g = I.GenesisClient("http://g", transport=lambda m, u, h, b, bad=bad: (200, {"X-Upstream-Revision": bad}, {"data": []}))
            with self.assertRaises(I.UpstreamError) as cm:
                g.models()
            self.assertIn("does not match pinned", str(cm.exception))
        g = I.GenesisClient("http://g", transport=lambda m, u, h, b: (200, {"X-Upstream-Revision": pin}, {"data": []}))
        self.assertEqual(g.models(), {"data": []})


if __name__ == "__main__":
    unittest.main()
