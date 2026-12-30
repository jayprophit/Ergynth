"""Fail-closed verification of a published GitHub blob against expected bytes."""
from __future__ import annotations
import base64, binascii, hashlib


class PublicationVerificationError(RuntimeError):
    pass


def verify_published_blob(client, repository, manifest, path, expected_bytes):
    if not isinstance(path, str) or not path or path.startswith("/") or ".." in path.split("/"):
        raise PublicationVerificationError("invalid published path")
    if not isinstance(expected_bytes, (bytes, bytearray)):
        raise PublicationVerificationError("expected content must be bytes")
    if not isinstance(manifest, dict):
        raise PublicationVerificationError("remote tree manifest unavailable")
    entry = manifest.get(path)
    if not isinstance(entry, dict) or not isinstance(entry.get("sha"), str) or not entry["sha"]:
        raise PublicationVerificationError("published path missing from remote tree manifest")
    _status, blob = client.request("GET", "/repos/" + repository + "/git/blobs/" + entry["sha"])
    if not isinstance(blob, dict) or blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
        raise PublicationVerificationError("remote blob response invalid")
    try:
        remote = base64.b64decode(blob["content"], validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PublicationVerificationError("remote blob content is not valid base64") from exc
    if remote != bytes(expected_bytes):
        raise PublicationVerificationError("remote blob bytes do not match expected content")
    if blob.get("sha") != entry["sha"]:
        raise PublicationVerificationError("remote blob identity does not match tree entry")
    return {
        "verified": True,
        "path": path,
        "manifest_sha": entry["sha"],
        "remote_blob_sha": blob.get("sha"),
        "bytes": len(remote),
        "sha256": "sha256:" + hashlib.sha256(remote).hexdigest(),
    }
