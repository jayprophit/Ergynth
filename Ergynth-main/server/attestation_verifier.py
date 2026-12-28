"""Production adapter for keyless GitHub artifact attestation verification (Stage 146, hardened Stage 151B).

Delegates signature/transparency verification to the GitHub CLI (`gh attestation verify`), while protecting the
trust boundary around it:

* protected policy schema is canonical here (validated by the keyless-acceptance policy loader too);
* subject bytes are read with pre-allocation bounds and snapshotted into a private 0700/0600 file whose exact
  bytes are re-verified before, during and after execution (no TOCTOU, identical bytes consumed);
* subprocess stdout/stderr are streamed with hard byte bounds and the whole process group is cancelled on
  timeout, cancellation or output-limit violation;
* the gh executable is verified against a pinned sha256 digest and executed through the verified descriptor
  (or re-stat-checked immediately before execution where descriptor execution is unavailable);
* the expected independent run invocation identity is mandatory and supplied by authoritative persisted state;
* verifier and issuer identities are derived from authenticated certificate/provenance claims and must match
  the protected policy identities;
* duplicate JSON keys are rejected in gh output and DSSE attestation payloads.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import selectors
import shutil
import signal
import stat
import subprocess
import tempfile
import time

MAX_SUBJECT = 16 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_STDERR = 1024 * 1024
MAX_EXECUTABLE = 256 * 1024 * 1024
MAX_POLICY_BYTES = 1024 * 1024
DEFAULT_TIMEOUT = 60.0
READ_CHUNK = 65536
KILL_GRACE = 0.5

_DIGEST_RE = re.compile(r"sha256:[0-9a-f]{64}\Z")
_REVISION_RE = re.compile(r"(?:[0-9a-f]{40}|[0-9a-f]{64})\Z")
_REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+\Z")

# Canonical protected policy schema shared by the policy loader, adapter, API and verifier.
PROTECTED_POLICY_FIELDS = (
    "repository",
    "signer_workflow",
    "signer_revision",
    "allowed_issuers",
    "allowed_runner_environments",
    "expected_predicate_type",
    "gh_path",
    "gh_digest",
    "verifier_id",
    "issuer_id",
    "required_tests",
    "required_security",
    "policy_revision",
)
_LIST_FIELDS = ("allowed_issuers", "allowed_runner_environments", "required_tests", "required_security")


class AttestationError(RuntimeError):
    pass


class AttestationUnavailable(AttestationError):
    pass


def _require_str(policy, key):
    value = policy.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AttestationError("policy missing " + key)
    return value


def validate_protected_policy(policy, *, allow_subject_digest: bool = False) -> dict:
    """Validate the canonical protected policy fields. Raises AttestationError on any violation."""
    if not isinstance(policy, dict):
        raise AttestationError("protected policy required")
    allowed = set(PROTECTED_POLICY_FIELDS)
    if allow_subject_digest:
        allowed.add("subject_digest")
    extra = sorted(set(policy) - allowed)
    if extra:
        raise AttestationError("unexpected policy field: " + str(extra[0]))
    for key in PROTECTED_POLICY_FIELDS:
        if key not in policy:
            raise AttestationError("policy missing " + key)
    repo = _require_str(policy, "repository")
    if not _REPO_RE.match(repo):
        raise AttestationError("policy repository invalid")
    signer = _require_str(policy, "signer_workflow")
    if not signer.startswith(repo + "/.github/workflows/") or not signer.endswith((".yml", ".yaml")):
        raise AttestationError("signer workflow not in repository")
    revision = _require_str(policy, "signer_revision")
    if not _REVISION_RE.match(revision):
        raise AttestationError("policy signer_revision invalid")
    for key in _LIST_FIELDS:
        value = policy.get(key)
        if not isinstance(value, list) or not value or any(not isinstance(x, str) or not x.strip() for x in value):
            raise AttestationError("policy " + key + " required")
    _require_str(policy, "expected_predicate_type")
    _require_str(policy, "verifier_id")
    issuer = _require_str(policy, "issuer_id")
    if issuer not in policy["allowed_issuers"]:
        raise AttestationError("policy issuer_id not in allowed_issuers")
    _require_str(policy, "policy_revision")
    gh_path = _require_str(policy, "gh_path")
    if not os.path.isabs(gh_path):
        raise AttestationError("policy gh_path must be absolute")
    if not _DIGEST_RE.match(_require_str(policy, "gh_digest")):
        raise AttestationError("policy gh_digest invalid")
    if allow_subject_digest and not _DIGEST_RE.match(_require_str(policy, "subject_digest")):
        raise AttestationError("policy subject_digest invalid")
    return policy


def _no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + str(key))
        result[key] = value
    return result


def strict_json_loads(raw):
    """Parse JSON rejecting duplicate object keys (F008)."""
    if isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw).decode("utf-8")
    return json.loads(raw, object_pairs_hook=_no_duplicate_keys)


def read_subject_bounded(path, max_bytes: int = MAX_SUBJECT) -> bytes:
    """Read a regular subject file with pre-allocation bounds (F004). Rejects symlinks/hardlinks/growth."""
    p = os.fspath(path)
    try:
        lst = os.lstat(p)
    except OSError:
        raise AttestationError("subject file missing or unsafe")
    if stat.S_ISLNK(lst.st_mode) or not stat.S_ISREG(lst.st_mode):
        raise AttestationError("subject file missing or unsafe")
    if lst.st_size <= 0:
        raise AttestationError("subject file empty")
    if lst.st_size > max_bytes:
        raise AttestationError("subject exceeds size bound")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(p, flags)
    except OSError:
        raise AttestationError("subject file missing or unsafe")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise AttestationError("subject file missing or unsafe")
        if st.st_size <= 0 or st.st_size > max_bytes:
            raise AttestationError("subject exceeds size bound")
        chunks = []
        remaining = int(st.st_size)
        while remaining > 0:
            chunk = os.read(fd, min(READ_CHUNK, remaining))
            if not chunk:
                raise AttestationError("subject truncated during read")
            chunks.append(chunk)
            remaining -= len(chunk)
        if os.read(fd, 1):
            raise AttestationError("subject changed size during read")
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if len(data) != st.st_size:
        raise AttestationError("subject changed size during read")
    return data


def _file_identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_mode)


def _snapshot_subject(data: bytes):
    """Write exact bytes into a private 0700 directory / 0600 file (F002)."""
    tmpdir = tempfile.mkdtemp(prefix="ergynth_attestation_subject_")
    try:
        os.chmod(tmpdir, 0o700)
        snap = os.path.join(tmpdir, "subject.json")
        flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
                 | getattr(os, "O_CLOEXEC", 0))
        fd = os.open(snap, flags, 0o600)
        try:
            view = memoryview(data)
            offset = 0
            while offset < len(view):
                written = os.write(fd, view[offset:offset + READ_CHUNK])
                if written <= 0:
                    raise AttestationError("subject snapshot write failed")
                offset += written
            os.fsync(fd)
        finally:
            os.close(fd)
        return tmpdir, snap
    except Exception:
        shutil.rmtree(tmpdir, ignore_errors=True)
        raise


def _verify_snapshot(snap: str, expected: bytes, expected_identity=None):
    """Re-open the snapshot without following links and verify exact bytes, mode and identity."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(snap, flags)
    except OSError:
        raise AttestationError("subject snapshot unavailable or unsafe")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            raise AttestationError("subject snapshot unsafe")
        if st.st_uid != os.geteuid() or (st.st_mode & 0o077) != 0:
            raise AttestationError("subject snapshot permissions unsafe")
        if st.st_size != len(expected):
            raise AttestationError("subject snapshot size changed")
        identity = _file_identity(st)
        if expected_identity is not None and identity != expected_identity:
            raise AttestationError("subject snapshot modified during verification")
        chunks = []
        remaining = len(expected)
        while remaining > 0:
            chunk = os.read(fd, min(READ_CHUNK, remaining))
            if not chunk:
                raise AttestationError("subject snapshot truncated")
            chunks.append(chunk)
            remaining -= len(chunk)
        if os.read(fd, 1):
            raise AttestationError("subject snapshot grew during verification")
        data = b"".join(chunks)
    finally:
        os.close(fd)
    if not hmac.compare_digest(hashlib.sha256(data).digest(), hashlib.sha256(expected).digest()):
        raise AttestationError("subject snapshot bytes differ from verified subject")
    return identity


