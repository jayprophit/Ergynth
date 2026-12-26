"""Offline checks for payments.py: validation, escaping and records.

No network is used: every path that would call Stripe, PayPal, a wallet
provider or a trading executor is stopped before the request is made.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import payments  # noqa: E402


class _TempDir(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dir = Path(self._td.name)
        self._old = payments.DIR
        payments.DIR = self.dir

    def tearDown(self):
        payments.DIR = self._old
        self._td.cleanup()


class TestHelpers(unittest.TestCase):
    def test_currency_is_three_upper_letters_or_usd(self):
        self.assertEqual(payments._currency("usd"), "USD")
        self.assertEqual(payments._currency("eur"), "EUR")
        for bad in ["US", "USDT", "", None, "U$D", "12A"]:
            with self.subTest(code=bad):
                self.assertEqual(payments._currency(bad), "USD")

    def test_positive_number_rejects_text_nan_inf_negative(self):
        for bad in ["abc", None, "", "-1", "0", float("nan"), float("inf"), "-inf", "1e12"]:
            with self.subTest(value=bad):
                value, err = payments._pos_number(bad, "amount")
                self.assertIsNone(value)
                self.assertIn("amount", err)
        self.assertEqual(payments._pos_number("12.5", "amount"), (12.5, ""))
        self.assertEqual(payments._pos_number("0", "price", allow_zero=True), (0.0, ""))

    def test_side_and_symbol_validation(self):
        self.assertEqual(payments._side("BUY"), ("buy", ""))
        self.assertEqual(payments._side("sell"), ("sell", ""))
        self.assertIsNone(payments._side("hodl")[0])
        self.assertEqual(payments._symbol("BTC-USD"), ("BTC-USD", ""))
        for bad in ["", "<script>", "a b", "x" * 21]:
            with self.subTest(symbol=bad):
                self.assertIsNone(payments._symbol(bad)[0])


class TestInvoice(_TempDir):
    def test_requires_confirm(self):
        self.assertFalse(payments.create_invoice({"amount": 10})["ok"])

    def test_refuses_negative_or_preposterous_lines(self):
        bad_price = payments.create_invoice({"confirm": True, "items": [
            {"description": "x", "quantity": 1, "unit_price": -5}]})
        self.assertFalse(bad_price["ok"])
        self.assertIn("unit_price", bad_price["output"])

        bad_qty = payments.create_invoice({"confirm": True, "items": [
            {"description": "x", "quantity": -2, "unit_price": 5}]})
        self.assertFalse(bad_qty["ok"])
        self.assertIn("quantity", bad_qty["output"])

    def test_valid_invoice_writes_json_and_html_and_totals(self):
        result = payments.create_invoice({
            "confirm": True, "currency": "gbp", "mode": "B2B", "tax_rate": 10,
            "customer_name": "<script>alert(1)</script>",
            "items": [
                {"description": "Design <b>sprint</b>", "quantity": 2, "unit_price": 150},
                {"description": "Hosting", "quantity": 1, "unit_price": 25.5},
            ],
        })
        self.assertTrue(result["ok"], result.get("output"))
        data = result["data"]
        self.assertEqual(data["currency"], "GBP")
        self.assertEqual(data["total"], 358.05)  # (300 + 25.5) * 1.10
        self.assertTrue(Path(data["json"]).is_file())
        self.assertTrue(Path(data["html"]).is_file())
        record = json.loads(Path(data["json"]).read_text(encoding="utf-8"))
        self.assertEqual(record["subtotal"], 325.5)
        self.assertEqual(record["tax"], 32.55)
        page = Path(data["html"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertNotIn("<b>sprint</b>", page)

    def test_empty_items_falls_back_to_amount(self):
        result = payments.create_invoice({"confirm": True, "amount": "42.5", "description": "Retainer"})
        self.assertTrue(result["ok"], result.get("output"))
        record = json.loads(Path(result["data"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(record["total"], 42.5)


class TestReceipt(_TempDir):
    def test_requires_confirm_and_valid_amount(self):
        self.assertFalse(payments.create_receipt({"amount": 5})["ok"])
        bad = payments.create_receipt({"confirm": True, "amount": "NaN"})
        self.assertFalse(bad["ok"])
        self.assertIn("Amount", bad["output"])

    def test_receipt_writes_files(self):
        result = payments.create_receipt({"confirm": True, "amount": "19.99",
                                          "customer_email": "payer@example.com",
                                          "invoice": "INV-1", "provider": "stripe"})
        self.assertTrue(result["ok"], result.get("output"))
        self.assertTrue(Path(result["data"]["json"]).is_file())
        self.assertTrue(Path(result["data"]["html"]).is_file())
        rec = json.loads(Path(result["data"]["json"]).read_text(encoding="utf-8"))
        self.assertEqual(rec["amount"], 19.99)
        self.assertEqual(rec["status"], "paid")


class TestCryptoPayment(_TempDir):
    def test_amount_must_be_positive_number(self):
        with mock.patch.dict(os.environ, {"CRYPTO_BTC_ADDRESS": "bc1qexample"}):
            self.assertFalse(payments.crypto_payment({"confirm": True, "amount": 0})["ok"])
            self.assertFalse(payments.crypto_payment({"confirm": True, "amount": "abc"})["ok"])
            self.assertFalse(payments.crypto_payment({"confirm": True, "amount": 1})["ok"])  # no confirm

    def test_missing_address_is_not_configured(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("CRYPTO_")}
        with mock.patch.dict(os.environ, env, clear=True):
            result = payments.crypto_payment({"confirm": True, "amount": 1, "token": "BTC", "chain": "bitcoin"})
        self.assertFalse(result["ok"])
        self.assertFalse(result.get("configured", True))

    def test_bitcoin_uri_and_escaping(self):
        address = "bc1q<script>alert(1)</script>"
        with mock.patch.dict(os.environ, {"CRYPTO_BTC_ADDRESS": address}):
            result = payments.crypto_payment({"confirm": True, "amount": 0.25,
                                              "token": "BTC", "chain": "bitcoin"})
        self.assertTrue(result["ok"], result.get("output"))
        self.assertEqual(result["data"]["uri"], "bitcoin:" + address + "?amount=0.25")
        page = Path(result["data"]["html"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)

    def test_ethereum_value_is_exact_wei(self):
        with mock.patch.dict(os.environ, {"CRYPTO_ETH_ADDRESS": "0xabc"}):
            result = payments.crypto_payment({"confirm": True, "amount": 0.1,
                                              "token": "ETH", "chain": "ethereum"})
        self.assertTrue(result["ok"], result.get("output"))
        self.assertEqual(result["data"]["uri"], "ethereum:0xabc?value=100000000000000000")

    def test_token_is_restricted_to_safe_characters(self):
        result = payments.crypto_payment({"confirm": True, "amount": 1, "token": "<bad>", "chain": "bitcoin"})
        self.assertFalse(result["ok"])


class TestTrading(_TempDir):
    def test_paper_trade_validation(self):
        self.assertFalse(payments.paper_trade({"symbol": "", "amount": 1})["ok"])
        self.assertFalse(payments.paper_trade({"symbol": "BTC-USD", "side": "hodl", "amount": 1})["ok"])
        self.assertFalse(payments.paper_trade({"symbol": "BTC-USD", "amount": -1})["ok"])
        self.assertFalse(payments.paper_trade({"symbol": "BTC-USD", "amount": 1, "price": "x"})["ok"])

    def test_paper_trade_records_a_simulated_trade(self):
        result = payments.paper_trade({"symbol": "eth-usd", "side": "Sell", "amount": 2, "price": 3000})
        self.assertTrue(result["ok"], result.get("output"))
        self.assertEqual(result["data"]["symbol"], "eth-usd")
        self.assertEqual(result["data"]["side"], "sell")
        self.assertEqual(result["data"]["status"], "simulated")
        self.assertTrue((self.dir / (result["data"]["id"] + ".json")).is_file())

    def test_live_order_gate_and_validation_happen_before_any_request(self):
        self.assertFalse(payments.live_order({"symbol": "BTC-USD", "amount": 1})["ok"])
        env = {"TRADING_WEBHOOK_URL": "http://127.0.0.1:9/should-not-be-called"}
        with mock.patch.dict(os.environ, env):
            bad = payments.live_order({"confirm": True, "symbol": "BTC-USD", "amount": -5})
            self.assertFalse(bad["ok"])
            self.assertIn("amount", bad["output"].lower())
            badly_named = payments.live_order({"confirm": True, "symbol": "<x>", "amount": 1})
            self.assertFalse(badly_named["ok"])
        clean_env = {k: v for k, v in os.environ.items() if k != "TRADING_WEBHOOK_URL"}
        with mock.patch.dict(os.environ, clean_env, clear=True):
            unset = payments.live_order({"confirm": True, "symbol": "BTC-USD", "amount": 1})
        self.assertFalse(unset["ok"])
        self.assertFalse(unset.get("configured", True))


class TestCardCheckout(unittest.TestCase):
    def test_requires_confirm(self):
        result = payments.card_checkout({"amount": 10})
        self.assertFalse(result["ok"])
        self.assertEqual(result.get("gate"), "paymentConfirm")

    def test_amount_is_validated_before_any_provider_call(self):
        env = {"STRIPE_SECRET_KEY": "sk_test_not-a-real-key"}
        with mock.patch.dict(os.environ, env):
            bad = payments.card_checkout({"confirm": True, "amount": "-10"})
            self.assertFalse(bad["ok"])
            self.assertIn("Amount", bad["output"])
            nan = payments.card_checkout({"confirm": True, "amount": "NaN"})
            self.assertFalse(nan["ok"])

    def test_missing_keys_is_not_configured_not_an_error(self):
        env = {k: v for k, v in os.environ.items() if k not in ("STRIPE_SECRET_KEY",)}
        with mock.patch.dict(os.environ, env, clear=True):
            stripe = payments.card_checkout({"confirm": True, "amount": 5, "provider": "stripe"})
            paypal = payments.card_checkout({"confirm": True, "amount": 5, "provider": "paypal"})
        self.assertFalse(stripe["ok"])
        self.assertFalse(stripe.get("configured", True))
        self.assertFalse(paypal["ok"])
        self.assertFalse(paypal.get("configured", True))

    def test_unknown_provider_refused(self):
        with mock.patch.dict(os.environ, {"STRIPE_SECRET_KEY": "sk_test_x"}):
            result = payments.card_checkout({"confirm": True, "amount": 5, "provider": "bitcoin"})
        self.assertFalse(result["ok"])
        self.assertIn("stripe or paypal", result["output"])


if __name__ == "__main__":
    unittest.main()
