"""Authenticated controller/verifier identity binding (B163-002).

Trust is delegated to an explicitly supplied TrustAuthority adapter. Caller-supplied
boolean flags such as signature_verified, revoked or claimed organisation strings are
never accepted as proof. The authority must verify credentials cryptographically,
enforce issuer/audience/validity/revocation, authorise capabilities and evaluate
reviewer independence from authoritative policy.
"""
from __future__ import annotations
import datetime as _dt
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class IdentityBindingError(ValueError):
    pass


@dataclass(frozen=True)
class VerifiedIdentity:
    subject: str
    issuer: str
    audience: str
    organisation: str
    roles: tuple[str, ...]
    capabilities: tuple[str, ...]
    credential_id: str
    execution_binding: str
    credential_not_before: _dt.datetime
    credential_expires_at: _dt.datetime
    independent_from: tuple[str, ...] = ()


@runtime_checkable
class TrustAuthority(Protocol):
    """Trusted verification boundary supplied by configured identity infrastructure."""

    def verify_credential(self, credential: bytes, *, required_audience: str,
                          execution_binding: str, now: _dt.datetime) -> VerifiedIdentity:
        """Cryptographically verify credential, trusted issuer, validity, revocation and execution binding."""

    def authorize_capability(self, identity: VerifiedIdentity, capability: str,
                             execution_binding: str) -> bool:
        """Authorise capability from trusted policy, not from caller claims."""

    def verify_independence(self, controller: VerifiedIdentity, verifier: VerifiedIdentity,
                            execution_binding: str) -> bool:
        """Evaluate separation-of-duty and organisational/operational independence from trusted policy."""


def _utc(value, name):
    if not isinstance(value, _dt.datetime) or value.tzinfo is None:
        raise IdentityBindingError(name + " must be timezone-aware datetime")
    return value.astimezone(_dt.timezone.utc)


def _validate_verified(identity, *, expected_role, required_audience, execution_binding, now):
    if not isinstance(identity, VerifiedIdentity):
        raise IdentityBindingError("trust authority must return VerifiedIdentity")
    for name in ("subject", "issuer", "audience", "organisation", "credential_id", "execution_binding"):
        value = getattr(identity, name)
        if not isinstance(value, str) or not value.strip():
            raise IdentityBindingError("verified identity missing " + name)
    if identity.audience != required_audience:
        raise IdentityBindingError("verified identity audience mismatch")
    if identity.execution_binding != execution_binding:
        raise IdentityBindingError("verified identity execution binding mismatch")
    if expected_role not in identity.roles:
        raise IdentityBindingError("verified identity lacks role " + expected_role)
    not_before = _utc(identity.credential_not_before, "credential_not_before")
    expires = _utc(identity.credential_expires_at, "credential_expires_at")
    if expires <= not_before:
        raise IdentityBindingError("credential validity interval invalid")
    if now < not_before or now >= expires:
        raise IdentityBindingError("credential not valid at verification time")
    return not_before, expires


def verify_authenticated_separation(controller_credential, verifier_credential, *, trust_authority,
                                    required_audience, execution_binding, now=None):
    """Verify trusted controller and independent reviewer credentials with separation of duty."""
    if not isinstance(trust_authority, TrustAuthority):
        raise IdentityBindingError("trusted identity authority adapter is required")
    if not isinstance(required_audience, str) or not required_audience.strip():
        raise IdentityBindingError("required audience is required")
    if not isinstance(execution_binding, str) or not execution_binding.strip():
        raise IdentityBindingError("execution binding is required")
    if not isinstance(controller_credential, (bytes, bytearray)) or not isinstance(verifier_credential, (bytes, bytearray)):
        raise IdentityBindingError("signed credential bytes are required for both identities")
    now = now or _dt.datetime.now(_dt.timezone.utc)
    now = _utc(now, "verification time")
    try:
        controller = trust_authority.verify_credential(bytes(controller_credential),
            required_audience=required_audience, execution_binding=execution_binding, now=now)
        verifier = trust_authority.verify_credential(bytes(verifier_credential),
            required_audience=required_audience, execution_binding=execution_binding, now=now)
    except IdentityBindingError:
        raise
    except Exception as exc:
        raise IdentityBindingError("trusted credential verification failed") from exc
    _validate_verified(controller, expected_role="controller", required_audience=required_audience,
                       execution_binding=execution_binding, now=now)
    _validate_verified(verifier, expected_role="independent_reviewer", required_audience=required_audience,
                       execution_binding=execution_binding, now=now)
    for identity, capability in ((controller, "controller:execute"), (verifier, "reviewer:independent_accept")):
        try:
            allowed = trust_authority.authorize_capability(identity, capability, execution_binding)
        except Exception as exc:
            raise IdentityBindingError("trusted capability authorisation failed") from exc
        if allowed is not True:
            raise IdentityBindingError("capability not authorised by trusted authority: " + capability)
    if controller.subject == verifier.subject:
        raise IdentityBindingError("controller and verifier subjects must be distinct")
    if controller.organisation == verifier.organisation:
        raise IdentityBindingError("verifier organisation must differ from controller organisation")
    if controller.subject not in verifier.independent_from:
        raise IdentityBindingError("trusted verifier independence binding missing controller subject")
    try:
        independent = trust_authority.verify_independence(controller, verifier, execution_binding)
    except Exception as exc:
        raise IdentityBindingError("trusted independence evaluation failed") from exc
    if independent is not True:
        raise IdentityBindingError("reviewer independence rejected by trusted authority")
    return {"separated": True, "controller": controller, "verifier": verifier,
            "execution_binding": execution_binding, "verified_at": now.isoformat(),
            "trust_authority": type(trust_authority).__name__}