def _open_verified_executable(gh_path: str, pinned_digest: str):
    """Open the gh executable without following links and verify its pinned digest (F007)."""
    if not isinstance(gh_path, str) or not os.path.isabs(gh_path):
        raise AttestationError("trusted gh executable path must be absolute")
    if not isinstance(pinned_digest, str) or not _DIGEST_RE.match(pinned_digest):
        raise AttestationError("trusted gh executable digest pin required")
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(gh_path, flags)
    except OSError:
        raise AttestationError("trusted gh executable unavailable or not absolute")
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise AttestationError("trusted gh executable is not a regular file")
        if not (st.st_mode & 0o111):
            raise AttestationError("trusted gh executable is not executable")
        if st.st_size <= 0 or st.st_size > MAX_EXECUTABLE:
            raise AttestationError("trusted gh executable size invalid")
        digest = hashlib.sha256()
        remaining = int(st.st_size)
        while remaining > 0:
            chunk = os.read(fd, min(READ_CHUNK, remaining))
            if not chunk:
                raise AttestationError("trusted gh executable truncated during verification")
            digest.update(chunk)
            remaining -= len(chunk)
        if os.read(fd, 1):
            raise AttestationError("trusted gh executable changed during verification")
        actual = "sha256:" + digest.hexdigest()
        if not hmac.compare_digest(actual, pinned_digest):
            raise AttestationError("trusted gh executable digest mismatch")
        try:
            lst = os.lstat(gh_path)
        except OSError:
            raise AttestationError("trusted gh executable replaced during verification")
        if stat.S_ISLNK(lst.st_mode) or _file_identity(lst) != _file_identity(st):
            raise AttestationError("trusted gh executable replaced during verification")
        try:
            os.lseek(fd, 0, os.SEEK_SET)
        except OSError:
            pass
        return fd, _file_identity(st)
    except Exception:
        os.close(fd)
        raise


