#!/usr/bin/env python3
"""HTTP transport for the Polsia backend (POL-WP-004). Standard library only.

    POLSIA_DB=./polsia.db PORT=8788 python3 -m server.run

Binds 127.0.0.1 by default (local-first); set HOST=0.0.0.0 behind your own
reverse proxy for a shared deployment. JSON in, JSON out; bearer token in
``Authorization: Bearer <token>``. Logs one JSON line per request (no bodies,
no tokens).
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import api as api_mod  # noqa: E402
from server import db  # noqa: E402

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8788"))
MAX_BODY = 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    server_version = "PolsiaBackend/1.0"
    api: api_mod.Api = None  # set in main()

    def _send(self, status: int, payload):
        if status == 204 or payload is None:
            self.send_response(status)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(raw)

    def _token(self):
        h = self.headers.get("Authorization", "")
        return h[7:].strip() if h.lower().startswith("bearer ") else None

    def _dispatch(self, method):
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            self._send(413, {"error": {"code": "too_large", "message": "Request body is too large"}})
            return
        body = self.rfile.read(length) if length else None
        status, payload = self.api.handle(method, self.path, body, self._token())
        self._send(status, payload)
        print(json.dumps({"at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                          "method": method, "path": self.path.split("?", 1)[0], "status": status}), flush=True)

    def do_GET(self):  # noqa: N802
        self._dispatch("GET")

    def do_POST(self):  # noqa: N802
        self._dispatch("POST")

    def log_message(self, fmt, *args):
        pass


def main():
    conn = db.connect(os.environ.get("POLSIA_DB"))
    applied = db.migrate(conn)
    handler = type("BoundHandler", (Handler,), {"api": api_mod.Api(conn)})
    httpd = ThreadingHTTPServer((HOST, PORT), handler)
    print("Polsia backend on http://%s:%d  (schema v%d, applied %s)" % (HOST, PORT, db.schema_version(conn), applied))
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
