"""Handler-level checks for the bridge HTTP surface (no sockets opened).

`test_security.py` covers the origin allowlist, body limits and route
containment; this file covers the protocol details around them: GET /health,
unknown routes, the optional shared token, capability forwarding and the
idempotency replay through the handler.
"""
from __future__ import annotations

import email.message
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class FakeHandler(server.Handler):
    def __init__(self, method="GET", path="/health", body=b"", headers=None):
        self.headers = email.message.Message()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self.headers["Content-Length"] = str(len(body))
        self.path = path
        self.command = method
        self.rfile = io.BytesIO(body)
        self.wfile = io.BytesIO()
        self.client_address = ("127.0.0.1", 0)
        self.status = None
        self.sent_headers = []

    def send_response(self, code, message=None):
        self.status = code

    def send_header(self, key, value):
        self.sent_headers.append((key, value))

    def end_headers(self):
        pass

    def log_message(self, fmt, *args):
        pass

    def payload(self):
        return json.loads(self.wfile.getvalue().decode("utf-8") or "{}")


class TestHealthAndRouting(unittest.TestCase):
    def test_get_health_is_200_and_reports_route_status(self):
        h = FakeHandler(method="GET", path="/health")
        h.do_GET()
        self.assertEqual(h.status, 200)
        data = h.payload()
        self.assertTrue(data["ok"])
        self.assertIn("bridge is running", data["output"])
        for key in ("smtp", "stripe", "webhook", "browser"):
            self.assertIn(key, data["data"])

    def test_get_unknown_is_404(self):
        h = FakeHandler(method="GET", path="/api/nope")
        h.do_GET()
        self.assertEqual(h.status, 404)
        self.assertFalse(h.payload()["ok"])

    def test_post_unknown_is_404(self):
        h = FakeHandler(method="POST", path="/nope", body=b"{}")
        h.do_POST()
        self.assertEqual(h.status, 404)

    def test_query_string_is_ignored_for_routing(self):
        h = FakeHandler(method="GET", path="/health?x=1")
        h.do_GET()
        self.assertEqual(h.status, 200)

    def test_json_responses_carry_nosniff_and_no_wildcard_cors(self):
        h = FakeHandler(method="GET", path="/health")
        h.do_GET()
        names = {k.lower(): v for k, v in h.sent_headers}
        self.assertEqual(names.get("x-content-type-options"), "nosniff")
        self.assertNotIn("access-control-allow-origin", names)


class TestSharedToken(unittest.TestCase):
    def test_token_required_when_configured(self):
        old = server.TOKEN
        server.TOKEN = "s3cret-token"
        try:
            body = json.dumps({"query": "x"}).encode()
            missing = FakeHandler(method="POST", path="/api/search/query", body=body)
            missing.do_POST()
            self.assertEqual(missing.status, 401)

            wrong = FakeHandler(method="POST", path="/api/search/query", body=body,
                                headers={"X-Bridge-Token": "nope"})
            wrong.do_POST()
            self.assertEqual(wrong.status, 401)

            ok = FakeHandler(method="POST", path="/api/search/query", body=body,
                             headers={"X-Bridge-Token": "s3cret-token"})
            ok.do_POST()
            self.assertEqual(ok.status, 200)
            self.assertTrue(ok.payload()["ok"])  # token accepted → the route ran
            self.assertEqual(ok.payload()["data"]["hits"], [])
        finally:
            server.TOKEN = old

    def test_no_token_configured_accepts_local_callers(self):
        old = server.TOKEN
        server.TOKEN = ""
        try:
            body = json.dumps({"query": "sqlite", "documents": [{"id": "a", "title": "T", "text": "sqlite sqlite"}]}).encode()
            h = FakeHandler(method="POST", path="/api/search/query", body=body)
            h.do_POST()
            self.assertEqual(h.status, 200)
            self.assertTrue(h.payload()["ok"])
        finally:
            server.TOKEN = old


class TestCapabilityForwarding(unittest.TestCase):
    def test_unknown_target_is_refused_cleanly(self):
        result = server.capability({"target": "nope"})
        self.assertFalse(result["ok"])
        self.assertIn("Unknown bridge capability", result["output"])

    def test_search_through_capability(self):
        result = server.capability({"target": "search", "payload": {
            "query": "bm25", "documents": [{"id": "1", "title": "BM25", "text": "bm25 ranking"}]}})
        self.assertTrue(result["ok"])
        self.assertGreaterEqual(len(result["data"]["hits"]), 1)

    def test_bad_payload_type_does_not_crash(self):
        result = server.capability({"target": "search", "payload": "not-an-object"})
        self.assertFalse(result["ok"])


class TestIdempotencyThroughHandler(unittest.TestCase):
    def test_same_key_replays_and_marks_duplicate(self):
        with tempfile.TemporaryDirectory() as td:
            old = server.IDEM_FILE
            server.IDEM_FILE = str(Path(td) / "idem.json")
            try:
                payload = json.dumps({"query": "sqlite", "idempotency_key": "k1",
                                      "documents": [{"id": "a", "title": "T", "text": "sqlite"}]}).encode()
                first = FakeHandler(method="POST", path="/api/search/query", body=payload)
                first.do_POST()
                self.assertTrue(first.payload()["ok"])
                self.assertNotIn("duplicate", first.payload())

                second = FakeHandler(method="POST", path="/api/search/query", body=payload)
                second.do_POST()
                data = second.payload()
                self.assertTrue(data["ok"])
                self.assertTrue(data.get("duplicate"))
                self.assertEqual(data.get("idempotencyKey"), "/api/search/query:k1")
            finally:
                server.IDEM_FILE = old


if __name__ == "__main__":
    unittest.main()
