"""Regression tests for pinned MAT sync. No external calls during unit tests."""
import unittest
from unittest.mock import MagicMock, patch
from server import mat


class PinnedSync(unittest.TestCase):
    def setUp(self):
        self.adapter = mat.MatAdapter()
        self.key = "MAT:0001"
        self.record = self.adapter.get(self.key)
        self.raw = (self.adapter.root / self.record["provenance"]["source_path"]).read_bytes()

    def test_wrong_revision_is_rejected_before_transport(self):
        for ref in ("", "main", "a" * 40, "../other"):
            with self.subTest(ref=ref), self.assertRaises(mat.MatError):
                self.adapter.sync_record(self.key, revision=ref, opener=lambda url: self.fail(url))

    def test_same_identity_different_bytes_and_overflow(self):
        for payload in (self.raw + b"\n", b"x" * 1048577):
            with self.assertRaises(mat.MatError):
                self.adapter.sync_record(self.key, opener=lambda url: payload)
        self.assertFalse(self.adapter._remote_cache)

    def test_result_cannot_mutate_cached_provenance(self):
        first = self.adapter.sync_record(self.key, opener=lambda url: self.raw)
        first["provenance"]["revision"] = "modified"
        for _ in range(2):
            cached = self.adapter.sync_record(self.key, opener=lambda url: self.fail(url))
            self.assertEqual(cached["provenance"]["revision"], mat.MAT_REVISION)
            cached["provenance"].clear()

    def test_default_transport_bounds_and_closes_response(self):
        response = MagicMock()
        response.status = 200
        response.geturl.return_value = "https://raw.githubusercontent.com/%s/%s/%s" % (
            mat.MAT_REPO, mat.MAT_REVISION, self.record["provenance"]["source_path"])
        response.read.return_value = self.raw
        with patch.object(mat.urllib.request, "build_opener") as build:
            stream = build.return_value.open.return_value
            stream.__enter__.return_value = response
            synced = self.adapter.sync_record(self.key)
            self.assertIsNone(build.call_args.args[0].redirect_request())
            response.read.assert_called_once_with(1048577)
            stream.__exit__.assert_called_once()
            self.assertEqual(synced["provenance"]["file_sha256"], self.record["provenance"]["file_sha256"])
