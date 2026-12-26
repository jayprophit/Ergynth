"""Local payment records, invoices, receipts and Web3 payment requests.

Free and self-contained: records and documents stay on the person's machine.
Real settlement uses the person's own provider keys / wallet addresses from
environment variables. Nothing here gates a feature, and every irreversible
step requires `confirm: true` on that specific transaction.

Providers:
  card  -> Stripe (STRIPE_SECRET_KEY) or PayPal (PAYPAL_CLIENT_ID/SECRET)
  crypto-> the person's own wallet address (CRYPTO_<CHAIN>_ADDRESS) or a
           self-hosted BTCPay/Coinbase Commerce URL (CRYPTO_PAYMENT_URL)
"""
from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

DIR = Path(os.environ.get("PFV1_PAYMENTS_DIR", str(Path(__file__).parent / "records")))
DIR.mkdir(parents=True, exist_ok=True)

MODES = {"b2c", "b2b", "a2a", "other"}
PROVIDERS = {"stripe", "paypal", "crypto", "invoice"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _id(prefix: str) -> str:
    return prefix + "-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(3).hex()


def _money(v) -> float:
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return 0.0


def _write_json(name: str, payload: dict) -> Path:
    p = DIR / (name + ".json")
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return p


def _pdf(path: Path, title: str, lines: list[str]) -> None:
    from fpdf import FPDF
    pdf = FPDF()
    pdf.add_page()
    width = pdf.w - 2 * pdf.l_margin
    pdf.set_font("Helvetica", "B", 16)
    pdf.multi_cell(width, 10, title.encode("latin-1", "replace").decode("latin-1"))
    pdf.set_font("Helvetica", size=11)
    for line in lines:
        safe = line.encode("latin-1", "replace").decode("latin-1") or " "
        pdf.multi_cell(width, 7, safe)
    pdf.output(str(path))


def create_invoice(body: dict) -> dict:
    """Create a numbered invoice with JSON + HTML + PDF, no payment taken."""
    if not body.get("confirm"):
        return {"ok": False, "output": "Creating an invoice requires confirm: true."}
    mode = str(body.get("mode", "b2c")).lower()
    if mode not in MODES:
        return {"ok": False, "output": "Mode must be one of: " + ", ".join(sorted(MODES))}
    currency = str(body.get("currency", "USD")).upper()[:3]
    items = body.get("items", [])
    if not isinstance(items, list) or not items:
        items = [{"description": str(body.get("description", "Service"))[:120],
                  "quantity": 1, "unit_price": _money(body.get("amount", 0))}]
    subtotal = 0.0
    clean = []
    for it in items[:50]:
        if not isinstance(it, dict):
            continue
        qty = int(it.get("quantity", 1) or 1)
        price = _money(it.get("unit_price", it.get("price", 0)))
        subtotal += qty * price
        clean.append({"description": str(it.get("description", "Item"))[:120],
                      "quantity": qty, "unit_price": price, "line_total": round(qty * price, 2)})
    tax_rate = max(0.0, min(100.0, _money(body.get("tax_rate", 0))))
    tax = round(subtotal * tax_rate / 100, 2)
    total = round(subtotal + tax, 2)
    inv = {
        "id": _id("INV"), "type": "invoice", "mode": mode, "currency": currency,
        "customer": {"name": str(body.get("customer_name", ""))[:120],
                     "email": str(body.get("customer_email", ""))[:160],
                     "company": str(body.get("customer_company", ""))[:120]},
        "seller": {"name": str(body.get("seller_name", "Polsia Free v1"))[:120],
                   "email": str(body.get("seller_email", ""))[:160]},
        "items": clean, "subtotal": round(subtotal, 2), "tax_rate": tax_rate,
        "tax": tax, "total": total, "notes": str(body.get("notes", ""))[:500],
        "status": "issued", "created_at": _now()
    }
    json_path = _write_json(inv["id"], inv)
    lines = [
        "Invoice: " + inv["id"], "Date: " + inv["created_at"],
        "Billing mode: " + mode.upper(), "Customer: " + (inv["customer"]["name"] or "-"),
        "Email: " + (inv["customer"]["email"] or "-"),
        "Company: " + (inv["customer"]["company"] or "-"), "",
    ]
    lines += [f"{i['quantity']} x {i['description']}  @ {currency} {i['unit_price']:.2f} = {i['line_total']:.2f}" for i in clean]
    lines += ["", f"Subtotal: {currency} {inv['subtotal']:.2f}",
              f"Tax ({tax_rate:.2f}%): {currency} {tax:.2f}", f"TOTAL: {currency} {total:.2f}",
              "", inv["notes"]]
    pdf_path = DIR / (inv["id"] + ".pdf")
    try:
        _pdf(pdf_path, "INVOICE " + inv["id"], lines)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "output": "Invoice record saved but PDF failed: " + str(exc)[:120]}
    html_path = DIR / (inv["id"] + ".html")
    html_path.write_text("<pre>" + "\n".join(lines).replace("&", "&amp;").replace("<", "&lt;") + "</pre>", encoding="utf-8")
    return {"ok": True, "output": "Invoice " + inv["id"] + " created.",
            "data": {"id": inv["id"], "total": total, "currency": currency,
                     "json": str(json_path), "pdf": str(pdf_path), "html": str(html_path)}}


