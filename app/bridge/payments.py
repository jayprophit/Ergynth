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

import html
import json
import math
import os
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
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


def _pos_number(value, name: str, *, allow_zero: bool = False) -> tuple[float | None, str]:
    """Parse a finite number; reject text, NaN/Inf and out-of-range signs."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None, name + " must be a number."
    if not math.isfinite(number):
        return None, name + " must be a finite number."
    if number < 0 or (number == 0 and not allow_zero):
        return None, name + (" must be zero or greater." if allow_zero else " must be greater than zero.")
    if number > 1_000_000_000:
        return None, name + " is too large."
    return number, ""


def _currency(value) -> str:
    """Three-letter upper-case currency code, USD when anything else is given."""
    code = str(value or "").strip().upper()
    return code if re.fullmatch(r"[A-Z]{3}", code) else "USD"


def _side(value) -> tuple[str | None, str]:
    side = str(value or "buy").strip().lower()
    return (side, "") if side in ("buy", "sell") else (None, "Side must be 'buy' or 'sell'.")


def _symbol(value) -> tuple[str | None, str]:
    symbol = str(value or "").strip()
    if not symbol or not re.fullmatch(r"[A-Za-z0-9._/\-]{1,20}", symbol):
        return None, "A symbol like BTC-USD is required."
    return symbol, ""


def _write_json(name: str, payload: dict) -> Path:
    p = DIR / (name + ".json")
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return p


def _pdf(path: Path, title: str, lines: list[str]) -> bool:
    """Write a simple PDF with fpdf when it is installed. Never fatal.

    The JSON record and the HTML copy are always written; a missing optional
    dependency must not fail an invoice or receipt.
    """
    try:
        from fpdf import FPDF
    except Exception:  # noqa: BLE001 - optional dependency
        return False
    try:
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
        return True
    except Exception:  # noqa: BLE001
        return False


def _html_doc(title: str, body: str) -> str:
    """A small, escaped, dependency-free HTML document for records."""
    return ('<!doctype html><html lang="en"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            "<title>" + html.escape(title, quote=True) + "</title></head><body>"
            + body + "</body></html>\n")


def create_invoice(body: dict) -> dict:
    """Create a numbered invoice with JSON + HTML + PDF, no payment taken."""
    if not body.get("confirm"):
        return {"ok": False, "output": "Creating an invoice requires confirm: true."}
    mode = str(body.get("mode", "b2c")).lower()
    if mode not in MODES:
        return {"ok": False, "output": "Mode must be one of: " + ", ".join(sorted(MODES))}
    currency = _currency(body.get("currency", "USD"))
    items = body.get("items", [])
    if not isinstance(items, list) or not items:
        fallback, err = _pos_number(body.get("amount", 0), "amount", allow_zero=True)
        items = [{"description": str(body.get("description", "Service"))[:120],
                  "quantity": 1, "unit_price": fallback if fallback is not None else 0}]
    subtotal = 0.0
    clean = []
    for it in items[:50]:
        if not isinstance(it, dict):
            continue
        try:
            qty = int(it.get("quantity", 1) or 1)
        except (TypeError, ValueError):
            qty = 1
        if qty < 1 or qty > 1_000_000:
            return {"ok": False, "output": "Item quantity must be between 1 and 1,000,000."}
        price, err = _pos_number(it.get("unit_price", it.get("price", 0)), "unit_price", allow_zero=True)
        if price is None:
            return {"ok": False, "output": "Item unit_price is invalid: " + err}
        subtotal += qty * price
        clean.append({"description": str(it.get("description", "Item"))[:120],
                      "quantity": qty, "unit_price": price, "line_total": round(qty * price, 2)})
    if not clean:
        return {"ok": False, "output": "At least one valid item is required."}
    tax_in, tax_err = _pos_number(body.get("tax_rate", 0), "tax_rate", allow_zero=True)
    tax_rate = max(0.0, min(100.0, tax_in if tax_in is not None else 0.0))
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
    has_pdf = _pdf(pdf_path, "INVOICE " + inv["id"], lines)
    html_path = DIR / (inv["id"] + ".html")
    body_html = ("<h1>Invoice " + html.escape(inv["id"]) + "</h1><pre>"
                 + html.escape("\n".join(lines)) + "</pre>")
    html_path.write_text(_html_doc("Invoice " + inv["id"], body_html), encoding="utf-8")
    data = {"id": inv["id"], "total": total, "currency": currency,
            "json": str(json_path), "html": str(html_path)}
    if has_pdf:
        data["pdf"] = str(pdf_path)
    note = "" if has_pdf else " (PDF skipped: optional 'fpdf' package is not installed)"
    return {"ok": True, "output": "Invoice " + inv["id"] + " created." + note, "data": data}


def create_receipt(body: dict) -> dict:
    """Create a receipt for a recorded transaction or supplied details."""
    if not body.get("confirm"):
        return {"ok": False, "output": "Creating a receipt requires confirm: true."}
    rid = _id("RCP")
    amount_in, amount_err = _pos_number(body.get("amount", 0), "amount", allow_zero=True)
    if amount_in is None:
        return {"ok": False, "output": "Amount is invalid: " + amount_err}
    amount = round(amount_in, 2)
    currency = _currency(body.get("currency", "USD"))
    rec = {
        "id": rid, "type": "receipt", "invoice": str(body.get("invoice", "")),
        "transaction": str(body.get("transaction", "")),
        "payer": str(body.get("customer_email", ""))[:160],
        "amount": amount, "currency": currency,
        "provider": str(body.get("provider", "manual"))[:40],
        "mode": str(body.get("mode", "b2c"))[:10],
        "status": "paid", "created_at": _now()
    }
    json_path = _write_json(rid, rec)
    lines = ["Receipt: " + rid, "Date: " + rec["created_at"],
             "Invoice: " + rec["invoice"], "Transaction: " + rec["transaction"],
             "Payer: " + rec["payer"], "Provider: " + rec["provider"],
             "Amount: " + currency + " " + f"{amount:.2f}", "Status: PAID"]
    pdf_path = DIR / (rid + ".pdf")
    has_pdf = _pdf(pdf_path, "RECEIPT " + rid, lines)
    html_path = DIR / (rid + ".html")
    html_path.write_text(_html_doc("Receipt " + rid,
                                    "<h1>Receipt " + html.escape(rid) + "</h1><pre>"
                                    + html.escape("\n".join(lines)) + "</pre>"), encoding="utf-8")
    data = {"id": rid, "json": str(json_path), "html": str(html_path)}
    if has_pdf:
        data["pdf"] = str(pdf_path)
    return {"ok": True, "output": "Receipt " + rid + " created.", "data": data}


def crypto_payment(body: dict) -> dict:
    """Build a Web3 payment request (URI + QR + local record).

    Settlement is performed by the person's own wallet or BTCPay/Coinbase
    Commerce endpoint. This endpoint never claims a payment arrived unless a
    configured provider webhook confirms it.
    """
    if not body.get("confirm"):
        return {"ok": False, "output": "A crypto payment request requires confirm: true."}
    chain = str(body.get("chain", "bitcoin")).strip().lower()[:20]
    token = str(body.get("token", chain.upper())).strip().upper()[:20]
    if not re.fullmatch(r"[A-Z0-9._-]{1,20}", token):
        return {"ok": False, "output": "Token must be letters, digits, dot, dash or underscore."}
    amount_in, amount_err = _pos_number(body.get("amount", 0), "amount")
    if amount_in is None:
        return {"ok": False, "output": "Amount is invalid: " + amount_err}
    amount = round(amount_in, 8)
    env_key = "CRYPTO_" + token.replace("-", "_").upper() + "_ADDRESS"
    address = str(os.environ.get(env_key, body.get("address", ""))).strip()
    if not address:
        return {"ok": False, "configured": False,
                "output": "No wallet address for " + token + ". Set " + env_key +
                          " in the bridge environment. No feature is gated."}
    if chain == "bitcoin":
        uri = "bitcoin:" + address + "?amount=" + str(amount)
    elif chain in ("ethereum", "erc20"):
        try:
            wei = int(Decimal(str(amount)) * Decimal(10) ** 18)
        except InvalidOperation:
            return {"ok": False, "output": "Amount is not a valid decimal number."}
        uri = "ethereum:" + address + "?value=" + str(wei)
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
    body_html = ("<h1>Web3 payment request " + html.escape(pid) + "</h1><p>Pay "
                 + html.escape(str(amount)) + " " + html.escape(token) + " to <code>"
                 + html.escape(address) + "</code></p><pre>" + html.escape(uri) + "</pre>")
    html_path.write_text(_html_doc("Web3 payment request " + pid, body_html), encoding="utf-8")
    return {"ok": True, "output": "Web3 payment request " + pid + " created (awaiting settlement).",
            "data": {"id": pid, "uri": uri, "address": address, "amount": amount,
                     "token": token, "chain": chain, "qr": str(qr_path), "html": str(html_path)}}


def paper_trade(body: dict) -> dict:
    """Record a simulated trade locally. No exchange order, no keys needed."""
    symbol, sym_err = _symbol(body.get("symbol", ""))
    if symbol is None:
        return {"ok": False, "output": sym_err}
    side, side_err = _side(body.get("side", "buy"))
    if side is None:
        return {"ok": False, "output": side_err}
    amount, amt_err = _pos_number(body.get("amount", 0), "amount")
    if amount is None:
        return {"ok": False, "output": amt_err}
    price, prc_err = _pos_number(body.get("price", 0), "price", allow_zero=True)
    if price is None:
        return {"ok": False, "output": prc_err}
    trade = {
        "id": _id("PT"), "mode": "paper",
        "symbol": symbol, "side": side, "amount": amount, "price": price,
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
    symbol, sym_err = _symbol(body.get("symbol", ""))
    if symbol is None:
        return {"ok": False, "output": sym_err}
    side, side_err = _side(body.get("side", "buy"))
    if side is None:
        return {"ok": False, "output": side_err}
    amount, amt_err = _pos_number(body.get("amount", 0), "amount")
    if amount is None:
        return {"ok": False, "output": amt_err}
    price, prc_err = _pos_number(body.get("price", 0), "price", allow_zero=True)
    if price is None:
        return {"ok": False, "output": prc_err}
    payload = {
        "symbol": symbol, "side": side, "amount": amount, "price": price,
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
    currency = _currency(body.get("currency", "USD"))
    amount_in, amount_err = _pos_number(body.get("amount", 0), "amount")
    if amount_in is None:
        return {"ok": False, "output": "Amount is invalid: " + amount_err}
    amount = round(amount_in, 2)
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
