import base64, unittest
from server import publication_verification as pv


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.calls = []

    def request(self, method, path, body=None, **kw):
        self.calls.append((method, path))
        return 200, self.payload


class PublicationVerificationTests(unittest.TestCase):
    def setUp(self):
        self.data = b'{"published":true}\n'
        self.sha = "a" * 64
        self.manifest = {"docs/evidence/x.json": {"sha": self.sha}}
        self.path = "docs/evidence/x.json"
        self.payload = {"encoding": "base64", "content": base64.b64encode(self.data).decode(), "sha": self.sha}

    def test_remote_blob_bytes_and_identity_verified(self):
        client = _FakeClient(self.payload)
        result = pv.verify_published_blob(client, "jayprophit/Ergynth", self.manifest, self.path, self.data)
        self.assertTrue(result["verified"])
        self.assertEqual(result["manifest_sha"], self.sha)
        self.assertEqual(result["bytes"], len(self.data))
        self.assertEqual(result["path"], self.path)
        self.assertEqual(client.calls[0][0], "GET")

    def test_missing_path_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload), "r/x", self.manifest, "docs/other.json", self.data)

    def test_content_mismatch_rejected(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_published_blob(_FakeClient(self.payload), "r/x", self.manifest, self.path, b"different")

    def test_blob_identity_mismatch_rejected(self):
        payload = dict(self.payload); payload["sha"] = "b" * 64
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
