"""Local validation checks for the public-page reader (no network calls)."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class TestWebFetch(unittest.TestCase):
    def test_public_scheme_and_no_credentials(self):
        for bad in ["http://localhost/x", "file:///etc/passwd",
                    "http://user:pass@example.com/x", "http://127.0.0.1/x",
                    "http://10.0.0.5/x"]:
            with self.subTest(url=bad):
                result = server.web_fetch({"url": bad})
                self.assertFalse(result["ok"])

    def test_too_long_url_refused(self):
        self.assertFalse(server.web_fetch({"url": "https://example.com/" + "a" * 2100})["ok"])

    def test_route_is_registered(self):
        self.assertIn("/api/web/fetch", server.ROUTES)

    def test_page_reader_extracts_text_and_links(self):
        reader = server._PageReader()
        reader.feed("<html><head><title>Example</title></head><body>"
                    "<p>Hello public page.</p><a href='https://example.org/a'>A</a>"
                    "<a href='/relative'>B</a></body></html>")
        self.assertEqual(" ".join(reader.title), "Example")
        self.assertIn("Hello public page.", " ".join(reader.parts))
        self.assertEqual(reader.links, ["https://example.org/a"])


if __name__ == "__main__":
    unittest.main()
