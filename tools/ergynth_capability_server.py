#!/usr/bin/env python3
"""Stage 109B: Ergynth engineering capability service (loopback HTTP, token-authenticated).

Exposes server.engineering_capabilities over HTTP so a federated orchestrator can
delegate bounded engineering work packages through Hive Mind -> this service.
The workspace root is fixed by the environment (ERG_CAP_ROOT); request payloads can
never change it. The token is read from ERG_CAP_TOKEN (never argv) and unless
--allow-no-token is given (tests only) all POSTs require it.
"""
import argparse
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from server import engineering_capabilities as ec  # noqa: E402


class State:
    def __init__(self, workspace_root, token):
        self.workspace_root = str(Path(workspace_root).resolve())
        self.token = token or ""
        self.started_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        self.requests = 0


def make_server(state, host="127.0.0.1", port=0):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _authorised(self):
            if not state.token:
                return True
            header = self.headers.get("Authorization", "")
            return header == "Bearer " + state.token

        def do_GET(self):
            if self.path == "/health":
                return self._send(200, {"ok": True, "service": "ergynth-engineering-capabilities",
                                        "started_at": state.started_at, "requests": state.requests,
                                        "capabilities": sorted(ec.CAPABILITIES)})
            if self.path == "/capabilities":
                return self._send(200, ec.describe())
            self._send(404, {"error": "not_found"})

        def do_POST(self):
            state.requests += 1
            if not self._authorised():
                return self._send(403, {"error": "permission_denied", "message": "invalid capability token"})
            if not self.path.startswith("/capability/"):
                return self._send(404, {"error": "not_found"})
            capability = self.path[len("/capability/"):]
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length > ec.MAX_INPUT_BYTES * 2:
                return self._send(413, {"error": "payload_too_large"})
            try:
                body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
            except ValueError:
                return self._send(400, {"error": "invalid_json"})
            if not isinstance(body, dict):
                return self._send(400, {"error": "invalid_request"})
            out = ec.dispatch(capability, body.get("payload") or {}, root=state.workspace_root,
                              task_id=str(body.get("task_id") or ""), agent_id=str(body.get("agent_id") or ""))
            return self._send(200 if out.get("ok") else 422, out)

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--root", default=os.environ.get("ERG_CAP_ROOT", ""))
    parser.add_argument("--allow-no-token", action="store_true")
    args = parser.parse_args()
    if not args.root or not Path(args.root).is_dir():
        raise SystemExit("workspace root required (--root or ERG_CAP_ROOT)")
    token = os.environ.get("ERG_CAP_TOKEN", "")
    if not token and not args.allow_no_token:
        raise SystemExit("ERG_CAP_TOKEN required (or --allow-no-token for isolated tests)")
    state = State(args.root, "" if args.allow_no_token else token)
    server = make_server(state, args.host, args.port)
    print("READY %d" % server.server_address[1], flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
