"""Production adapter for keyless GitHub artifact attestation verification (Stage 146).

Delegates cryptography to the established GitHub CLI `gh attestation verify`.
No shell interpolation; bounded arguments/time/output; validates protected policy fields.
"""
from __future__ import annotations
import base64, hashlib, json, os, stat, subprocess, selectors, signal, time, io, contextlib, tempfile, shutil
from . import attestation_guard as guard
from pathlib import Path

MAX_SUBJECT = 16 * 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
MAX_EXECUTABLE = 256 * 1024 * 1024


class AttestationError(RuntimeError):
    pass


class AttestationUnavailable(AttestationError):
    pass


def _strict_json(text):
    def _no_dupes(pairs):
        d = {}
        for k, v in pairs:
            if k in d: raise ValueError("duplicate JSON key: " + str(k))
            d[k] = v
        return d
    return json.loads(text, object_pairs_hook=_no_dupes)


def _run_production(argv, timeout, env, fds=()):
    if os.name != "posix":
        raise AttestationUnavailable("bounded subprocess execution unavailable")
    proc = subprocess.Popen(guard.guarded(argv), pass_fds=fds, cwd="/", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            stdin=subprocess.DEVNULL, env=env, start_new_session=True)
    deadline = time.monotonic() + timeout
    output = bytearray()
    total = 0
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ, True)
            sel.register(proc.stderr, selectors.EVENT_READ, False)
            while sel.get_map():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AttestationError("gh attestation verification timed out")
                for key, _ in sel.select(remaining):
                    chunk = os.read(key.fd, min(65536, MAX_OUTPUT - total + 1))
                    if not chunk:
                        sel.unregister(key.fileobj)
                        continue
                    total += len(chunk)
                    if total > MAX_OUTPUT:
                        raise AttestationError("gh output exceeds bound")
                    if key.data:
                        output.extend(chunk)
            proc.wait(timeout=max(0, deadline - time.monotonic()))
            if proc.returncode:
                raise AttestationError("gh attestation verify failed")
            return output.decode("utf-8", errors="strict")
    finally:
        try:
            if proc.returncode is None:
                os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.stdout.close()
        proc.stderr.close()
        proc.wait(timeout=5)


def _run_gh(argv, *, runner, timeout=60, env=None, fds=()):
    if runner is subprocess.run:
        try:
            return _run_production(argv, timeout, env, fds)
        except AttestationError:
            raise
        except Exception as exc:
            raise AttestationError("bounded gh execution failed: " + type(exc).__name__) from exc
    try:
        proc = runner(argv, capture_output=True, text=True, timeout=timeout, env=env)
    except FileNotFoundError:
        raise AttestationUnavailable("gh executable unavailable")
    except subprocess.TimeoutExpired:
        raise AttestationError("gh attestation verification timed out")
    except Exception as exc:
        raise AttestationError("gh execution failed: " + type(exc).__name__)
    out = proc.stdout or ""
    if len(out.encode("utf-8")) > MAX_OUTPUT:
        raise AttestationError("gh output exceeds bound")
    if proc.returncode != 0:
        raise AttestationError("gh attestation verify failed with exit " + str(proc.returncode))
    return out


@contextlib.contextmanager
def _private_gh_home():
    """Create an isolated 0700 HOME for one gh invocation and always remove it."""
    home = tempfile.mkdtemp(prefix="ergynth-gh-home-")
    try:
        os.chmod(home, 0o700)
        yield home
    finally:
        shutil.rmtree(home, ignore_errors=True)