def _terminate_tree(proc):
    """Cancel the complete subprocess tree/process group (F009)."""
    pgid = None
    try:
        pid = getattr(proc, "pid", None)
        if pid:
            pgid = os.getpgid(pid)
    except Exception:
        pgid = None
    if pgid is not None:
        try:
            os.killpg(pgid, signal.SIGTERM)
        except Exception:
            pass
    try:
        proc.terminate()
    except Exception:
        pass
    deadline = time.monotonic() + KILL_GRACE
    while time.monotonic() < deadline:
        try:
            if proc.poll() is not None:
                break
        except Exception:
            break
        time.sleep(0.02)
    if pgid is not None:
        try:
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            pass
    try:
        proc.kill()
    except Exception:
        pass


def _stream_fd(fd):
    return fd if isinstance(fd, int) else fd.fileno()


def _stream_process(proc, *, timeout: float = DEFAULT_TIMEOUT, max_stdout: int = MAX_OUTPUT,
                    max_stderr: int = MAX_STDERR):
    """Read stdout/stderr with hard bounds; raise on timeout or limit violation (F003)."""
    deadline = time.monotonic() + timeout
    buffers = {"out": bytearray(), "err": bytearray()}
    limits = {"out": max_stdout, "err": max_stderr}
    selector = selectors.DefaultSelector()
    fd_kind = {}
    for kind, stream in (("out", getattr(proc, "stdout", None)), ("err", getattr(proc, "stderr", None))):
        if stream is None:
            continue
        fd = _stream_fd(stream)
        fd_kind[fd] = kind
        try:
            os.set_blocking(fd, False)
        except Exception:
            pass
        selector.register(fd, selectors.EVENT_READ)
    open_count = len(fd_kind)
    try:
        while open_count > 0:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AttestationError("gh attestation verification timed out")
            events = selector.select(min(remaining, 0.2))
            for key, _ in events:
                fd = key.fd
                kind = fd_kind[fd]
                try:
                    chunk = os.read(fd, READ_CHUNK)
                except BlockingIOError:
                    continue
                except OSError:
                    chunk = b""
                if not chunk:
                    selector.unregister(fd)
                    open_count -= 1
                    continue
                buffers[kind].extend(chunk)
                if len(buffers[kind]) > limits[kind]:
                    raise AttestationError(
                        "gh " + ("stdout" if kind == "out" else "stderr") + " exceeds bound")
            if open_count and proc.poll() is not None and not events:
                break
        remaining = deadline - time.monotonic()
        if proc.poll() is None:
            if remaining <= 0:
                raise AttestationError("gh attestation verification timed out")
            try:
                proc.wait(timeout=max(remaining, 0.01))
            except Exception:
                raise AttestationError("gh attestation verification timed out")
        return bytes(buffers["out"]), bytes(buffers["err"])
    finally:
        try:
            selector.close()
        except Exception:
            pass
        for stream in (getattr(proc, "stdout", None), getattr(proc, "stderr", None)):
            if stream is None:
                continue
            try:
                if not isinstance(stream, int):
                    stream.close()
            except Exception:
                pass


