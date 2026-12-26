"""Local checks for duplicate-execution suppression in the bridge."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


class TestIdempotency(unittest.TestCase):
    def test_key_requires_caller_supplied_identifier(self):
        self.assertIsNone(server.idem_key("/api/payments/checkout", {"amount": 10}))
        self.assertEqual(
            server.idem_key("/api/payments/checkout", {"idempotency_key": "abc"}),
            "/api/payments/checkout:abc",
        )
        self.assertEqual(server.idem_key("/api/trading/live", {"ref": "r1"}), "/api/trading/live:r1")

    def test_store_round_trip_and_bounded_size(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "idem.json")
            old = server.IDEM_FILE
            server.IDEM_FILE = path
            try:
                self.assertEqual(server.idem_load(), {})
                data = {}
                for i in range(600):
                    data["k" + str(i)] = {"result": {"ok": True}, "at": f"2026-01-01T00:{i % 60:02d}:00"}
                server.idem_save(data)
                stored = server.idem_load()
                self.assertLessEqual(len(stored), 500)
                self.assertEqual(json.loads(Path(path).read_text(encoding="utf-8")), stored)
            finally:
                server.IDEM_FILE = old


if __name__ == "__main__":
    unittest.main()
