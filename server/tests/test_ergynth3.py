"""Review-3 fixes: F110 reservation enforced on execute/execute_stream, F111 consensus order, F112 billing class."""
from __future__ import annotations
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import providers, router


class TestReview3(unittest.TestCase):
    ENV = {"POLSIA_LIVE_INFERENCE": "1", "POLSIA_ALLOW_PAID": "1", "POLSIA_MAX_SPEND_USD": "5", "POLSIA_PRICE_PER_1K_USD": "0.01"}

    def test_f110_low_level_transports_require_reservation(self):
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        req = p.build_request([{"role": "user", "content": "hi"}], stream=True)
        with mock.patch.dict(os.environ, self.ENV), mock.patch("server.providers.preflight") as pf, \
             mock.patch("server.providers._pinned_open") as po:
            with self.assertRaises(providers.ProviderError) as cm:
                providers.execute(p, req)
            self.assertIn("POL-F110", str(cm.exception))
            with self.assertRaises(providers.ProviderError) as cm2:
                providers.execute_stream(p, req, lambda line: None)
            self.assertIn("POL-F110", str(cm2.exception))
            pf.assert_not_called(); po.assert_not_called()
        with mock.patch.dict(os.environ, {"POLSIA_LIVE_INFERENCE": "1"}), \
             mock.patch("server.providers.preflight") as pf2, \
             mock.patch("server.providers._pinned_open", side_effect=OSError("refused")):
            loc = providers.build_provider("ollama", "m")
            with self.assertRaises(providers.ProviderError):
                providers.execute(loc, loc.build_request([{"role": "user", "content": "x"}]))
            pf2.assert_called_once()         # local: passed the gate without a reservation scope

    def test_f111_consensus_reversed_order_first_empty(self):
        empty_first = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "" if k == "openai" else "valid answer here"})
        self.assertEqual(empty_first["empty_providers"], ["openai"])
        self.assertEqual(empty_first["chosen"], "valid answer here")
        self.assertFalse(empty_first["agreed"])
        full_first = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "valid answer here" if k == "openai" else ""})
        self.assertEqual(full_first["empty_providers"], ["anthropic"])
        self.assertEqual(full_first["chosen"], "valid answer here")
        both = router.run_consensus(["openai", "anthropic"], lambda k: {"text": "same words here"})
        self.assertTrue(both["agreed"])

    def test_f112_billing_is_independent_of_location(self):
        orfree = providers.OpenAICompatProvider("https://openrouter.ai/api/v1", "deepseek/deepseek-chat:free", "sk")
        self.assertEqual(providers.provenance(orfree)["kind"], "external")
        self.assertEqual(providers.billing_class(orfree), "free_tier")
        self.assertFalse(providers.requires_payment(orfree))
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_MAX_SPEND_USD": "0"}):
            self.assertTrue(providers.spend_allowed(orfree))
        paid = providers.OpenAICompatProvider("https://api.openai.com/v1", "gpt-x", "sk")
        self.assertEqual(providers.billing_class(paid), "paid")
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_MAX_SPEND_USD": "0"}):
            self.assertFalse(providers.spend_allowed(paid))
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER_BILLING": "subscription", "POLSIA_ALLOW_PAID": "0"}):
            self.assertEqual(providers.billing_class(paid), "subscription")
            self.assertFalse(providers.requires_payment(paid))
            self.assertTrue(providers.spend_allowed(paid))
        with mock.patch.dict(os.environ, {"POLSIA_PROVIDER_BILLING": "paid"}):
            self.assertEqual(providers.billing_class(orfree), "paid")
        self.assertEqual(providers.billing_class(providers.MockProvider()), "mock")
        self.assertEqual(providers.billing_class(providers.build_provider("ollama", "x")), "local")


if __name__ == "__main__":
    unittest.main()