def _launch_default(argv, *, env, exec_fd=None, exec_path=None, pass_fds=()):
    kwargs = dict(stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=env,
                  start_new_session=True, close_fds=True)
    if pass_fds:
        kwargs["pass_fds"] = tuple(pass_fds)
    if exec_path:
        kwargs["executable"] = exec_path
    return subprocess.Popen(argv, **kwargs)


def _run_gh(argv, *, runner=None, timeout: float = DEFAULT_TIMEOUT, env=None,
            launcher=None, max_stdout: int = MAX_OUTPUT, max_stderr: int = MAX_STDERR) -> str:
    """Execute gh with bounded, streamed output and complete process-tree cancellation."""
    if runner is not None:
        try:
            proc = runner(argv, capture_output=True, text=True, timeout=timeout, env=env)
        except FileNotFoundError:
            raise AttestationUnavailable("gh executable unavailable")
        except subprocess.TimeoutExpired:
            raise AttestationError("gh attestation verification timed out")
        except AttestationError:
            raise
        except Exception as exc:
            raise AttestationError("gh execution failed: " + type(exc).__name__)
        out = proc.stdout or ""
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        err = getattr(proc, "stderr", "") or ""
        if isinstance(err, bytes):
            err = err.decode("utf-8", "replace")
        if len(out.encode("utf-8")) > max_stdout:
            raise AttestationError("gh stdout exceeds bound")
        if len(err.encode("utf-8")) > max_stderr:
            raise AttestationError("gh stderr exceeds bound")
        if proc.returncode != 0:
            raise AttestationError("gh attestation verify failed with exit " + str(proc.returncode))
        return out
    launch = launcher or _launch_default
    proc = launch(argv, env=env)
    try:
        out_bytes, _err_bytes = _stream_process(proc, timeout=timeout, max_stdout=max_stdout, max_stderr=max_stderr)
    except BaseException:
        _terminate_tree(proc)
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass
        raise
    returncode = proc.returncode
    if returncode != 0:
        raise AttestationError("gh attestation verify failed with exit " + str(returncode))
    try:
        return out_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise AttestationError("gh output is not valid UTF-8")


def _decode_statement(att, expected_predicate_type):
    if not isinstance(att, dict):
        raise AttestationError("attestation predicate unavailable or malformed")
    try:
        payload_b64 = att["bundle"]["dsseEnvelope"]["payload"]
    except Exception:
        raise AttestationError("attestation predicate unavailable or malformed")
    if not isinstance(payload_b64, str) or not payload_b64:
        raise AttestationError("attestation predicate unavailable or malformed")
    if len(payload_b64) > MAX_OUTPUT * 2:
        raise AttestationError("attestation payload exceeds bound")
    try:
        decoded = base64.b64decode(payload_b64, validate=True)
    except Exception:
        raise AttestationError("attestation predicate unavailable or malformed")
    if len(decoded) > MAX_OUTPUT:
        raise AttestationError("attestation payload exceeds bound")
    try:
        statement = strict_json_loads(decoded)
    except Exception:
        raise AttestationError("attestation predicate unavailable or malformed")
    if not isinstance(statement, dict) or statement.get("predicateType") != expected_predicate_type:
        raise AttestationError("attestation predicate type mismatch")
    return statement


