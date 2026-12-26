"""Review-3 fixes: F110 reservation enforced on execute/execute_stream, F111 consensus order, F112 billing class."""
from __future__ import annotations
import os, sys, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import providers, router


class TestReview3(unittest.TestCase):
    def setUp(self):
        # isolate from ambient shell env so results are deterministic
        for k in ("POLSIA_ENTITLEMENTS", "POLSIA_PROVIDER_BILLING", "POLSIA_ALLOW_PAID", "POLSIA_MAX_SPEND_USD", "POLSIA_PRICE_PER_1K_USD"):
            os.environ.pop(k, None)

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

    def test_f112_f114_entitlements_are_provider_model_credential_scoped(self):
        orfree = providers.OpenAICompatProvider("https://openrouter.ai/api/v1", "deepseek/deepseek-chat:free", "sk")
        self.assertEqual(providers.provenance(orfree)["kind"], "external")
        self.assertEqual(providers.billing_class(orfree), "free_tier")
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_MAX_SPEND_USD": "0", "POLSIA_ENTITLEMENTS": ""}):
            self.assertTrue(providers.spend_allowed(orfree))
        paid = providers.OpenAICompatProvider("https://api.openai.com/v1", "gpt-x", "sk")
        self.assertEqual(providers.billing_class(paid), "paid")
        anthropic = providers.AnthropicProvider("https://api.anthropic.com", "claude-x", "sk-a")
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_MAX_SPEND_USD": "0", "POLSIA_ENTITLEMENTS": ""}):
            self.assertFalse(providers.spend_allowed(paid))
        # entitlement scoped to provider/model does NOT leak to another provider (F114)
        ent = '{"openai/gpt-x": "subscription"}'
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_ENTITLEMENTS": ent}):
            self.assertEqual(providers.billing_class(paid), "subscription")
            self.assertTrue(providers.spend_allowed(paid))
            self.assertEqual(providers.billing_class(anthropic), "paid")
            self.assertFalse(providers.spend_allowed(anthropic))
        # ... nor to a different model of the same provider
        other_model = providers.OpenAICompatProvider("https://api.openai.com/v1", "gpt-y", "sk")
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_ENTITLEMENTS": ent}):
            self.assertEqual(providers.billing_class(other_model), "paid")
        # credential-scoped: same provider/model with a different key is NOT covered
        cred = "sk-other-key"
        import hashlib
        fp = hashlib.sha256(b"sk").hexdigest()[:8]
        ent2 = '{"openai/gpt-x#' + fp + '": "subscription"}'
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_ENTITLEMENTS": ent2}):
            self.assertEqual(providers.billing_class(paid), "subscription")
            self.assertEqual(providers.billing_class(providers.OpenAICompatProvider("https://api.openai.com/v1", "gpt-x", cred)), "paid")
        # unknown/unrecognised billing class is never free
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_ENTITLEMENTS": '{"openai/gpt-x": "mystery"}'}):
            self.assertEqual(providers.billing_class(paid), "mystery")
            self.assertTrue(providers.requires_payment(paid))
            self.assertFalse(providers.spend_allowed(paid))
        # F120: provider-wide grants are NOT honoured (model must be named)
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_ENTITLEMENTS": '{"openai": "subscription", "openai-compatible": "subscription"}'}):
            self.assertEqual(providers.billing_class(paid), "paid")
            self.assertFalse(providers.spend_allowed(paid))
        # F120: ':free' suffix only trusted on OpenRouter hosts
        fake_free = providers.OpenAICompatProvider("https://api.example.com/v1", "model:free", "sk")
        self.assertEqual(providers.billing_class(fake_free), "paid")
        self.assertEqual(providers.billing_class(orfree), "free_tier")
        # the retired global override no longer affects unrelated providers
        with mock.patch.dict(os.environ, {"POLSIA_ALLOW_PAID": "0", "POLSIA_PROVIDER_BILLING": "subscription", "POLSIA_ENTITLEMENTS": ""}):
            self.assertEqual(providers.billing_class(anthropic), "paid")
        self.assertEqual(providers.billing_class(providers.MockProvider()), "mock")
        self.assertEqual(providers.billing_class(providers.build_provider("ollama", "x")), "local")

    def test_f115_scope_rejects_arbitrary_ids_and_validates_db_reservation(self):
        import tempfile
        from server import db, jobs
        p = providers.OpenAICompatProvider("https://api.example.com/v1", "m", "sk")
        req = p.build_request([{"role": "user", "content": "hi"}], stream=True)
        with mock.patch.dict(os.environ, self.ENV), mock.patch("server.providers.preflight") as pf, mock.patch("server.providers._pinned_open") as po:
            for bad in ("reserved", "anything", "", "br_deadbeefdeadbeef", "test-fixture-1"):
                with self.assertRaises(providers.ProviderError):
                    with providers.reservation_scope(bad):
                        providers.execute(p, req)
            pf.assert_not_called(); po.assert_not_called()
        td = tempfile.TemporaryDirectory()
        try:
            d = db.Database(os.path.join(td.name, "b.db")); d.migrate(); c = d.connect()
            c.execute("INSERT INTO tenants (id, name) VALUES ('t1','T')"); c.commit()
            with mock.patch.dict(os.environ, {"POLSIA_MAX_SPEND_USD": "5"}):
                rid = jobs.budget_reserve(c, "t1", 100, 0.1)
            fake = "br_0000000000000000"
            for bad in (fake, "", None):
                with self.assertRaises(providers.ProviderError):
                    with providers.reservation_scope(conn=c, reservation=bad):
                        pass
            with mock.patch("server.providers.preflight"), mock.patch("server.providers._pinned_open", side_effect=OSError("boom")):
                with providers.reservation_scope(conn=c, reservation=rid):
                    with self.assertRaises(providers.ProviderError):
                        providers.execute(p, req)          # scope valid → reached transport
                jobs.budget_settle(c, rid, 10, 0.0)
                with self.assertRaises(providers.ProviderError):
                    with providers.reservation_scope(conn=c, reservation=rid):   # settled reservation no longer active
                        pass
            c.close()
        finally:
            td.cleanup()


if __name__ == "__main__":
    unittest.main()