def verify_attestation(subject_path, *, policy, runner=subprocess.run, gh_path=None, env=None):
    """Verify subject bytes with gh CLI and enforce protected policy fields.

    policy must come from protected server configuration:
      repository, signer_workflow (owner/repo/.github/workflows/file.yml),
      signer_revision, allowed_issuers, subject_digest, expected_predicate_type and expected_run_invocation_uri required.
    """
    if not isinstance(policy, dict):
        raise AttestationError("protected policy required")
    for k in ("repository", "signer_workflow", "signer_revision", "subject_digest", "gh_path", "expected_predicate_type", "expected_run_invocation_uri", "gh_sha256"):
        if not isinstance(policy.get(k), str) or not policy.get(k).strip():
            raise AttestationError("policy missing " + k)
    issuers = policy.get("allowed_issuers")
    if not isinstance(issuers, list) or not issuers or any(not isinstance(x, str) or not x for x in issuers):
        raise AttestationError("policy allowed_issuers required")
    runners = policy.get("allowed_runner_environments")
    if not isinstance(runners, list) or not runners or any(not isinstance(x, str) or not x for x in runners):
        raise AttestationError("policy allowed_runner_environments required")
    try:
        data = subject_path if isinstance(subject_path, bytes) else guard.read_subject(subject_path, MAX_SUBJECT)
    except (ValueError, OSError, AttributeError) as exc:
        raise AttestationError("unsafe subject") from exc
    if len(data) > MAX_SUBJECT:
        raise AttestationError("subject exceeds size bound")
    actual_digest = "sha256:" + hashlib.sha256(data).hexdigest()
    if actual_digest != policy["subject_digest"]:
        raise AttestationError("subject digest mismatch")
    repo = policy["repository"]
    signer = policy["signer_workflow"]
    if not signer.startswith(repo + "/"):
        raise AttestationError("signer workflow not in repository")
    gh_path = gh_path or policy["gh_path"]
    if not isinstance(gh_path, str) or not os.path.isabs(gh_path) or not os.path.isfile(gh_path) or os.path.islink(gh_path) or not (os.stat(gh_path).st_mode & 0o111):
        raise AttestationError("trusted gh executable unavailable or not absolute")
    token = (os.environ if env is None else env).get("GH_TOKEN")
    if not token:
        raise AttestationUnavailable("GH_TOKEN unavailable")
    with _private_gh_home() as home:
        clean_env = {"PATH": "/usr/bin:/bin", "GH_TOKEN": token, "HOME": home,
                     "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1"}
        try:
            with contextlib.ExitStack() as stack:
                source = stack.enter_context(guard.regular(gh_path, MAX_EXECUTABLE, executable=True))
                exe = stack.enter_context(guard.sealed(source, MAX_EXECUTABLE,
                                          policy["gh_sha256"].lower(), executable=True))
                sub = stack.enter_context(guard.sealed(io.BytesIO(data), MAX_SUBJECT, actual_digest[7:]))
                argv = [f"/proc/self/fd/{exe}", "attestation", "verify", f"/proc/self/fd/{sub}",
                        "--repo", repo, "--signer-workflow", signer, "--format", "json"]
                out = _run_gh(argv, runner=runner, timeout=60, env=clean_env, fds=(exe, sub))
        except (OSError, AttributeError, ImportError, ValueError) as exc:
            raise AttestationError("sealed verification unavailable or digest mismatch") from exc
    try:
        parsed = _strict_json(out)
    except Exception:
        raise AttestationError("gh output is not valid JSON or contains duplicate keys")
    if not isinstance(parsed, list) or len(parsed) != 1:
        raise AttestationError("gh must return exactly one unambiguous verification result")
    verified = []
    expected_san_prefix = "https://github.com/" + signer + "@"
    expected_repo_uri = "https://github.com/" + repo
    for entry in parsed:
        if not isinstance(entry, dict):
            raise AttestationError("invalid verification entry")
        vr = entry.get("verificationResult")
        if not isinstance(vr, dict) or vr.get("mediaType") != "application/vnd.dev.sigstore.verificationresult+json;version=0.1":
            raise AttestationError("unexpected verification result media type")
        att = entry.get("attestation")
        try:
            payload_b64 = att["bundle"]["dsseEnvelope"]["payload"]
            statement = _strict_json(base64.b64decode(payload_b64, validate=True).decode("utf-8"))
            if statement.get("predicateType") != policy["expected_predicate_type"]:
                raise AttestationError("attestation predicate type mismatch")
        except AttestationError:
            raise
        except Exception:
            raise AttestationError("attestation predicate unavailable or malformed")
        timestamps = vr.get("verifiedTimestamps")
        if not isinstance(timestamps, list) or not timestamps:
            raise AttestationError("missing verified timestamps / transparency evidence")
        cert = (((vr.get("signature") or {}).get("certificate")) if isinstance(vr.get("signature"), dict) else None)
        if not isinstance(cert, dict):
            raise AttestationError("missing signing certificate")
        san = cert.get("subjectAlternativeName")
        if not isinstance(san, str) or not san.startswith(expected_san_prefix):
            raise AttestationError("signer workflow identity mismatch")
        if cert.get("issuer") not in issuers:
            raise AttestationError("untrusted OIDC issuer")
        if cert.get("githubWorkflowSHA") != policy["signer_revision"]:
            raise AttestationError("signer workflow revision mismatch")
        if cert.get("sourceRepositoryURI") != expected_repo_uri or cert.get("githubWorkflowRepository") != repo:
            raise AttestationError("repository identity mismatch")
        if cert.get("runnerEnvironment") not in runners:
            raise AttestationError("runner environment not permitted by policy")
        if cert.get("runInvocationURI") != policy["expected_run_invocation_uri"]:
            raise AttestationError("run invocation identity mismatch")
        verified.append({
            "subject_digest": actual_digest,
            "signer_workflow_uri": san,
            "signer_revision": cert.get("githubWorkflowSHA"),
            "issuer": cert.get("issuer"),
            "certificate_issuer": cert.get("certificateIssuer"),
            "run_invocation_uri": cert.get("runInvocationURI"),
            "runner_environment": cert.get("runnerEnvironment"),
            "verified_timestamps": len(timestamps),
            "verification_result_media_type": vr.get("mediaType"),
        })
    return {"verified": True, "repository": repo, "subject_digest": actual_digest,
            "signer_workflow": signer, "signer_revision": policy["signer_revision"],
            "policy_verified": True, "entries": verified}