def verify_attestation(subject_path, *, policy, runner=None, env=None, expected_run_invocation_uri=None,
                       subject_bytes=None, timeout: float = DEFAULT_TIMEOUT, launcher=None):
    """Verify subject bytes with gh CLI and enforce the protected policy.

    ``policy`` must come from protected server configuration and contain every field in
    ``PROTECTED_POLICY_FIELDS`` plus ``subject_digest``. ``expected_run_invocation_uri`` is mandatory and must
    come from authoritative persisted state (never from caller-supplied request data).
    """
    validate_protected_policy(policy, allow_subject_digest=True)
    if not isinstance(expected_run_invocation_uri, str) or not expected_run_invocation_uri.strip():
        raise AttestationError("expected run invocation identity required from authoritative state")
    if subject_bytes is not None:
        if not isinstance(subject_bytes, (bytes, bytearray)):
            raise AttestationError("subject bytes invalid")
        data = bytes(subject_bytes)
        if not data or len(data) > MAX_SUBJECT:
            raise AttestationError("subject exceeds size bound" if data else "subject file empty")
    else:
        data = read_subject_bounded(subject_path)
    actual_digest = "sha256:" + hashlib.sha256(data).hexdigest()
    if not hmac.compare_digest(actual_digest, policy["subject_digest"]):
        raise AttestationError("subject digest mismatch")

    repo = policy["repository"]
    signer = policy["signer_workflow"]
    issuers = list(policy["allowed_issuers"])
    runners = list(policy["allowed_runner_environments"])
    gh_path = policy["gh_path"]
    exec_fd = None
    tmpdir = None
    try:
        exec_fd, exec_identity = _open_verified_executable(gh_path, policy["gh_digest"])
        tmpdir, snap = _snapshot_subject(data)
        snap_identity = _verify_snapshot(snap, data)
        argv = [gh_path, "attestation", "verify", snap, "--repo", repo,
                "--signer-workflow", signer, "--format", "json"]
        source_env = env if env is not None else os.environ
        clean_env = {"PATH": source_env.get("PATH", "/usr/bin:/bin"),
                     "GH_TOKEN": source_env.get("GH_TOKEN", ""),
                     "HOME": source_env.get("HOME", "/tmp")}
        if not clean_env["GH_TOKEN"]:
            raise AttestationUnavailable("GH_TOKEN unavailable")
        if runner is not None:
            out = _run_gh(argv, runner=runner, timeout=timeout, env=clean_env)
        else:
            proc_fd_path = "/proc/self/fd/%d" % exec_fd
            if os.path.exists("/proc/self/fd"):
                launch_kwargs = dict(env=clean_env, exec_fd=exec_fd, exec_path=proc_fd_path,
                                     pass_fds=(exec_fd,))
            else:
                # No descriptor execution: re-check the pinned executable immediately before launch.
                try:
                    lst = os.lstat(gh_path)
                except OSError:
                    raise AttestationError("trusted gh executable replaced during verification")
                if stat.S_ISLNK(lst.st_mode) or _file_identity(lst) != exec_identity:
                    raise AttestationError("trusted gh executable replaced during verification")
                launch_kwargs = dict(env=clean_env, exec_path=gh_path)
            out = _run_gh(argv, runner=None, timeout=timeout, env=clean_env,
                          launcher=lambda a, env=None: _launch_default(a, env=env, **launch_kwargs))
        # The snapshot must be byte-identical after execution (no mid-run replacement).
        _verify_snapshot(snap, data, expected_identity=snap_identity)
    finally:
        if exec_fd is not None:
            try:
                os.close(exec_fd)
            except OSError:
                pass
        if tmpdir is not None:
            shutil.rmtree(tmpdir, ignore_errors=True)

    try:
        parsed = strict_json_loads(out)
    except Exception:
        raise AttestationError("gh output is not valid JSON or contains duplicate keys")
    if not isinstance(parsed, list) or not parsed:
        raise AttestationError("gh returned no verification results")

    expected_san_prefix = "https://github.com/" + signer + "@"
    expected_repo_uri = "https://github.com/" + repo
    verified = []
    identities = set()
    for entry_payload in parsed:
        if not isinstance(entry_payload, dict):
            raise AttestationError("invalid verification entry")
        vr = entry_payload.get("verificationResult")
        if (not isinstance(vr, dict)
                or vr.get("mediaType") != "application/vnd.dev.sigstore.verificationresult+json;version=0.1"):
            raise AttestationError("unexpected verification result media type")
        _decode_statement(entry_payload.get("attestation"), policy["expected_predicate_type"])
        timestamps = vr.get("verifiedTimestamps")
        if not isinstance(timestamps, list) or not timestamps:
            raise AttestationError("missing verified timestamps / transparency evidence")
        signature = vr.get("signature")
        cert = signature.get("certificate") if isinstance(signature, dict) else None
        if not isinstance(cert, dict):
            raise AttestationError("missing signing certificate")
        san = cert.get("subjectAlternativeName")
        if not isinstance(san, str) or not san.startswith(expected_san_prefix) or "@" not in san:
            raise AttestationError("signer workflow identity mismatch")
        if cert.get("issuer") not in issuers:
            raise AttestationError("untrusted OIDC issuer")
        if cert.get("githubWorkflowSHA") != policy["signer_revision"]:
            raise AttestationError("signer workflow revision mismatch")
        if cert.get("sourceRepositoryURI") != expected_repo_uri or cert.get("githubWorkflowRepository") != repo:
            raise AttestationError("repository identity mismatch")
        if cert.get("runnerEnvironment") not in runners:
            raise AttestationError("runner environment not permitted by policy")
        if cert.get("runInvocationURI") != expected_run_invocation_uri:
            raise AttestationError("run invocation identity mismatch")
        # F011: verifier/issuer identities are derived from authenticated certificate claims and must
        # correspond exactly to the protected identities.
        if san != policy["verifier_id"]:
            raise AttestationError("certificate signer identity does not match protected verifier identity")
        if cert.get("issuer") != policy["issuer_id"]:
            raise AttestationError("certificate issuer does not match protected issuer identity")
        identities.add((san, cert.get("issuer"), cert.get("githubWorkflowSHA"),
                        cert.get("runInvocationURI"), cert.get("runnerEnvironment"),
                        cert.get("certificateIssuer")))
        verified.append({
            "subject_digest": actual_digest,
            "signer_workflow_uri": san,
            "verifier_id": san,
            "issuer_id": cert.get("issuer"),
            "signer_revision": cert.get("githubWorkflowSHA"),
            "issuer": cert.get("issuer"),
            "certificate_issuer": cert.get("certificateIssuer"),
            "run_invocation_uri": cert.get("runInvocationURI"),
            "runner_environment": cert.get("runnerEnvironment"),
            "verified_timestamps": len(timestamps),
            "verification_result_media_type": vr.get("mediaType"),
        })
    if len(identities) != 1:
        raise AttestationError("inconsistent authenticated identities across attestations")
    verifier_id, issuer_id, revision, run_uri, runner_env, cert_issuer = next(iter(identities))
    return {
        "verified": True,
        "repository": repo,
        "subject_digest": actual_digest,
        "signer_workflow": signer,
        "signer_revision": revision,
        "policy_verified": True,
        "policy_revision": policy["policy_revision"],
        "verifier_id": verifier_id,
        "issuer_id": issuer_id,
        "identities_certificate_derived": True,
        "run_invocation_uri": run_uri,
        "runner_environment": runner_env,
        "certificate_issuer": cert_issuer,
        "attestation_count": len(verified),
        "entries": verified,
    }
