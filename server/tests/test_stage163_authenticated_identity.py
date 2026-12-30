import datetime as dt, unittest
from server import authenticated_identity as ai


NOW = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.timezone.utc)
ISSUERS = ["https://token.actions.githubusercontent.com"]
AUD = "ergynth-production-acceptance"
BIND = "sha256:" + "a" * 64


def identity(role, subject, org):
    return {
        "subject": subject, "issuer": ISSUERS[0], "audience": AUD, "organisation": org,
        "roles": [role], "authority": "capability:" + role, "signature_verified": True,
        "revoked": False, "execution_binding": BIND,
        "credential_not_before": "2026-12-30T11:00:00Z", "credential_expires_at": "2026-12-30T13:00:00Z",
        "independent_from": ["controller-1"] if role == "independent_reviewer" else [],
    }


class AuthenticatedIdentityTests(unittest.TestCase):
    def setUp(self):
        self.c = identity("controller", "controller-1", "org-engineering")
        self.v = identity("independent_reviewer", "verifier-1", "org-independent-review")

    def check(self):
        return ai.verify_authenticated_separation(self.c, self.v, trusted_issuers=ISSUERS,
                                                  required_audience=AUD, execution_binding=BIND, now=NOW)

    def test_valid_authenticated_separation(self):
        out = self.check()
        self.assertTrue(out["separated"])
        self.assertEqual(out["controller"]["subject"], "controller-1")
        self.assertEqual(out["verifier"]["subject"], "verifier-1")

    def test_unverified_signature_rejected(self):
        self.c["signature_verified"] = False
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_expired_credential_rejected(self):
        self.v["credential_expires_at"] = "2026-12-30T11:59:59Z"
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_not_yet_valid_credential_rejected(self):
        self.v["credential_not_before"] = "2026-12-30T12:00:01Z"
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_untrusted_issuer_rejected(self):
        self.v["issuer"] = "https://evil.invalid"
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_wrong_audience_rejected(self):
        self.c["audience"] = "other-service"
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_unauthorised_role_rejected(self):
        self.v["roles"] = ["controller"]
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_revoked_identity_rejected(self):
        self.v["revoked"] = True
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_missing_revocation_status_rejected(self):
        self.v["revoked"] = None
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_execution_binding_mismatch_rejected(self):
        self.v["execution_binding"] = "sha256:" + "b" * 64
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_same_subject_rejected(self):
        self.v["subject"] = self.c["subject"]
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_same_organisation_rejected(self):
        self.v["organisation"] = self.c["organisation"]
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_missing_independent_from_binding_rejected(self):
        self.v["independent_from"] = ["someone-else"]
        with self.assertRaises(ai.IdentityBindingError):
            self.check()

    def test_naive_timestamp_rejected(self):
        self.c["credential_not_before"] = "2026-12-30T11:00:00"
        with self.assertRaises(ai.IdentityBindingError):
            self.check()


if __name__ == "__main__":
    unittest.main()
