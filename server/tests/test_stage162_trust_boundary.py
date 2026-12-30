import hashlib, unittest
from server import trust_boundary as tb


class TrustBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.data = b"protected-policy-v1\n"
        self.digest = hashlib.sha256(self.data).hexdigest()

    def test_valid_digest_verified(self):
        out = tb.verify_protected_digest(self.data, self.digest)
        self.assertTrue(out["verified"])
        self.assertEqual(out["sha256"], self.digest)
        self.assertEqual(out["bytes"], len(self.data))

    def test_content_mismatch_rejected(self):
        with self.assertRaises(tb.TrustBoundaryError):
            tb.verify_protected_digest(self.data + b"x", self.digest)

    def test_noncanonical_or_malformed_digest_rejected(self):
        for bad in (self.digest.upper(), self.digest[:63], "z" * 64, "", None):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_protected_digest(self.data, bad)

    def test_non_bytes_rejected(self):
        for bad in ("text", bytearray(b"x"), memoryview(b"x"), 123, None):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_protected_digest(bad, self.digest)

    def test_identity_collision_rejected(self):
        with self.assertRaises(tb.TrustBoundaryError):
            tb.verify_identity_separation("controller-1", "controller-1")

    def test_empty_identity_rejected(self):
        for args in (("", "verifier"), ("controller", ""), ("   ", "v"), (None, "v")):
            with self.assertRaises(tb.TrustBoundaryError):
                tb.verify_identity_separation(*args)

    def test_valid_identity_separation_returned(self):
        out = tb.verify_identity_separation("controller-1", "verifier-1")
        self.assertTrue(out["separated"])
        self.assertEqual(out["controller_id"], "controller-1")
        self.assertEqual(out["verifier_id"], "verifier-1")


if __name__ == "__main__":
    unittest.main()
