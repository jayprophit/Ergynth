"""Fail-closed controller/verifier trust-boundary checks."""
import hashlib, re

_HEX64 = re.compile(r"^[0-9a-f]{64}$")


class TrustBoundaryError(RuntimeError):
    pass


def verify_protected_digest(data, expected_sha256):
    if not isinstance(data, (bytes, bytearray)):
        raise TrustBoundaryError("protected data must be bytes")
    if not isinstance(expected_sha256, str) or not _HEX64.fullmatch(expected_sha256):
        raise TrustBoundaryError("expected digest must be canonical lowercase SHA-256")
    actual = hashlib.sha256(bytes(data)).hexdigest()
    if actual != expected_sha256:
        raise TrustBoundaryError("protected bytes do not match expected digest")
    return {"verified": True, "sha256": actual, "bytes": len(data)}


def verify_identity_separation(controller_id, verifier_id):
    for name, value in (("controller_id", controller_id), ("verifier_id", verifier_id)):
        if not isinstance(value, str) or not value.strip():
            raise TrustBoundaryError(name + " must be a non-empty string")
    controller_id = controller_id.strip()
    verifier_id = verifier_id.strip()
    if controller_id == verifier_id:
        raise TrustBoundaryError("controller and verifier identities must be distinct")
    return {"separated": True, "controller_id": controller_id, "verifier_id": verifier_id}
