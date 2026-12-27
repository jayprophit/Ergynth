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


def validate_framing(headers):
    """HTTP request framing rules (POL-F020). Returns (status, message, length).

    status is None when the request is acceptable. Rejects any
    Transfer-Encoding (chunked bodies are not supported here) and ambiguous or
    invalid Content-Length values.
    """
    if "Transfer-Encoding" in headers:   # present even when empty (POL-F032)
        return 400, "Transfer-Encoding is not supported", 0
    all_cl = headers.get_all("Content-Length") if hasattr(headers, "get_all") else None
    if all_cl is not None and len(all_cl) > 1:
        return 400, "Duplicate Content-Length header", 0
    try:
        length = parse_content_length(headers.get("Content-Length"))
    except ValueError as exc:
        return 400, str(exc), 0
    if length > MAX_BODY:
        return 413, "Request body is too large", 0
    return None, "", length


class Handler(BaseHTTPRequestHandler):
    server_version = "PolsiaBackend/1.0"
    api: api_mod.Api = None  # bound in main()

    def setup(self):
        super().setup()
        try:
            self.connection.settimeout(SOCKET_TIMEOUT)
        except OSError:
            pass

    def _allowed_origin(self):
        allowed = os.environ.get("POLSIA_ALLOWED_ORIGIN", "").strip()
        origin = self.headers.get("Origin", "")
        return origin if allowed and origin == allowed else None

    def _cors(self):
        origin = self._allowed_origin()
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, DELETE, OPTIONS")

    def do_OPTIONS(self):  # noqa: N802 - CORS preflight
        self.send_response(204)
        self._cors()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _send(self, status: int, payload):
        if status == 204 or payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            for k, v in _SECURITY_HEADERS.items():
                self.send_header(k, v)
            self._cors()
            self.end_headers()
            return
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        for k, v in _SECURITY_HEADERS.items():
            self.send_header(k, v)
        self._cors()
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _token(self):
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else None

    def _dispatch(self, method):
        status, message, length = validate_framing(self.headers)
        if status is not None:
            code = "too_large" if status == 413 else "bad_request"
            self._send(status, {"error": {"code": code, "message": message}})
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
            print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                              "method": method, "path": self.path.split("?", 1)[0], "status": 500,
                              "error": type(exc).__name__}), flush=True)
        self._send(status, payload)
        print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "method": method, "path": self.path.split("?", 1)[0], "status": status}), flush=True)

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def do_PATCH(self):  # noqa: N802
        self._dispatch("PATCH")

    def do_DELETE(self):  # noqa: N802
        self._dispatch("DELETE")

    def log_message(self, fmt, *args):
        pass


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """ThreadingHTTPServer that refuses work before spawning a thread (POL-F019).

    A semaphore is taken in ``process_request`` (which runs on the accept
    thread); when no slot is free the client gets a 503 written straight to
    the socket and no thread is created. The slot is released when the worker
    finishes.
    """

    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, handler, max_threads=None):
        super().__init__(addr, handler)
        self.max_threads = int(max_threads or MAX_CONCURRENCY)
        self._slots = threading.BoundedSemaphore(self.max_threads)

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            try:
                request.settimeout(2)
                body = b'{"error":{"code":"busy","message":"Server is at capacity, retry shortly"}}'
                request.sendall(b"HTTP/1.1 503 Service Unavailable\r\nContent-Type: application/json\r\n"
                                b"Connection: close\r\nContent-Length: " + str(len(body)).encode() + b"\r\n\r\n" + body)
            except OSError:
                pass
            finally:
                self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()


def main():
    database = db.Database(os.environ.get("POLSIA_DB"))
    applied = database.migrate()
    handler = type("BoundHandler", (Handler,), {"api": api_mod.Api(database)})
    httpd = BoundedThreadingHTTPServer((HOST, PORT), handler, max_threads=MAX_CONCURRENCY)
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
