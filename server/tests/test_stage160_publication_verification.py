import base64, hashlib, unittest
from server import publication_verification as pv


def _blob_id(data: bytes, alg="sha256"):
    header = b"blob " + str(len(data)).encode() + b"\0"
    return getattr(hashlib, alg)(header + data).hexdigest()


class _FakeClient:
    def __init__(self, payload, status=200, raises=False):
        self.payload = payload
        self.status = status
        self.raises = raises
        self.calls = []

    def request(self, method, path, body=None, **kw):
        self.calls.append((method, path))
        if self.raises:
            raise RuntimeError("transport failure")
        return self.status, self.payload


class PublicationVerificationTests(unittest.TestCase):
    def setUp(self):
        self.data = b'{"published":true}\n'
        self.sha = _blob_id(self.data, "sha256")
        self.manifest = {"docs/evidence/x.json": {"sha": self.sha}}
        self.path = "docs/evidence/x.json"
        self.payload = {"encoding": "base64", "content": base64.b64encode(self.data).decode(), "sha": self.sha}

    def test_remote_blob_bytes_and_content_derived_identity_verified_sha256(self):
        client = _FakeClient(self.payload)
        result = pv.verify_published_blob(client, "jayprophit/Ergynth", self.manifest, self.path, self.data)
        self.assertTrue(result["verified"])
        self.assertEqual(result["manifest_sha"], self.sha)
        self.assertEqual(result["computed_git_blob_sha"], self.sha)
        self.assertEqual(result["content_derived_remote_sha"], self.sha)
        self.assertEqual(client.calls[0][0], "GET")

    def test_sha1_git_blob_identity_supported(self):
        data = b"legacy"
        sha = _blob_id(data, "sha1")
        manifest = {"x": {"sha": sha}}
        payload = {"encoding": "base64", "content": base64.b64encode(data).decode(), "sha": sha}
        out = pv.verify_published_blob(_FakeClient(payload), "r/x", manifest, "x", data)
        self.assertTrue(out["verified"])
        self.assertEqual(out["computed_git_blob_sha"], sha)

    def test_missing_path_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload), "r/x", self.manifest, "docs/other.json", self.data)

    def test_content_mismatch_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload), "r/x", self.manifest, self.path, b"different")

    def test_self_consistent_but_wrong_content_derived_id_rejected(self):
        bad = "a" * 64
        manifest = {self.path: {"sha": bad}}
        payload = {"encoding": "base64", "content": base64.b64encode(self.data).decode(), "sha": bad}
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", manifest, self.path, self.data)

    def test_non_success_http_status_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload, status=500), "r/x", self.manifest, self.path, self.data)

    def test_transport_exception_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload, raises=True), "r/x", self.manifest, self.path, self.data)

    def test_malformed_manifest_sha_rejected(self):
        for sha in ("abc", "z" * 64, "A" * 39, "A" * 64, "aB" + "c" * 62):
            manifest = {self.path: {"sha": sha}}
            with self.assertRaises(pv.PublicationVerificationError):
                pv.verify_published_blob(_FakeClient(self.payload), "r/x", manifest, self.path, self.data)

    def test_uppercase_remote_sha_rejected(self):
        payload = dict(self.payload); payload["sha"] = self.sha.upper()
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", self.manifest, self.path, self.data)

    def test_mixed_case_manifest_and_remote_sha_rejected(self):
        mixed = self.sha[:10].upper() + self.sha[10:]
        manifest = {self.path: {"sha": mixed}}
        payload = dict(self.payload); payload["sha"] = mixed
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", manifest, self.path, self.data)

    def test_github_style_linewrapped_base64_accepted(self):
        encoded = base64.b64encode(self.data).decode()
        wrapped = encoded[:8] + "\n" + encoded[8:] + "\r\n"
        payload = dict(self.payload); payload["content"] = wrapped
        out = pv.verify_published_blob(_FakeClient(payload), "r/x", self.manifest, self.path, self.data)
        self.assertTrue(out["verified"])

    def test_empty_blob_content_rejected(self):
        payload = dict(self.payload); payload["content"] = "\n\r\n"
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", self.manifest, self.path, self.data)

    def test_invalid_encoding_rejected(self):
        payload = dict(self.payload); payload["encoding"] = "utf-8"
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", self.manifest, self.path, self.data)

    def test_invalid_base64_rejected(self):
        payload = dict(self.payload); payload["content"] = "not-base64***"
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(payload), "r/x", self.manifest, self.path, self.data)


if __name__ == "__main__":
    unittest.main()
