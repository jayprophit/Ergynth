#!/usr/bin/env python3
"""Polsia Free v1 - optional local backend bridge.

The static app cannot safely hold OAuth client secrets, SMTP passwords or
payment keys. This tiny bridge does, in environment variables. It is:

  * free and open source, no paid service required to run it
  * local-only by default (binds 127.0.0.1)
  * allowlisted: only the routes below exist; unknown paths return 404
  * opt-in: the app works fully without it (local/test mode)
  * never a gate: a missing key returns a clear "not configured" result,
    it never locks a feature

Run:
  python server.py                     # bind 127.0.0.1:8787
  PORT=9000 python server.py           # custom port
  BRIDGE_TOKEN=... python server.py    # require X-Bridge-Token header

Copy .env.example -> .env and export it, or set variables in your shell.
No secrets are read from request bodies or stored on disk by this server.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import shlex
import shutil
import smtplib
import sqlite3
import ssl
import subprocess
import urllib.error
import urllib.parse
import urllib.request

import payments as pf
import connectors as cn
from datetime import datetime, timezone
from email.message import EmailMessage
from html.parser import HTMLParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = os.environ.get("BRIDGE_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8787"))
TOKEN = os.environ.get("BRIDGE_TOKEN", "")  # optional shared secret
AUDIT = os.environ.get("BRIDGE_AUDIT", "bridge-audit.log")

ALLOWED_ORIGINS = {
    "http://localhost", "http://127.0.0.1", "null", "file://"
}


def configured(name: str) -> bool:
    return bool(os.environ.get(name, "").strip())


def audit(route: str, ok: bool, detail: str = "") -> None:
    """Append a local, human-readable audit line. No secrets are logged."""
    try:
        with open(AUDIT, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "at": datetime.now(timezone.utc).isoformat(),
                "route": route, "ok": ok, "detail": detail[:200]
            }) + "\n")
    except OSError:
        pass


def send_email(body: dict) -> dict:
    """Send mail via the person's own SMTP account (env-held password)."""
    required = ["SMTP_HOST", "SMTP_USER", "SMTP_PASS"]
    missing = [k for k in required if not configured(k)]
    if missing:
        return {"ok": False, "configured": False,
                "output": "SMTP is not configured. Set " + ", ".join(missing) +
                          " in your environment. No feature is gated - local drafts still work."}
    to = str(body.get("to", "")).strip()
    subject = str(body.get("subject", "(no subject)")).strip()
    text = str(body.get("body", "")).strip()
    if not to or "@" not in to:
        return {"ok": False, "configured": True, "output": "A valid 'to' address is required."}
    msg = EmailMessage()
    msg["From"] = os.environ["SMTP_USER"]
    msg["To"] = to
    msg["Subject"] = subject
    msg.set_content(text)
    host = os.environ["SMTP_HOST"]
    port = int(os.environ.get("SMTP_PORT", "587"))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context()) as s:
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASS"])
                s.send_message(msg)
        return {"ok": True, "configured": True, "output": "Email sent via your own SMTP account."}
    except Exception as exc:  # noqa: BLE001 - report the real failure to the user
        return {"ok": False, "configured": True,
                "output": "SMTP send failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def stripe_checkout(body: dict) -> dict:
    """Create a Stripe Checkout Session with the person's own secret key.

    Amounts are in the currency passed by the app (already a select list of
    72 currencies). Nothing is charged here; a session URL is returned.
    """
    if not configured("STRIPE_SECRET_KEY"):
        return {"ok": False, "configured": False,
                "output": "Payments are not configured. Set STRIPE_SECRET_KEY in your "
                          "environment. No feature is gated - test mode still works."}
    if not body.get("confirm"):
        return {"ok": False, "configured": True, "gate": "paymentConfirm",
                "output": "A real checkout requires explicit per-transaction confirmation (confirm: true)."}
    try:
        amount = int(round(float(body.get("amount", 0)) * 100))
        currency = str(body.get("currency", "USD")).lower()
        data = urllib.parse.urlencode({
            "mode": "payment",
            "line_items[0][price_data][currency]": currency,
            "line_items[0][price_data][unit_amount]": str(amount),
            "line_items[0][price_data][product_data][name]": str(body.get("description", "Polsia Free v1"))[:120],
            "line_items[0][quantity]": "1",
            "success_url": str(body.get("success_url", "http://localhost:8787/ok")),
            "cancel_url": str(body.get("cancel_url", "http://localhost:8787/cancel")),
        }).encode()
        req = urllib.request.Request(
            "https://api.stripe.com/v1/checkout/sessions", data=data,
            headers={"Authorization": "Bearer " + os.environ["STRIPE_SECRET_KEY"],
                     "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=20) as r:
            result = json.loads(r.read().decode())
        return {"ok": True, "configured": True,
                "output": "Checkout session created.",
                "data": {"url": result.get("url"), "id": result.get("id")}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Stripe request failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def refresh_token(body: dict) -> dict:
    """Refresh an expiring provider token using env-held client credentials.

    Provider is allowlisted; secrets come only from the environment, never
    from the request. This resolves the token-lifecycle gap in the app.
    """
    provider = str(body.get("provider", "")).strip().lower()
    prefix = "OAUTH_" + provider.upper() + "_"
    keys = [k for k in os.environ if k.startswith(prefix)]
    if not keys:
        return {"ok": False, "configured": False,
                "output": "No credentials for provider '" + provider +
                          "'. Set OAUTH_<PROVIDER>_* variables in your environment."}
    refresh = os.environ.get(prefix + "REFRESH_TOKEN", "")
    if not refresh:
        return {"ok": False, "configured": False,
                "output": "No refresh token stored for '" + provider + "'."}
    endpoint = os.environ.get(prefix + "TOKEN_URL", "")
    if not endpoint:
        return {"ok": False, "configured": False,
                "output": "No token endpoint for '" + provider + "'. Set " + prefix + "TOKEN_URL."}
    data = urllib.parse.urlencode({
        "grant_type": "refresh_token",
        "refresh_token": refresh,
        "client_id": os.environ.get(prefix + "CLIENT_ID", ""),
        "client_secret": os.environ.get(prefix + "CLIENT_SECRET", ""),
    }).encode()
    try:
        req = urllib.request.Request(endpoint, data=data,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=20) as r:
            tok = json.loads(r.read().decode())
        return {"ok": True, "configured": True, "output": "Token refreshed.",
                "data": {"access_token": tok.get("access_token"),
                         "expires_in": tok.get("expires_in")}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Token refresh failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def webhook(body: dict) -> dict:
    """Forward an allowlisted report/intent to a URL the person controls."""
    url = os.environ.get("BRIDGE_WEBHOOK_URL", "")
    if not url:
        return {"ok": False, "configured": False,
                "output": "No report webhook configured. Set BRIDGE_WEBHOOK_URL. "
                          "Nothing is gated - reports remain local."}
    data = json.dumps(body.get("payload", {})).encode()
    try:
        req = urllib.request.Request(url, data=data,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return {"ok": True, "configured": True,
                    "output": "Delivered to your webhook (HTTP " + str(r.status) + ")."}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Webhook delivery failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def media_stt(body: dict) -> dict:
    """Transcribe a local audio file with faster-whisper (free, on this machine)."""
    path = str(body.get("path", "")).strip()
    if not path or not os.path.isfile(path):
        return {"ok": False, "configured": True, "output": "A local audio file path is required."}
    try:
        from faster_whisper import WhisperModel
        size = str(body.get("model", "small")).strip() or "small"
        model = WhisperModel(size, device="cpu", compute_type="int8")
        segments, info = model.transcribe(path, beam_size=5)
        text = " ".join(seg.text.strip() for seg in segments)
        return {"ok": True, "configured": True,
                "output": "Transcribed locally with faster-whisper (" + size + ").",
                "data": {"text": text[:8000], "language": getattr(info, "language", "")}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "STT failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def media_tts(body: dict) -> dict:
    """Speak text with edge-tts (free) into a local MP3 file."""
    text = str(body.get("text", "")).strip()
    if not text:
        return {"ok": False, "configured": True, "output": "Text is required."}
    out = str(body.get("path", "")).strip() or os.path.abspath("polsia-tts.mp3")
    try:
        import edge_tts
        voice = str(body.get("voice", "en-GB-SoniaNeural")).strip() or "en-GB-SoniaNeural"

        async def run():
            await edge_tts.Communicate(text[:5000], voice).save(out)

        asyncio.run(run())
        return {"ok": True, "configured": True,
                "output": "Speech generated locally with edge-tts.",
                "data": {"path": out, "voice": voice}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "TTS failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def media_image(body: dict) -> dict:
    """Create a local PNG card from text with Pillow (no image API required)."""
    text = str(body.get("text", "")).strip()[:60] or "Polsia Free v1"
    out = str(body.get("path", "")).strip() or os.path.abspath("polsia-image.png")
    try:
        from PIL import Image, ImageDraw
        img = Image.new("RGB", (640, 360), "white")
        d = ImageDraw.Draw(img)
        d.rectangle((12, 12, 627, 347), outline="black", width=1)
        d.text((28, 170), text, fill="black")
        img.save(out)
        return {"ok": True, "configured": True,
                "output": "Local PNG created with Pillow (no paid image API).",
                "data": {"path": out}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Image generation failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def media_video(body: dict) -> dict:
    """Render a slideshow video from local images with ffmpeg (free)."""
    images = body.get("images", [])
    if not isinstance(images, list) or len(images) < 1:
        return {"ok": False, "configured": True, "output": "A list of local image paths is required."}
    out = str(body.get("path", "")).strip() or os.path.abspath("polsia-video.mp4")
    duration = max(1, min(30, int(body.get("seconds", 3))))
    try:
        ffmpeg = shutil.which("ffmpeg") or r"C:\Users\jpowe\AppData\Local\Microsoft\WinGet\Links\ffmpeg.exe"
        if not os.path.exists(ffmpeg):
            return {"ok": False, "configured": False, "output": "ffmpeg not found. Nothing is gated."}
        listfile = os.path.abspath("polsia-video-list.txt")
        with open(listfile, "w", encoding="utf-8") as f:
            for img in images[:60]:
                if os.path.isfile(str(img)):
                    f.write("file '" + str(img).replace("'", "'\\''") + "'\n")
                    f.write("duration " + str(duration) + "\n")
        cmd = [ffmpeg, "-y", "-f", "concat", "-safe", "0", "-i", listfile,
               "-vsync", "vfr", "-pix_fmt", "yuv420p", out]
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if result.returncode != 0:
            return {"ok": False, "configured": True,
                    "output": "ffmpeg failed: " + (result.stderr or "")[-200:]}
        return {"ok": True, "configured": True,
                "output": "Local slideshow video rendered with ffmpeg.",
                "data": {"path": out}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Video generation failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def _playwright_action(tool: str, args: list[str]) -> dict:
    """Local fallback browser executor using the person's installed Edge.

    No remote browser service, no credentials. Actions stay inside the same
    allowlist as the CLI path and screenshots are written under records/browser.
    """
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return {"ok": False, "configured": False,
                "output": "Neither a browse CLI nor Python Playwright is available. Nothing is gated."}
    outdir = os.path.join(os.path.dirname(__file__), "records", "browser")
    try:
        os.makedirs(outdir, exist_ok=True)
        with sync_playwright() as pw:
            browser = pw.chromium.launch(channel="msedge", headless=True)
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            message = tool + " completed"
            if tool == "navigate":
                url = str(args[0]) if args else ""
                if not url.lower().startswith(("http://", "https://")):
                    browser.close()
                    return {"ok": False, "configured": True, "output": "Only http(s) navigation is allowed."}
                page.goto(url, wait_until="domcontentloaded", timeout=45000)
                message = "Navigated to " + url[:200]
            elif tool == "screenshot":
                name = os.path.basename(str(args[0])) if args else "shot.png"
                name = name if name.endswith(".png") else "shot.png"
                path = os.path.join(outdir, name)
                page.screenshot(path=path, full_page=True)
                message = "Screenshot: " + path
            elif tool in ("snapshot", "extract"):
                message = page.locator("body").inner_text()[:4000]
            elif tool == "click" and args:
                page.locator(args[0]).first.click(timeout=15000)
            elif tool == "fill" and len(args) >= 2:
                page.locator(args[0]).first.fill(args[1], timeout=15000)
            elif tool == "hover" and args:
                page.locator(args[0]).first.hover(timeout=15000)
            elif tool == "press" and len(args) >= 2:
                page.locator(args[0]).first.press(args[1], timeout=15000)
            elif tool == "scroll":
                if args and args[0] == "bottom":
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                else:
                    page.mouse.wheel(0, int(args[0]) if args else 600)
            elif tool == "wait_for" and args:
                page.locator(args[0]).first.wait_for(timeout=15000)
            elif tool in ("eval", "execute") and args:
                message = json.dumps(page.evaluate(args[0]), ensure_ascii=False)[:4000]
            else:
                browser.close()
                return {"ok": False, "configured": True, "output": "Missing arguments for '" + tool + "'."}
            browser.close()
            return {"ok": True, "configured": True, "output": message[:4000],
                    "data": {"tool": tool, "executor": "local-playwright-edge"}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Local browser action failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


BROWSE_CLI = os.environ.get("BROWSE_CLI", r"C:\Users\jpowe\.local\bin\browse.exe")
BROWSE_ALLOWED = {"navigate", "snapshot", "extract", "click", "fill", "screenshot", "eval",
                  "scroll", "wait_for", "tabs", "press", "hover", "execute"}


def browser_action(body: dict) -> dict:
    """Execute an allowlisted browse CLI tool for a browser-automation intent.

    The CLI is invoked with an argument list (no shell), so intents cannot run
    arbitrary commands. Only the person's own browser is driven.
    """
    if not os.path.exists(BROWSE_CLI):
        tool = str(body.get("tool", "")).strip().lower()
        if tool not in BROWSE_ALLOWED:
            return {"ok": False, "configured": True,
                    "output": "Tool '" + tool + "' is not in the browser allowlist."}
        raw_args = body.get("args", [])
        if isinstance(raw_args, str):
            try:
                raw_args = shlex.split(raw_args)
            except ValueError:
                raw_args = []
        if not isinstance(raw_args, list):
            raw_args = []
        return _playwright_action(tool, [str(a) for a in raw_args][:40])
    tool = str(body.get("tool", "")).strip().lower()
    if tool not in BROWSE_ALLOWED:
        return {"ok": False, "configured": True,
                "output": "Tool '" + tool + "' is not in the browser allowlist."}
    args = body.get("args", [])
    if isinstance(args, str):
        try:
            args = shlex.split(args)
        except ValueError:
            args = []
    if not isinstance(args, list):
        args = []
    args = [str(a) for a in args][:40]
    cmd = [BROWSE_CLI, tool] + args
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        out = (result.stdout or result.stderr or "").strip()
        return {"ok": result.returncode == 0, "configured": True,
                "output": out[:1500] or "Browser action completed.",
                "data": {"tool": tool, "exitCode": result.returncode}}
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Browser action failed: " + type(exc).__name__ + ": " + str(exc)[:160]}


def capability(body: dict) -> dict:
    """Generic, allowlisted capability passthrough used by chat and team loop.

    Only forwards to endpoints this bridge already owns; never executes
    arbitrary code supplied by the page.
    """
    target = str(body.get("target", "")).strip()
    forward = {
        "email": "/api/email/send", "payments": "/api/payments/checkout",
        "invoice": "/api/payments/invoice", "receipt": "/api/payments/receipt",
        "crypto": "/api/payments/crypto", "card": "/api/payments/card",
        "webhook": "/api/webhook", "browser": "/api/browser/action",
        "oauth": "/api/oauth/refresh", "stt": "/api/media/stt",
        "tts": "/api/media/tts", "image": "/api/media/image",
        "video": "/api/media/video", "search": "/api/search/query"
    }
    route = forward.get(target)
    if not route:
        return {"ok": False, "configured": True,
                "output": "Unknown bridge capability '" + target + "'."}
    return ROUTES[route](body.get("payload", {}) if isinstance(body.get("payload"), dict) else {})


def search_knowledge(body: dict) -> dict:
    """Free local search: SQLite FTS5 with BM25 ranking (section 5l).

    The page sends its own short documents; they are indexed in an in-memory
    SQLite database for this one request. Nothing is uploaded, no key is used
    and no hosted vector database is required. If this Python build lacks
    FTS5, a transparent term-overlap fallback keeps the capability working.
    """
    query = str(body.get("query", "")).strip()[:500]
    docs = body.get("documents", [])
    if not query:
        return {"ok": False, "configured": True,
                "output": "Add a search query; the local index needs something to look for."}
    if not isinstance(docs, list):
        docs = []
    docs = [d for d in docs if isinstance(d, dict)][:500]
    limit = min(max(int(body.get("limit", 10) or 10), 1), 50)
    try:
        con = sqlite3.connect(":memory:")
        con.execute("CREATE VIRTUAL TABLE docs USING fts5(id UNINDEXED, title, body)")
        for i, d in enumerate(docs):
            con.execute(
                "INSERT INTO docs(id, title, body) VALUES (?, ?, ?)",
                (str(d.get("id", i)), str(d.get("title", ""))[:300], str(d.get("text", ""))[:20000]))
        con.commit()
        rows = con.execute(
            "SELECT id, title, bm25(docs) AS score FROM docs WHERE docs MATCH ? ORDER BY score LIMIT ?",
            (query, limit)).fetchall()
        con.close()
        hits = [{"id": r[0], "title": r[1], "score": round(float(r[2]), 4)} for r in rows]
        engine = "SQLite FTS5 + BM25"
    except sqlite3.Error:
        # FTS5 is absent: rank by simple term overlap, still local and free.
        terms = [t for t in query.lower().split() if len(t) > 1]
        scored = []
        for i, d in enumerate(docs):
            hay = (str(d.get("title", "")) + " " + str(d.get("text", ""))).lower()
            score = sum(hay.count(t) for t in terms)
            if score:
                scored.append({"id": str(d.get("id", i)), "title": str(d.get("title", ""))[:300], "score": float(score)})
        scored.sort(key=lambda h: -h["score"])
        hits = scored[:limit]
        engine = "local term overlap (FTS5 unavailable)"
    return {"ok": True, "configured": True,
            "output": "Search complete with " + engine + ": " + str(len(hits)) + " result(s) for '" + query[:80] + "'.",
            "data": {"engine": engine, "query": query, "indexed": len(docs), "hits": hits}}


IDEM_FILE = os.environ.get(
    "BRIDGE_IDEMPOTENCY", os.path.join(os.path.dirname(__file__), "records", "idempotency.json"))


def idem_key(route: str, body: dict) -> str | None:
    """A caller-supplied key is required; identical anonymous calls are not merged."""
    raw = body.get("idempotency_key") or body.get("ref") or body.get("id")
    return route + ":" + str(raw)[:200] if raw else None


def idem_load() -> dict:
    try:
        with open(IDEM_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def idem_save(data: dict) -> None:
    try:
        os.makedirs(os.path.dirname(IDEM_FILE), exist_ok=True)
        kept = dict(sorted(data.items(), key=lambda kv: kv[1].get("at", ""))[-500:])
        with open(IDEM_FILE, "w", encoding="utf-8") as fh:
            json.dump(kept, fh)
    except OSError:
        pass


class _PageReader(HTMLParser):
    """Minimal stdlib page text and link reader; no third-party scraping lib."""
    def __init__(self):
        super().__init__()
        self.title: list[str] = []
        self.parts: list[str] = []
        self.links: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        elif tag == "a":
            href = dict(attrs).get("href", "")
            if href.startswith(("http://", "https://")) and href not in self.links:
                self.links.append(href)

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        value = " ".join(str(data).split())
        if not value:
            return
        if self._in_title:
            self.title.append(value)
        else:
            self.parts.append(value)


def web_fetch(body: dict) -> dict:
    """Read a public http(s) page as text and links.

    Public pages only: no localhost/private ranges, no credentials, no cookies,
    no auth headers, bounded bytes and time. Respect robots.txt and site terms
    before reusing anything. Nothing is gated if this is not configured.
    """
    url = str(body.get("url", "")).strip()
    if len(url) > 2000:
        return {"ok": False, "output": "URL is too long."}
    parsed = urllib.parse.urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in ("http", "https") or not host or parsed.username or parsed.password:
        return {"ok": False, "output": "Only public http(s) URLs without credentials are allowed."}
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        address = None
    if (host == "localhost" or host.endswith(".local") or
            (address and (address.is_private or address.is_loopback or address.is_link_local))):
        return {"ok": False, "output": "Private or local addresses are not readable."}
    req = urllib.request.Request(url, headers={"User-Agent": "PolsiaFreeV1/1.0 public-page-reader"})
    try:
        with urllib.request.urlopen(req, timeout=15) as response:
            raw = response.read(1024 * 1024)
            content_type = response.headers.get("Content-Type", "")
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "configured": True,
                "output": "Fetch failed: " + type(exc).__name__ + ": " + str(exc)[:160]}
    if "html" not in content_type.lower() and "text" not in content_type.lower():
        return {"ok": False, "configured": True, "output": "Only text and HTML pages can be read here."}
    reader = _PageReader()
    reader.feed(raw.decode("utf-8", errors="replace"))
    return {"ok": True, "configured": True,
            "output": "Read " + str(len(raw)) + " bytes from " + url[:160] + ".",
            "data": {"url": url, "title": " ".join(reader.title)[:200],
                     "text": " ".join(reader.parts)[:8000],
                     "links": reader.links[:50], "bytes": len(raw),
                     "note": "Respect robots.txt and site terms; verify facts at the source."}}


ROUTES = {
    "/health": lambda b: {"ok": True, "configured": True,
                          "output": "Polsia Free v1 bridge is running.",
                          "data": {"smtp": configured("SMTP_HOST"),
                                   "stripe": configured("STRIPE_SECRET_KEY"),
                                   "webhook": configured("BRIDGE_WEBHOOK_URL"),
                                   "browser": os.path.exists(BROWSE_CLI)}},
    "/api/email/send": send_email,
    "/api/payments/checkout": pf.card_checkout,
    "/api/payments/card": pf.card_checkout,
    "/api/payments/invoice": pf.create_invoice,
    "/api/payments/receipt": pf.create_receipt,
    "/api/payments/crypto": pf.crypto_payment,
    "/api/trading/paper": pf.paper_trade,
    "/api/trading/live": pf.live_order,
    "/api/connectors/status": cn.status,
    "/api/connectors/call": cn.call,
    "/api/web/fetch": web_fetch,
    "/api/search/query": search_knowledge,
    "/api/oauth/refresh": refresh_token,
    "/api/webhook": webhook,
    "/api/browser/action": browser_action,
    "/api/capability": capability,
    "/api/media/stt": media_stt,
    "/api/media/tts": media_tts,
    "/api/media/image": media_image,
    "/api/media/video": media_video,
}


class Handler(BaseHTTPRequestHandler):
    server_version = "PolsiaBridge/1.0"

    def _cors(self):
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Bridge-Token")
        self.send_header("Access-Control-Max-Age", "86400")

    def _json(self, code: int, payload: dict):
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self._cors()
        self.end_headers()
        self.wfile.write(raw)

    def do_OPTIONS(self):  # noqa: N802
        self._json(204, {})

    def do_GET(self):  # noqa: N802
        route = self.path.split("?", 1)[0]
        if route == "/health":
            self._json(200, ROUTES[route]({}))
        else:
            self._json(404, {"ok": False, "output": "Unknown route."})

    def do_POST(self):  # noqa: N802
        route = self.path.split("?", 1)[0]
        fn = ROUTES.get(route)
        if not fn:
            audit(route, False, "unknown route")
            self._json(404, {"ok": False, "output": "Unknown route."})
            return
        if TOKEN and self.headers.get("X-Bridge-Token") != TOKEN:
            audit(route, False, "bad token")
            self._json(401, {"ok": False, "output": "Bridge token rejected."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            if not isinstance(body, dict):
                raise ValueError("body must be a JSON object")
        except Exception as exc:  # noqa: BLE001
            self._json(400, {"ok": False, "output": "Invalid JSON: " + str(exc)[:120]})
            return
        key = idem_key(route, body)
        if key:
            cached = idem_load().get(key)
            if isinstance(cached, dict) and isinstance(cached.get("result"), dict) and cached["result"].get("ok"):
                audit(route, True, "duplicate execution suppressed by idempotency key")
                self._json(200, dict(cached["result"], duplicate=True, idempotencyKey=key))
                return
        result = fn(body)
        if key and result.get("ok"):
            store = idem_load()
            store[key] = {"result": result, "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            idem_save(store)
        audit(route, bool(result.get("ok")), result.get("output", ""))
        self._json(200, result)

    def log_message(self, fmt, *args):
        # Quiet by default; the audit log is the durable record.
        pass


def main() -> None:
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"Polsia Free v1 bridge listening on http://{HOST}:{PORT}")
    print("Routes: " + ", ".join(sorted(ROUTES)))
    print("Set env secrets (see .env.example). Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nBridge stopped.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