def create_receipt(body: dict) -> dict:
    """Create a receipt for a recorded transaction or supplied details."""
    if not body.get("confirm"):
        return {"ok": False, "output": "Creating a receipt requires confirm: true."}
    rid = _id("RCP")
    amount = _money(body.get("amount", 0))
    currency = str(body.get("currency", "USD")).upper()[:3]
    rec = {
        "id": rid, "type": "receipt", "invoice": str(body.get("invoice", "")),
        "transaction": str(body.get("transaction", "")),
        "payer": str(body.get("customer_email", ""))[:160],
        "amount": amount, "currency": currency,
        "provider": str(body.get("provider", "manual"))[:40],
        "mode": str(body.get("mode", "b2c"))[:10],
        "status": "paid", "created_at": _now()
    }
    _write_json(rid, rec)
    pdf_path = DIR / (rid + ".pdf")
    _pdf(pdf_path, "RECEIPT " + rid, [
        "Receipt: " + rid, "Date: " + rec["created_at"],
        "Invoice: " + rec["invoice"], "Transaction: " + rec["transaction"],
        "Payer: " + rec["payer"], "Provider: " + rec["provider"],
        "Amount: " + currency + " " + f"{amount:.2f}", "Status: PAID"])
    return {"ok": True, "output": "Receipt " + rid + " created.",
            "data": {"id": rid, "pdf": str(pdf_path)}}


def crypto_payment(body: dict) -> dict:
    """Build a Web3 payment request (URI + QR + local record).

    Settlement is performed by the person's own wallet or BTCPay/Coinbase
    Commerce endpoint. This endpoint never claims a payment arrived unless a
    configured provider webhook confirms it.
    """
    if not body.get("confirm"):
        return {"ok": False, "output": "A crypto payment request requires confirm: true."}
    chain = str(body.get("chain", "bitcoin")).strip().lower()
    token = str(body.get("token", chain.upper())).strip().upper()
    try:
        amount = float(body.get("amount", 0))
    except (TypeError, ValueError):
        amount = 0.0
    if amount <= 0:
        return {"ok": False, "output": "Amount must be greater than zero."}
    env_key = "CRYPTO_" + token.replace("-", "_").upper() + "_ADDRESS"
    address = str(os.environ.get(env_key, body.get("address", ""))).strip()
    if not address:
        return {"ok": False, "configured": False,
                "output": "No wallet address for " + token + ". Set " + env_key +
                          " in the bridge environment. No feature is gated."}
    if chain == "bitcoin":
        uri = "bitcoin:" + address + "?amount=" + str(amount)
    elif chain in ("ethereum", "erc20"):
        uri = "ethereum:" + address + "?value=" + str(int(amount * 1e18))
    else:
        uri = token.lower() + ":" + address + "?amount=" + str(amount)
    pid = _id("WEB3")
    rec = {
        "id": pid, "type": "crypto-request", "chain": chain, "token": token,
        "address": address, "amount": amount, "uri": uri,
        "mode": str(body.get("mode", "b2c"))[:10],
        "customer": str(body.get("customer_email", ""))[:160],
        "status": "awaiting-payment", "created_at": _now(),
        "settlement": "Confirm with your own wallet/provider webhook"
    }
    _write_json(pid, rec)
    qr_path = DIR / (pid + "-qr.png")
    try:
        import qrcode
        qrcode.make(uri).save(qr_path)
    except Exception:  # noqa: BLE001
        qr_path = DIR / (pid + "-qr.txt")
        qr_path.write_text(uri, encoding="utf-8")
    html_path = DIR / (pid + ".html")
    html_path.write_text(
        "<h1>Web3 payment request " + pid + "</h1><p>Pay " + str(amount) + " " + token +
        " to <code>" + address + "</code></p><pre>" + uri + "</pre>", encoding="utf-8")
    return {"ok": True, "output": "Web3 payment request " + pid + " created (awaiting settlement).",
            "data": {"id": pid, "uri": uri, "address": address, "amount": amount,
                     "token": token, "chain": chain, "qr": str(qr_path), "html": str(html_path)}}


def paper_trade(body: dict) -> dict:
    """Record a simulated trade locally. No exchange order, no keys needed."""
    trade = {
        "id": _id("PT"), "mode": "paper",
        "symbol": str(body.get("symbol", ""))[:20],
        "side": str(body.get("side", "buy"))[:4],
        "amount": float(body.get("amount", 0) or 0),
        "price": float(body.get("price", 0) or 0),
        "strategy": str(body.get("strategy", "dca"))[:30],
        "status": "simulated", "created_at": _now()
    }
    _write_json(trade["id"], trade)
    return {"ok": True, "output": "Paper trade recorded (no exchange order).",
            "data": trade}


