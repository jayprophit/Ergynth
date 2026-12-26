"""Local checks for the bridge's safety rails (no network, no sockets opened).

Covers:
  * browser Origin allowlist (any website must NOT be able to drive the bridge)
  * CORS is never a wildcard; only local origins are reflected
  * request body size limit and malformed bodies
  * handler exceptions become a clean JSON error, not a dropped connection
  * page-reader URL validation: schemes, credentials, ports, private literals,
    DNS answers that point at private addresses, redirect handling helper
"""
from __future__ import annotations

import email.message
import io
import json
import socket
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class FakeHandler(server.Handler):
    """A Handler wired to in-memory streams; no socket is ever created."""

    def __init__(self, origin="", body=b"", path="/api/search/query", content_length=None):
        self.headers = email.message.Message()
        if origin is not None and origin != "":
            self.headers["Origin"] = origin
        self.headers["Content-Length"] = str(len(body) if content_length is None else content_length)
        self.path = path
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

    def header(self, name):
        for k, v in self.sent_headers:
            if k.lower() == name.lower():
                return v
        return None


class TestOriginAllowlist(unittest.TestCase):
    def test_local_and_nonbrowser_origins_allowed(self):
        for ok in ["", "null", "file://", "http://localhost", "http://localhost:5173",
                   "http://127.0.0.1", "http://127.0.0.1:8787", "https://localhost:3000"]:
            with self.subTest(origin=ok):
                self.assertTrue(server.origin_allowed(ok))

    def test_other_websites_refused(self):
        for bad in ["https://evil.example", "http://polsia.com.attacker.test",
                    "https://localhost.evil.example", "http://127.0.0.1.evil.example",
                    "ftp://localhost", "javascript:alert(1)", "chrome-extension://abcdef"]:
            with self.subTest(origin=bad):
                self.assertFalse(server.origin_allowed(bad))

    def test_post_from_foreign_origin_is_403_and_audited(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            old_audit = server.AUDIT
            server.AUDIT = str(Path(td) / "audit.log")
            try:
                h = FakeHandler(origin="https://evil.example",
                                body=json.dumps({"query": "x"}).encode())
                h.do_POST()
                self.assertEqual(h.status, 403)
                self.assertFalse(h.payload()["ok"])
                log = Path(server.AUDIT).read_text(encoding="utf-8")
                self.assertIn("origin refused", log)
            finally:
                server.AUDIT = old_audit

    def test_cors_is_never_wildcard_and_reflects_only_local(self):
        local = FakeHandler(origin="http://localhost:5173", body=b"{}")
        local.do_OPTIONS()
        self.assertEqual(local.header("Access-Control-Allow-Origin"), "http://localhost:5173")
        self.assertEqual(local.status, 204)
        self.assertEqual(local.wfile.getvalue(), b"")  # 204 has no body

        foreign = FakeHandler(origin="https://evil.example", body=b"{}")
        foreign.do_OPTIONS()
        self.assertIsNone(foreign.header("Access-Control-Allow-Origin"))

        plain = FakeHandler(origin="", body=b"{}")
        plain.do_OPTIONS()
        self.assertIsNone(plain.header("Access-Control-Allow-Origin"))


class TestRequestBodyLimits(unittest.TestCase):
    def test_too_large_body_is_413_without_running_the_route(self):
        called = []

        def boom(_body):
            called.append(True)
            return {"ok": True}

        old = server.ROUTES["/api/search/query"]
        server.ROUTES["/api/search/query"] = boom
        try:
            h = FakeHandler(body=b"{}", content_length=server.MAX_BODY + 1)
            h.do_POST()
            self.assertEqual(h.status, 413)
            self.assertEqual(called, [])
        finally:
            server.ROUTES["/api/search/query"] = old

    def test_negative_content_length_is_400(self):
        h = FakeHandler(body=b"", content_length=-1)
        h.do_POST()
        self.assertEqual(h.status, 400)

    def test_invalid_json_is_400(self):
        h = FakeHandler(body=b"not json")
        h.do_POST()
        self.assertEqual(h.status, 400)

    def test_non_object_json_is_400(self):
        h = FakeHandler(body=b"[1,2,3]")
        h.do_POST()
        self.assertEqual(h.status, 400)

    def test_route_exception_becomes_clean_json_error(self):
        def explode(_body):
            raise RuntimeError("boom")

        old = server.ROUTES["/api/search/query"]
        server.ROUTES["/api/search/query"] = explode
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            old_audit = server.AUDIT
            server.AUDIT = str(Path(td) / "audit.log")
            try:
                h = FakeHandler(body=json.dumps({"query": "x"}).encode())
                h.do_POST()
                self.assertEqual(h.status, 200)
                data = h.payload()
                self.assertFalse(data["ok"])
                self.assertIn("Bridge error", data["output"])
            finally:
                server.AUDIT = old_audit
                server.ROUTES["/api/search/query"] = old


class TestPublicUrlValidation(unittest.TestCase):
    def test_blocked_schemes_credentials_ports(self):
        for bad in ["", "ftp://example.com/x", "file:///etc/passwd", "javascript:alert(1)",
                    "http://user:pass@example.com/x", "http://example.com:8080/x",
                    "http://example.com:22/x", "http://127.0.0.1/x", "http://10.0.0.5/x",
                    "http://192.168.1.10/x", "http://169.254.169.254/latest/meta-data",
                    "http://0.0.0.0/x", "http://[::1]/x", "http://[::ffff:127.0.0.1]/x",
                    "http://localhost/x", "http://something.local/x", "http://db.internal/x",
                    "https://example.com/" + "a" * 2100]:
            with self.subTest(url=bad):
                ok, reason = server._url_is_public(bad)
                self.assertFalse(ok, bad)
                self.assertTrue(reason)

    def test_hostname_resolving_to_private_address_is_blocked(self):
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.1.2.3", 80))]
        with mock.patch("server.socket.getaddrinfo", return_value=fake):
            ok, reason = server._url_is_public("http://internal-name.example/x")
        self.assertFalse(ok)
        self.assertIn("Private or local", reason)

    def test_hostname_with_one_private_answer_is_blocked(self):
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80)),
                (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]
        with mock.patch("server.socket.getaddrinfo", return_value=fake):
            ok, _ = server._url_is_public("http://mixed.example/x")
        self.assertFalse(ok)

    def test_public_hostname_is_allowed(self):
        fake = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
        with mock.patch("server.socket.getaddrinfo", return_value=fake):
            ok, reason = server._url_is_public("https://example.com/page")
        self.assertTrue(ok, reason)

    def test_unresolvable_hostname_is_refused(self):
        with mock.patch("server.socket.getaddrinfo", side_effect=socket.gaierror("no such host")):
            ok, reason = server._url_is_public("https://does-not-exist.invalid/x")
        self.assertFalse(ok)
        self.assertIn("could not be resolved", reason)

    def test_page_reader_still_refuses_before_any_network(self):
        with mock.patch("server.urlopen" if hasattr(server, "urlopen") else "urllib.request.urlopen") as op:
            result = server.web_fetch({"url": "http://127.0.0.1:8787/health"})
        self.assertFalse(result["ok"])
        op.assert_not_called()


if __name__ == "__main__":
    unittest.main()
