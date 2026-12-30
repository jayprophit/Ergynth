import datetime as dt, unittest
from server import authenticated_identity as ai

NOW = dt.datetime(2026, 12, 30, 12, 0, tzinfo=dt.timezone.utc)
AUD = "ergynth-production-acceptance"
BIND = "sha256:" + "a" * 64
ISSUER = "https://token.actions.githubusercontent.com"


def ident(role, subject, org, *, independent_from=()):
    return ai.VerifiedIdentity(
        subject=subject, issuer=ISSUER, audience=AUD, organisation=org,
        roles=(role,), capabilities=("controller:execute",) if role == "controller" else ("reviewer:independent_accept",),
        credential_id="cred-" + subject, execution_binding=BIND,
        credential_not_before=dt.datetime(2026, 12, 30, 11, 0, tzinfo=dt.timezone.utc),
        credential_expires_at=dt.datetime(2026, 12, 30, 13, 0, tzinfo=dt.timezone.utc),
        independent_from=tuple(independent_from))


class FakeTrustAuthority:
    def __init__(self, creds, *, capability_ok=True, independence_ok=True, verify_error=None):
        self.creds = creds
        self.capability_ok = capability_ok
        self.independence_ok = independence_ok
        self.verify_error = verify_error
        self.calls = []

    def verify_credential(self, credential, *, required_audience, execution_binding, now):
        self.calls.append(("verify", credential))
        if self.verify_error:
            raise self.verify_error
        if credential not in self.creds:
            raise ai.IdentityBindingError("signature verification failed")
        return self.creds[credential]

    def authorize_capability(self, identity, capability, execution_binding):
        self.calls.append(("authorize", capability))
        return self.capability_ok and capability in identity.capabilities

    def verify_independence(self, controller, verifier, execution_binding):
        self.calls.append(("independence", controller.subject, verifier.subject))
        return self.independence_ok


class AuthenticatedIdentityTests(unittest.TestCase):
    def setUp(self):
        self.c = ident("controller", "controller-1", "org-engineering")
        self.v = ident("independent_reviewer", "verifier-1", "org-independent-review", independent_from=["controller-1"])
        self.authority = FakeTrustAuthority({b"CTRL": self.c, b"VER": self.v})

    def verify(self, authority=None, ccred=b"CTRL", vcred=b"VER"):
        return ai.verify_authenticated_separation(ccred, vcred, trust_authority=authority or self.authority,
                                                  required_audience=AUD, execution_binding=BIND, now=NOW)

    def test_valid_trusted_separation(self):
        out = self.verify()
        self.assertTrue(out["separated"])
        self.assertEqual(out["controller"].subject, "controller-1")
        self.assertEqual(out["verifier"].subject, "verifier-1")
        self.assertEqual([x[0] for x in self.authority.calls].count("verify"), 2)

    def test_trust_authority_required(self):
        with self.assertRaises(ai.IdentityBindingError):
            ai.verify_authenticated_separation(b"CTRL", b"VER", trust_authority=None,
                                              required_audience=AUD, execution_binding=BIND, now=NOW)

    def test_unsigned_dict_claims_rejected(self):
        with self.assertRaises(ai.IdentityBindingError):
            ai.verify_authenticated_separation({"subject": "controller-1", "signature_verified": True}, b"VER",
                                              trust_authority=self.authority, required_audience=AUD,
                                              execution_binding=BIND, now=NOW)

    def test_invalid_signature_from_authority_rejected(self):
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(ccred=b"FORGED")

    def test_authority_outage_rejected(self):
        authority = FakeTrustAuthority({b"CTRL": self.c, b"VER": self.v}, verify_error=RuntimeError("issuer unavailable"))
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=authority)

    def test_wrong_audience_rejected(self):
        bad = ident("independent_reviewer", "verifier-1", "org-independent-review", independent_from=["controller-1"])
        bad = ai.VerifiedIdentity(**{**bad.__dict__, "audience": "other-service"})
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_expired_credential_rejected(self):
        bad = ai.VerifiedIdentity(**{**self.v.__dict__, "credential_expires_at": dt.datetime(2026, 12, 30, 11, 59, 59, tzinfo=dt.timezone.utc)})
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_not_yet_valid_credential_rejected(self):
        bad = ai.VerifiedIdentity(**{**self.v.__dict__, "credential_not_before": dt.datetime(2026, 12, 30, 12, 0, 1, tzinfo=dt.timezone.utc)})
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_unauthorised_capability_rejected(self):
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": self.v}, capability_ok=False))

    def test_untrusted_independence_rejected(self):
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": self.v}, independence_ok=False))

    def test_same_subject_rejected(self):
        bad = ident("independent_reviewer", "controller-1", "org-independent-review", independent_from=["controller-1"])
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_same_organisation_rejected(self):
        bad = ident("independent_reviewer", "verifier-1", "org-engineering", independent_from=["controller-1"])
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_missing_independent_from_rejected(self):
        bad = ident("independent_reviewer", "verifier-1", "org-independent-review", independent_from=[])
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_execution_binding_mismatch_rejected(self):
        bad = ai.VerifiedIdentity(**{**self.v.__dict__, "execution_binding": "sha256:" + "b" * 64})
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))

    def test_naive_datetime_rejected(self):
        bad = ai.VerifiedIdentity(**{**self.v.__dict__, "credential_not_before": dt.datetime(2026, 12, 30, 11, 0)})
        with self.assertRaises(ai.IdentityBindingError):
            self.verify(authority=FakeTrustAuthority({b"CTRL": self.c, b"VER": bad}))


if __name__ == "__main__":
    unittest.main()