def live_order(body: dict) -> dict:
    """Forward a confirmed order to the person's own trading executor.

    Settlement is never performed by this bridge. Set TRADING_WEBHOOK_URL to
    your own executor endpoint; every call requires confirm: true.
    """
    if not body.get("confirm"):
        return {"ok": False, "gate": "tradingConfirm",
                "output": "A live order requires confirm: true for this transaction."}
    url = os.environ.get("TRADING_WEBHOOK_URL", "")
    if not url:
        return {"ok": False, "configured": False,
                "output": "No trading executor configured. Set TRADING_WEBHOOK_URL to your own "
                          "endpoint. Paper mode still works. Nothing is gated."}
    payload = {
        "symbol": str(body.get("symbol", ""))[:20],
        "side": str(body.get("side", "buy"))[:4],
        "amount": float(body.get("amount", 0) or 0),
        "price": float(body.get("price", 0) or 0),
        "strategy": str(body.get("strategy", "dca"))[:30],
        "exchange": str(body.get("exchange", "binance"))[:20],
        "confirmed": True, "at": _now()
    }
    try:
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return {"ok": True, "configured": True,
                    "output": "Order forwarded to your trading executor.",
                    "data": {"response": r.read().decode()[:400]}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Executor failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def card_checkout(body: dict) -> dict:
    """Stripe/PayPal checkout with the person's own keys; mode-aware."""
    if not body.get("confirm"):
        return {"ok": False, "configured": True, "gate": "paymentConfirm",
                "output": "A real checkout requires confirm: true."}
    provider = str(body.get("provider", "stripe")).lower()
    mode = str(body.get("mode", "b2c")).lower()
    currency = str(body.get("currency", "USD")).upper()[:3]
    amount = _money(body.get("amount", 0))
    if provider == "stripe":
        key = os.environ.get("STRIPE_SECRET_KEY", "")
        if not key:
            return {"ok": False, "configured": False,
                    "output": "Set STRIPE_SECRET_KEY in the bridge environment. Nothing is gated."}
        data = urllib.parse.urlencode({
            "mode": "payment",
            "line_items[0][price_data][currency]": currency.lower(),
            "line_items[0][price_data][unit_amount]": str(int(round(amount * 100))),
            "line_items[0][price_data][product_data][name]": str(body.get("description", "Polsia invoice"))[:120],
            "line_items[0][quantity]": "1",
            "success_url": str(body.get("success_url", "http://127.0.0.1:8787/ok")),
            "cancel_url": str(body.get("cancel_url", "http://127.0.0.1:8787/cancel")),
            "metadata[mode]": mode, "metadata[customer]": str(body.get("customer_email", ""))[:120]
        }).encode()
        req = urllib.request.Request("https://api.stripe.com/v1/checkout/sessions", data=data,
                                     headers={"Authorization": "Bearer " + key,
                                              "Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                result = json.loads(r.read().decode())
            return {"ok": True, "configured": True,
                    "output": "Stripe checkout created (" + mode + ").",
                    "data": {"url": result.get("url"), "id": result.get("id"), "provider": "stripe"}}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "configured": True,
                    "output": "Stripe failed: " + type(exc).__name__ + ": " + str(exc)[:160]}
    if provider == "paypal":
        cid = os.environ.get("PAYPAL_CLIENT_ID", "")
        secret = os.environ.get("PAYPAL_CLIENT_SECRET", "")
        if not (cid and secret):
            return {"ok": False, "configured": False,
                    "output": "Set PAYPAL_CLIENT_ID and PAYPAL_CLIENT_SECRET. Nothing is gated."}
        base = os.environ.get("PAYPAL_BASE", "https://api-m.sandbox.paypal.com")
        try:
            tok_req = urllib.request.Request(
                base + "/v1/oauth2/token",
                data=b"grant_type=client_credentials",
                headers={"Authorization": "Basic " + __import__("base64").b64encode((cid + ":" + secret).encode()).decode(),
                         "Content-Type": "application/x-www-form-urlencoded"})
            with urllib.request.urlopen(tok_req, timeout=20) as r:
                token = json.loads(r.read().decode()).get("access_token", "")
            order = {"intent": "CAPTURE",
                     "purchase_units": [{"amount": {"currency_code": currency, "value": f"{amount:.2f}"},
                                         "description": str(body.get("description", "Polsia invoice"))[:120]}]}
            order_req = urllib.request.Request(
                base + "/v2/checkout/orders", data=json.dumps(order).encode(),
                headers={"Authorization": "Bearer " + token, "Content-Type": "application/json",
                         "PayPal-Request-Id": _id("PPL")})
            with urllib.request.urlopen(order_req, timeout=20) as r:
                res = json.loads(r.read().decode())
            link = next((x["href"] for x in res.get("links", []) if x.get("rel") == "approve"), "")
            return {"ok": True, "configured": True, "output": "PayPal order created (" + mode + ").",
                    "data": {"url": link, "id": res.get("id"), "provider": "paypal"}}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "configured": True,
                    "output": "PayPal failed: " + type(exc).__name__ + ": " + str(exc)[:160]}
    return {"ok": False, "output": "Provider must be stripe or paypal. Use /api/payments/crypto for Web3."}
