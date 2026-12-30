"""Fail-closed verification of a published GitHub blob against expected bytes."""
from __future__ import annotations
import base64, binascii, hashlib


class PublicationVerificationError(RuntimeError):
    pass


def _git_blob_id(data: bytes, digest_length: int) -> str:
    header = b"blob " + str(len(data)).encode("ascii") + b"\0"
    if digest_length == 40:
        return hashlib.sha1(header + data).hexdigest()
    if digest_length == 64:
        return hashlib.sha256(header + data).hexdigest()
    raise PublicationVerificationError("unsupported Git blob identity length")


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
    manifest_sha = entry["sha"]
    if len(manifest_sha) not in (40, 64) or any(ch not in "0123456789abcdef" for ch in manifest_sha):
        raise PublicationVerificationError("manifest blob identity is not canonical lowercase hex")
    # Local content-derived Git identity is the authority; never trust a self-consistent remote id alone.
    computed_sha = _git_blob_id(bytes(expected_bytes), len(manifest_sha))
    if computed_sha != manifest_sha:
        raise PublicationVerificationError("manifest blob identity does not match expected content")
    try:
        status, blob = client.request("GET", "/repos/" + repository + "/git/blobs/" + manifest_sha)
    except Exception as exc:
        raise PublicationVerificationError("remote blob request failed") from exc
    if status != 200:
        raise PublicationVerificationError("remote blob request returned non-success status")
    if not isinstance(blob, dict) or blob.get("encoding") != "base64" or not isinstance(blob.get("content"), str):
        raise PublicationVerificationError("remote blob response invalid")
    compact = blob["content"].replace("\r", "").replace("\n", "")
    if not compact:
        raise PublicationVerificationError("remote blob content is empty")
    try:
        remote = base64.b64decode(compact, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PublicationVerificationError("remote blob content is not valid base64") from exc
    if remote != bytes(expected_bytes):
        raise PublicationVerificationError("remote blob bytes do not match expected content")
    remote_sha = blob.get("sha")
    if not isinstance(remote_sha, str) or len(remote_sha) not in (40, 64) or any(ch not in "0123456789abcdef" for ch in remote_sha):
        raise PublicationVerificationError("remote blob identity is not canonical lowercase hex")
    if remote_sha != manifest_sha:
        raise PublicationVerificationError("remote blob identity does not match tree entry")
    computed_remote_sha = _git_blob_id(remote, len(remote_sha))
    if computed_remote_sha != manifest_sha:
        raise PublicationVerificationError("content-derived remote blob identity does not match manifest")
    return {
        "verified": True,
        "path": path,
        "manifest_sha": manifest_sha,
        "remote_blob_sha": remote_sha,
        "computed_git_blob_sha": computed_sha,
        "content_derived_remote_sha": computed_remote_sha,
        "bytes": len(remote),
        "sha256": "sha256:" + hashlib.sha256(remote).hexdigest(),
    }


def verify_manifest(client, repository, manifest, expected_files):
    """Verify every expected published file against the remote tree manifest.

    expected_files must be a non-empty mapping of repository path to exact expected bytes.
    Verification is fail-closed and stops at the first mismatch or publish error.
    """
    if not isinstance(expected_files, dict) or not expected_files:
        raise PublicationVerificationError("expected files required")
    results = []
    for path in sorted(expected_files):
        results.append(verify_published_blob(client, repository, manifest, path, expected_files[path]))
    return results
