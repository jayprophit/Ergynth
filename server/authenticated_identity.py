"""Authenticated controller/verifier identity binding (B163-002).

This module never treats unverified identifier strings as proof of authentication.
Identity evidence must include verified subject, issuer, audience, role, signature
status, validity period, revocation status, authority and exact execution binding.
"""
from __future__ import annotations
import datetime as _dt


class IdentityBindingError(ValueError):
    pass


def _parse_ts(value, name):
    if not isinstance(value, str) or not value.strip():
        raise IdentityBindingError(name + " must be an ISO-8601 timestamp")
    try:
        parsed = _dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            raise ValueError()
        return parsed.astimezone(_dt.timezone.utc)
    except Exception as exc:
        raise IdentityBindingError(name + " must be timezone-aware ISO-8601") from exc


def _verify_identity(identity, *, expected_role, trusted_issuers, required_audience, execution_binding, now):
    if not isinstance(identity, dict):
        raise IdentityBindingError("identity evidence must be an object")
    for key in ("subject", "issuer", "audience", "organisation", "execution_binding", "authority"):
        if not isinstance(identity.get(key), str) or not identity[key].strip():
            raise IdentityBindingError("identity missing " + key)
    roles = identity.get("roles")
    if not isinstance(roles, list) or expected_role not in roles:
        raise IdentityBindingError("identity not authorised for role " + expected_role)
    if expected_role not in identity.get("authority", ""):
        raise IdentityBindingError("identity authority does not include " + expected_role)
    if identity["issuer"] not in set(trusted_issuers):
        raise IdentityBindingError("untrusted identity issuer")
    if identity["audience"] != required_audience:
        raise IdentityBindingError("identity audience mismatch")
    if identity.get("signature_verified") is not True:
        raise IdentityBindingError("identity signature is not verified")
    if identity.get("revoked") is not False:
        raise IdentityBindingError("identity revocation status must be explicitly not revoked")
    if identity["execution_binding"] != execution_binding:
        raise IdentityBindingError("identity execution binding mismatch")
    not_before = _parse_ts(identity.get("credential_not_before"), "credential_not_before")
    expires = _parse_ts(identity.get("credential_expires_at"), "credential_expires_at")
    if expires <= not_before:
        raise IdentityBindingError("credential validity interval invalid")
    if now < not_before or now >= expires:
        raise IdentityBindingError("credential not valid at verification time")
    return {"subject": identity["subject"], "issuer": identity["issuer"],
            "audience": identity["audience"], "organisation": identity["organisation"],
            "role": expected_role, "execution_binding": execution_binding}


def verify_authenticated_separation(controller, verifier, *, trusted_issuers, required_audience,
                                    execution_binding, now=None):
    """Verify authenticated controller and independent verifier identities and separation of duty."""
    if not isinstance(trusted_issuers, (list, tuple, set)) or not trusted_issuers:
        raise IdentityBindingError("trusted issuers must be non-empty")
    now = now or _dt.datetime.now(_dt.timezone.utc)
    if now.tzinfo is None:
        raise IdentityBindingError("verification time must be timezone-aware")
    now = now.astimezone(_dt.timezone.utc)
    c = _verify_identity(controller, expected_role="controller", trusted_issuers=trusted_issuers,
                         required_audience=required_audience, execution_binding=execution_binding, now=now)
    v = _verify_identity(verifier, expected_role="independent_reviewer", trusted_issuers=trusted_issuers,
                         required_audience=required_audience, execution_binding=execution_binding, now=now)
    if c["subject"] == v["subject"]:
        raise IdentityBindingError("controller and verifier subjects must be distinct")
    if c["organisation"] == v["organisation"]:
        raise IdentityBindingError("verifier organisation must be independent of controller organisation")
    independent_from = verifier.get("independent_from")
    if not isinstance(independent_from, list) or c["subject"] not in independent_from:
        raise IdentityBindingError("verifier independent_from evidence missing controller subject")
    if controller.get("signature_verified") is not True or verifier.get("signature_verified") is not True:
        raise IdentityBindingError("signature verification required for both identities")
    return {"separated": True, "controller": c, "verifier": v,
            "execution_binding": execution_binding, "verified_at": now.isoformat()}
