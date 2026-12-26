#!/usr/bin/env python3
"""HTTP transport for the Polsia backend (POL-WP-004, POL-F008/011).

    POLSIA_DB=./polsia.db PORT=8788 python3 -m server.run

Local-first (binds 127.0.0.1). This development server is not a hardened
public gateway on its own: put it behind a reverse proxy that terminates TLS
when exposing it. Hardening included here: strict Content-Length parsing,
request timeouts, a hard cap on concurrent requests (503 when saturated),
bounded body size (413) and security headers. One JSON log line per request —
never bodies or tokens.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import api as api_mod  # noqa: E402
from server import db  # noqa: E402

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8788"))
MAX_BODY = 1024 * 1024
MAX_CONCURRENCY = int(os.environ.get("MAX_CONCURRENCY", "32"))
SOCKET_TIMEOUT = float(os.environ.get("SOCKET_TIMEOUT", "15"))
_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
}


def parse_content_length(value) -> int:
    """Return the length, or raise ValueError for malformed/ambiguous values (POL-F008)."""
    if value is None or value == "":
        return 0
    text = str(value).strip()
    if not text.isdigit() or len(text) > 12:
        raise ValueError("Content-Length must be a non-negative integer")
    return int(text)


class Handler(BaseHTTPRequestHandler):
    server_version = "PolsiaBackend/1.0"
    api: api_mod.Api = None  # bound in main()
    slots: threading.BoundedSemaphore = None

    def setup(self):
        super().setup()
        try:
            self.connection.settimeout(SOCKET_TIMEOUT)
        except OSError:
            pass

    def _send(self, status: int, payload):
        if status == 204 or payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            for k, v in _SECURITY_HEADERS.items():
                self.send_header(k, v)
            self.end_headers()
            return
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in _SECURITY_HEADERS.items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _token(self):
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else None

    def _dispatch(self, method):
        acquired = self.slots.acquire(blocking=False) if self.slots is not None else True
        if not acquired:
            self._send(503, {"error": {"code": "busy", "message": "Server is at capacity, retry shortly"}})
            return
        try:
            try:
                length = parse_content_length(self.headers.get("Content-Length"))
                if self.headers.get_all("Content-Length") and len(self.headers.get_all("Content-Length")) > 1:
                    raise ValueError("Duplicate Content-Length")
            except ValueError as exc:
                self._send(400, {"error": {"code": "bad_request", "message": str(exc)}})
                return
            if length > MAX_BODY:
                self._send(413, {"error": {"code": "too_large", "message": "Request body is too large"}})
                return
            try:
                body = self.rfile.read(length) if length else None
            except (TimeoutError, OSError):
                self._send(408, {"error": {"code": "timeout", "message": "Request body timed out"}})
                return
            client = self.client_address[0] if self.client_address else "local"
            try:
                status, payload = self.api.handle(method, self.path, body, self._token(), client)
            except Exception as exc:  # never leak internals
                status, payload = 500, {"error": {"code": "internal_error", "message": "Internal error"}}
                detail = type(exc).__name__
                print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                                  "method": method, "path": self.path.split("?", 1)[0], "status": 500, "error": detail}), flush=True)
            self._send(status, payload)
            print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "method": method, "path": self.path.split("?", 1)[0], "status": status}), flush=True)
        finally:
            if self.slots is not None:
                self.slots.release()

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def log_message(self, fmt, *args):
        pass


def main():
    database = db.Database(os.environ.get("POLSIA_DB"))
    applied = database.migrate()
    slots = threading.BoundedSemaphore(MAX_CONCURRENCY)
    handler = type("BoundHandler", (Handler,), {"api": api_mod.Api(database), "slots": slots})
    httpd = ThreadingHTTPServer((HOST, PORT), handler)
    httpd.daemon_threads = True
    print("Polsia backend on http://%s:%d  (schema v%d, applied %s, max concurrency %d)"
          % (HOST, PORT, database.schema_version(), applied, MAX_CONCURRENCY))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
