import base64, hashlib, unittest
from server import publication_verification as pv


def _git_sha(data):
    return hashlib.sha256(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest()


class _Client:
    def __init__(self, contents):
        self.contents = contents
        self.requested = []

    def request(self, method, path, body=None, **kw):
        sha = path.rsplit("/", 1)[-1]
        self.requested.append(sha)
        data = self.contents[sha]
        return 200, {"encoding": "base64", "content": base64.b64encode(data).decode(), "sha": sha}


class AutonomousCycleManifestTests(unittest.TestCase):
    def setUp(self):
        self.a = b"alpha-evidence\n"
        self.b = b"beta-evidence\n"
        self.sha_a = _git_sha(self.a)
        self.sha_b = _git_sha(self.b)
        self.manifest = {"docs/a.json": {"sha": self.sha_a}, "docs/b.json": {"sha": self.sha_b}}
        self.client = _Client({self.sha_a: self.a, self.sha_b: self.b})

    def test_verify_multiple_published_files(self):
        out = pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/a.json": self.a, "docs/b.json": self.b})
        self.assertEqual([x["path"] for x in out], ["docs/a.json", "docs/b.json"])
        self.assertTrue(all(x["verified"] for x in out))

    def test_verify_manifest_rejects_content_mismatch(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/a.json": b"wrong"})

    def test_verify_manifest_rejects_missing_manifest_entry(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {"docs/c.json": self.a})

    def test_verify_manifest_requires_non_empty_expected_files(self):
        with self.assertRaises(pv.PublicationVerificationError):
            pv.verify_manifest(self.client, "jayprophit/Ergynth", self.manifest, {})


if __name__ == "__main__":
    unittest.main()
