"""Versioned capability manifests, health checks and circuit breaker tests."""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import integration as I


class TestEcosystemManifests(unittest.TestCase):
    def test_manifests_are_versioned_and_honest(self):
        m = I.capability_manifests()
        self.assertEqual(m["schema"], "ergynth.capabilities/1")
        ups = m["upstreams"]
        for name in ("genesis", "aetherius_one", "aetherius_os", "agent_bridge", "mat", "hive_federation"):
            self.assertIn(name, ups)
            self.assertIn("state", ups[name])
            self.assertIn("capabilities", ups[name])
        self.assertEqual(ups["aetherius_os"]["state"], "not-connected")
        self.assertEqual(ups["mat"]["state"], "not-connected")
        self.assertNotIn("live", {v["state"] for v in ups.values()})
        # mutating the returned copy does not change the source manifests
        m["upstreams"]["genesis"]["state"] = "live"
        self.assertNotEqual(I.capability_manifests()["upstreams"]["genesis"]["state"], "live")

    def test_health_check_and_circuit_breaker_open_half_open_close(self):
        now = [0.0]
        calls = {"n": 0}

        def transport(method, url, headers, body):
            calls["n"] += 1
            return 503, {"X-Upstream-Revision": I.PINS["genesis"]}, {"error": "down"}

        g = I.GenesisClient("http://127.0.0.1:9", transport=transport)
        g.breaker = I.CircuitBreaker(failure_threshold=2, recovery_seconds=10, clock=lambda: now[0])
        r1 = I.health_check(g)
        self.assertFalse(r1["ok"]); self.assertEqual(g.breaker.state(), "closed")
        r2 = I.health_check(g)
        self.assertEqual(g.breaker.state(), "open")
        # open circuit short-circuits without calling upstream
        before = calls["n"]
        r3 = I.health_check(g)
        self.assertEqual(r3["error"], "circuit_open")
        self.assertEqual(calls["n"], before)
        # after cooldown half-open allows a probe; a success closes the circuit
        now[0] = 11.0
        self.assertEqual(g.breaker.state(), "half-open")
        g.breaker.record_success()
        self.assertEqual(g.breaker.state(), "closed")

    def test_call_refuses_when_breaker_open(self):
        g = I.GenesisClient("http://127.0.0.1:9", transport=lambda *a: (200, {"X-Upstream-Revision": I.PINS["genesis"]}, {"ok": True}))
        g.breaker = I.CircuitBreaker(failure_threshold=1, recovery_seconds=100, clock=lambda: 0.0)
        g.breaker.record_failure()
        with self.assertRaises(I.UpstreamError) as cm:
            g.health()
        self.assertIn("circuit breaker open", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
