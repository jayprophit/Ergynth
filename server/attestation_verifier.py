"""Production adapter for keyless GitHub artifact attestation verification (Stage 146).

Delegates cryptography to the established GitHub CLI `gh attestation verify`.
No shell interpolation; bounded arguments/time/output; validates protected policy fields.
"""
from __future__ import annotations
import base64, hashlib, json, os, stat, subprocess, selectors, signal, time, tempfile, shutil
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


def _sha256_file(path):
    h = hashlib.sha256(); size = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            size += len(chunk)
            if size > MAX_EXECUTABLE: raise AttestationError("executable exceeds size bound")
            h.update(chunk)
    return h.hexdigest()


def _run_production(argv, timeout, env):
    if os.name != "posix":
        raise AttestationUnavailable("bounded subprocess execution unavailable")
    proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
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
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.stdout.close()
        proc.stderr.close()
        proc.wait(timeout=5)


def _run_gh(argv, *, runner, timeout=60, env=None):
    if runner is subprocess.run:
        try:
            return _run_production(argv, timeout, env)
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


def verify_attestation(subject_path, *, policy, runner=subprocess.run, gh_path=None, env=None):
    """Verify subject bytes with gh CLI and enforce protected policy fields.

    policy must come from protected server configuration:
      repository, signer_workflow (owner/repo/.github/workflows/file.yml),
      signer_revision, allowed_issuers, subject_digest, expected_attestation_predicate optional.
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
    p = Path(subject_path)
    if p.is_symlink() or not p.is_file():
        raise AttestationError("subject file missing or unsafe")
    if p.stat().st_size > MAX_SUBJECT:
        raise AttestationError("subject exceeds size bound")
    with open(p, "rb") as fh:
        data = fh.read(MAX_SUBJECT + 1)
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
    actual_sha = _sha256_file(gh_path)
    if not isinstance(policy.get("gh_sha256"), str) or actual_sha != policy["gh_sha256"].lower():
        raise AttestationError("trusted gh executable digest mismatch")
    clean_env = {"PATH": (env or os.environ).get("PATH", "/usr/bin:/bin"),
                 "GH_TOKEN": (env or os.environ).get("GH_TOKEN", ""),
                 "HOME": (env or os.environ).get("HOME", "/tmp")}
    if not clean_env["GH_TOKEN"]:
        raise AttestationUnavailable("GH_TOKEN unavailable")
    exe_dir = tempfile.mkdtemp(prefix="erg_gh_"); exe_snapshot = os.path.join(exe_dir, "gh")
    try:
        try:
            with open(gh_path, "rb") as source, open(exe_snapshot, "xb") as target:
                copied = 0
                for chunk in iter(lambda: source.read(65536), b""):
                    copied += len(chunk)
                    if copied > MAX_EXECUTABLE:
                        raise AttestationError("executable snapshot exceeds size bound")
                    target.write(chunk)
            os.chmod(exe_snapshot, 0o700)
            if _sha256_file(exe_snapshot) != policy["gh_sha256"].lower():
                raise AttestationError("executable snapshot digest mismatch")
        except Exception:
            shutil.rmtree(exe_dir, ignore_errors=True); raise
        gh_path = exe_snapshot
        argv = [gh_path, "attestation", "verify", str(p), "--repo", repo,
                "--signer-workflow", signer, "--format", "json"]
        out = _run_gh(argv, runner=runner, timeout=60, env=clean_env)
    finally:
        shutil.rmtree(exe_dir, ignore_errors=True)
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
