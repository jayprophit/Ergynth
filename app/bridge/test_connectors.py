"""Offline checks for connectors.py and the browser eval gate.

No network and no browser: every case stops before an HTTP call or a
subprocess is started.
"""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import connectors  # noqa: E402
import server  # noqa: E402

CLEAN_ENV = {k: v for k, v in os.environ.items()
             if not k.startswith(("BINANCE_", "KRAKEN_", "COINBASE_", "BYBIT_", "AMAZON_",
                                  "EBAY_", "ETSY_", "ONBUY_", "KYC_PROVIDER_", "LEGAL_SERVICE_",
                                  "TAX_SERVICE_", "TELEGRAM_", "DISCORD_", "SLACK_"))}


class TestConnectorStatus(unittest.TestCase):
    def test_wallets_are_never_reported_as_configured(self):
        data = connectors.status({})["data"]
        for cid in ("metamask", "walletconnect", "phantom", "uniswap", "pancakeswap"):
            with self.subTest(connector=cid):
                self.assertFalse(data[cid]["configured"])
                self.assertIn("wallet", data[cid]["note"])

    def test_env_keys_flip_configured_and_are_never_echoed(self):
        env = dict(CLEAN_ENV, EBAY_TOKEN="secret-value-should-not-appear")
        with mock.patch.dict(os.environ, env, clear=True):
            result = connectors.status({})
        self.assertTrue(result["data"]["ebay"]["configured"])
        self.assertEqual(result["data"]["ebay"]["keys"], [])
        self.assertFalse(result["data"]["etsy"]["configured"])
        self.assertEqual(result["data"]["etsy"]["keys"], ["ETSY_TOKEN"])
        self.assertNotIn("secret-value-should-not-appear", str(result))


class TestConnectorCall(unittest.TestCase):
    def test_unknown_connector(self):
        result = connectors.call({"id": "not-a-connector", "action": "status"})
        self.assertFalse(result["ok"])
        self.assertIn("Unknown connector", result["output"])

    def test_wallet_groups_refused_before_anything_else(self):
        for cid in ("metamask", "uniswap"):
            with self.subTest(connector=cid):
                result = connectors.call({"id": cid, "action": "order", "confirm": True})
                self.assertFalse(result["ok"])
                self.assertFalse(result.get("configured", True))
                self.assertIn("own wallet", result["output"])

    def test_actions_are_allowlisted(self):
        for bad in ["drop_tables", "exec", "", "ORDER NOW", "order;rm", "a" * 40]:
            with self.subTest(action=bad):
                result = connectors.call({"id": "ebay", "action": bad, "confirm": True})
                self.assertFalse(result["ok"])
                self.assertIn("Action must be one of", result["output"])

    def test_mutating_actions_need_confirm(self):
        for action in ("order", "send", "submit", "dispute", "refund", "cancel",
                       "create", "update", "post", "message", "publish", "transfer"):
            with self.subTest(action=action):
                result = connectors.call({"id": "ebay", "action": action})
                self.assertFalse(result["ok"])
                self.assertEqual(result.get("gate"), "connectorConfirm")

    def test_read_actions_do_not_need_confirm_but_still_need_keys(self):
        with mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            result = connectors.call({"id": "ebay", "action": "list"})
        self.assertFalse(result["ok"])
        self.assertFalse(result.get("configured", True))
        self.assertNotIn("gate", result)

    def test_payload_must_be_json_and_bounded(self):
        with mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            scalar = connectors.call({"id": "ebay", "action": "list", "payload": "text"})
            huge = connectors.call({"id": "ebay", "action": "list",
                                    "payload": {"blob": "x" * (connectors.MAX_PAYLOAD_BYTES + 10)}})
        self.assertFalse(scalar["ok"])
        self.assertIn("object or array", scalar["output"])
        self.assertFalse(huge["ok"])
        self.assertIn("too large", huge["output"])

    def test_empty_payload_defaults_to_object(self):
        with mock.patch.dict(os.environ, CLEAN_ENV, clear=True):
            result = connectors.call({"id": "ebay", "action": "status", "payload": None})
        # stops at the missing-key check, i.e. payload validation passed
        self.assertFalse(result["ok"])
        self.assertFalse(result.get("configured", True))


class TestBrowserEvalGate(unittest.TestCase):
    def test_eval_and_execute_need_confirm_before_anything_runs(self):
        with mock.patch.object(server, "BROWSE_CLI", "/nonexistent/browse") as _:
            for tool in ("eval", "execute"):
                with self.subTest(tool=tool):
                    result = server.browser_action({"tool": tool, "args": ["1+1"]})
                    self.assertFalse(result["ok"])
                    self.assertEqual(result.get("gate"), "browserEvalConfirm")
                    self.assertIn("confirm", result["output"])

    def test_confirmed_eval_is_no_longer_gated(self):
        with mock.patch.object(server, "BROWSE_CLI", "/nonexistent/browse"):
            with mock.patch.object(server, "_playwright_action",
                                   return_value={"ok": False, "configured": False,
                                                 "output": "stub: no browser available"}) as stub:
                result = server.browser_action({"tool": "eval", "args": ["1+1"], "confirm": True})
        self.assertIsNone(result.get("gate"))
        stub.assert_called_once()
        self.assertEqual(result["output"], "stub: no browser available")

    def test_read_only_tools_are_not_gated(self):
        with mock.patch.object(server, "BROWSE_CLI", "/nonexistent/browse"):
            with mock.patch.object(server, "_playwright_action",
                                   return_value={"ok": False, "configured": False, "output": "stub"}):
                result = server.browser_action({"tool": "snapshot", "args": []})
        self.assertIsNone(result.get("gate"))

    def test_tool_allowlist_still_applies(self):
        with mock.patch.object(server, "BROWSE_CLI", "/nonexistent/browse"):
            result = server.browser_action({"tool": "shell", "args": ["ls"], "confirm": True})
        self.assertFalse(result["ok"])
        self.assertIn("allowlist", result["output"])

    def test_capability_route_carries_the_confirm_flag_through(self):
        with mock.patch.object(server, "BROWSE_CLI", "/nonexistent/browse"):
            gated = server.capability({"target": "browser", "payload": {"tool": "eval", "args": ["x"]}})
            self.assertEqual(gated.get("gate"), "browserEvalConfirm")


if __name__ == "__main__":
    unittest.main()
