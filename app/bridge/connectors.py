"""Optional, user-configured connectors for external services.

No connector is enabled by default. Keys are read ONLY from environment
variables. A missing key returns configured:false; nothing is ever gated.
This module performs generic, allowlisted HTTP calls to endpoints the person
supplies. It never stores credentials or reads them from the page.
"""
from __future__ import annotations

import json
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone

ACTION_RE = re.compile(r"^[a-z][a-z_]{1,29}$")
# Read/query actions. Anything else must be one of the mutating actions below
# and needs an explicit per-transaction confirm: true.
READ_ACTIONS = {"status", "list", "get", "quote", "balance", "history", "search", "fetch"}
CONFIRM_ACTIONS = {"order", "cancel", "send", "submit", "dispute", "refund",
                   "create", "update", "post", "message", "publish", "transfer"}
MAX_PAYLOAD_BYTES = 64_000

CONNECTORS = {
    "binance": ("cex", ["BINANCE_API_KEY", "BINANCE_API_SECRET"]),
    "kraken": ("cex", ["KRAKEN_API_KEY", "KRAKEN_API_SECRET"]),
    "coinbase": ("cex", ["COINBASE_API_KEY", "COINBASE_API_SECRET"]),
    "bybit": ("cex", ["BYBIT_API_KEY", "BYBIT_API_SECRET"]),
    "metamask": ("wallet", []), "walletconnect": ("wallet", []), "phantom": ("wallet", []),
    "uniswap": ("dex", []), "pancakeswap": ("dex", []),
    "amazon": ("marketplace", ["AMAZON_SELLER_TOKEN"]),
    "ebay": ("marketplace", ["EBAY_TOKEN"]),
    "etsy": ("marketplace", ["ETSY_TOKEN"]),
    "onbuy": ("marketplace", ["ONBUY_TOKEN"]),
    "kyc-provider": ("kyc", ["KYC_PROVIDER_URL", "KYC_PROVIDER_TOKEN"]),
    "legal-service": ("legal", ["LEGAL_SERVICE_URL", "LEGAL_SERVICE_TOKEN"]),
    "tax-service": ("legal", ["TAX_SERVICE_URL", "TAX_SERVICE_TOKEN"]),
    "telegram": ("messaging", ["TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]),
    "discord": ("messaging", ["DISCORD_WEBHOOK_URL"]),
    "slack": ("messaging", ["SLACK_WEBHOOK_URL"]),
}


def status(body: dict) -> dict:
    """Which connectors have their environment keys set. Names only, no values."""
    out = {}
    for cid, (group, keys) in CONNECTORS.items():
        if group in ("wallet", "dex"):
            # Wallets and DEXs are approved in the person's own wallet; the
            # bridge never holds those keys, so it is never "configured" here.
            out[cid] = {"group": group, "configured": False, "required": False,
                        "keys": [], "note": "approved in your own wallet; the bridge holds no keys"}
            continue
        out[cid] = {
            "group": group,
            "configured": bool(keys) and all(os.environ.get(k, "").strip() for k in keys),
            "required": False,
            "keys": [k for k in keys if not os.environ.get(k, "").strip()],
        }
    return {"ok": True, "output": "Connector status (keys are never returned).", "data": out}


def call(body: dict) -> dict:
    """Forward an allowlisted action to the person's own configured endpoint.

    The page supplies only `id`, `action` and a small payload. All URLs and
    credentials come from the environment. Sensitive actions need confirm.
    """
    cid = str(body.get("id", "")).strip()
    action = str(body.get("action", "")).strip().lower()
    if cid not in CONNECTORS:
        return {"ok": False, "output": "Unknown connector '" + cid + "'."}
    group, keys = CONNECTORS[cid]
    if group in ("wallet", "dex"):
        return {"ok": False, "configured": False,
                "output": "Wallet/DEX actions are approved in the person's own wallet; this bridge does not hold keys."}
    if not ACTION_RE.fullmatch(action) or action not in (READ_ACTIONS | CONFIRM_ACTIONS):
        return {"ok": False,
                "output": "Action must be one of: " + ", ".join(sorted(READ_ACTIONS | CONFIRM_ACTIONS)) + "."}
    if action in CONFIRM_ACTIONS and not body.get("confirm"):
        return {"ok": False, "gate": "connectorConfirm",
                "output": "This action needs explicit confirmation (confirm: true) for this transaction."}
    payload_in = body.get("payload", {})
    if payload_in is None:
        payload_in = {}
    if not isinstance(payload_in, (dict, list)):
        return {"ok": False, "output": "payload must be a JSON object or array."}
    if len(json.dumps(payload_in)) > MAX_PAYLOAD_BYTES:
        return {"ok": False, "output": "payload is too large (limit " + str(MAX_PAYLOAD_BYTES) + " bytes)."}
    missing = [k for k in keys if not os.environ.get(k, "").strip()]
    if missing:
        return {"ok": False, "configured": False,
                "output": "Not configured. Set " + ", ".join(missing) + " in the bridge environment. No feature is gated."}

    url_var = next((k for k in keys if k.endswith("_URL")), None)
    url = os.environ.get(url_var, "") if url_var else ""
    if not url:
        return {"ok": False, "configured": False,
                "output": "No endpoint URL configured for " + cid + ". No feature is gated."}
    payload = {
        "connector": cid, "action": action,
        "payload": payload_in,
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds")
    }
    headers = {"Content-Type": "application/json"}
    token = os.environ.get(cid.upper().replace("-", "_") + "_TOKEN", "")
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers)
        with urllib.request.urlopen(req, timeout=20) as r:
            return {"ok": True, "configured": True,
                    "output": "Request sent to your configured " + cid + " endpoint.",
                    "data": {"response": r.read().decode()[:400]}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Connector failed: " + type(exc).__name__ + ": " + str(exc)[:160]}
