#!/usr/bin/env python3
"""Independently validate Stage 132 evidence package without executing candidate code."""
import hashlib, json, os, stat, sys, time, urllib.request, zipfile
from pathlib import Path

MANDATORY = ["manifest.json", "source-provenance.json", "test-results.json", "credential-scan.json", "execution-receipt.json", "artifact-manifest.json"]
MAX_BYTES = 20 * 1024 * 1024


def safe_extract_zip(zip_path, dest):
    dest = Path(dest).resolve()
    with zipfile.ZipFile(zip_path) as z:
        infos = z.infolist()
        seen = set()
        if not infos or len(infos) > 100:
            raise ValueError("archive entry count invalid")
        for info in infos:
            name = info.filename
            if name.startswith("/") or ".." in Path(name).parts or name in seen:
                raise ValueError("unsafe or duplicate archive path: " + name)
            seen.add(name)
            mode = info.external_attr >> 16
            if stat.S_ISLNK(mode):
                raise ValueError("symlink entry rejected: " + name)
            if info.file_size > MAX_BYTES or sum(i.file_size for i in infos) > MAX_BYTES:
                raise ValueError("archive exceeds size limit")
            target = (dest / name).resolve()
            if target != dest and dest not in target.parents:
                raise ValueError("archive path escapes destination")
        z.extractall(dest)


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else "evidence.zip")
    out = Path(sys.argv[2] if len(sys.argv) > 2 else "verification-result.json")
    evdir = Path("evidence-in")
    if evdir.exists():
        import shutil; shutil.rmtree(evdir)
    evdir.mkdir()
    safe_extract_zip(src, evdir)
    manifest = json.loads((evdir / "artifact-manifest.json").read_text())
    receipt = json.loads((evdir / "execution-receipt.json").read_text())
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict) or not artifacts:
        raise ValueError("artifact manifest empty")
    for name in MANDATORY:
        if name not in (evdir / name).name or not (evdir / name).is_file():
            raise ValueError("missing mandatory artifact: " + name)
    checks = []
    for name, meta in sorted(artifacts.items()):
        if not isinstance(name, str) or not isinstance(meta, dict):
            raise ValueError("invalid manifest entry")
        p = (evdir / name).resolve()
        if evdir.resolve() not in p.parents or p.is_symlink() or not p.is_file():
            raise ValueError("artifact path unsafe: " + name)
        actual = "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest()
        expected = meta.get("digest")
        if not isinstance(expected, str) or not expected.startswith("sha256:") or len(expected) != 71:
            raise ValueError("invalid expected digest format")
        checks.append({"artifact": name, "expected": expected, "actual": actual, "passed": actual == expected})
    if not checks:
        raise ValueError("no checks produced")
    # Independently confirm original run metadata through GitHub API when credentials are available.
    provenance = {"checked": False, "reason": "no GitHub token in verifier validation job"}
    token = os.environ.get("GH_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = str(receipt.get("run_id", ""))
    if token and repo and run_id.isdigit():
        req = urllib.request.Request("https://api.github.com/repos/%s/actions/runs/%s" % (repo, run_id),
            headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json", "User-Agent": "ergynth-verifier"})
        try:
            run = json.load(urllib.request.urlopen(req, timeout=30))
            ok = run.get("head_sha") == receipt.get("commit") and run.get("path") == ".github/workflows/stage132-trusted-evidence.yml"
            provenance = {"checked": True, "run_id": run_id, "head_sha": run.get("head_sha"), "workflow_path": run.get("path"), "matches": bool(ok)}
            if not ok:
                raise ValueError("original run provenance mismatch")
        except Exception as exc:
            raise ValueError("provenance check failed: " + type(exc).__name__)
    result = {
        "schema": "ergynth.independent-verification-result/v1",
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "original_commit": receipt.get("commit"), "original_run_id": receipt.get("run_id"),
        "original_runner": receipt.get("runner"), "artifact_count": len(checks),
        "mandatory_artifacts_present": True,
        "artifacts_all_digests_valid": bool(checks) and all(c["passed"] for c in checks),
        "checks": checks, "provenance": provenance,
        "policy_revision": "stage143-independent-evidence-v2",
        "note": "Validates archive/file safety, mandatory artifacts, digests and GitHub run provenance; test reproduction still required before production acceptance.",
    }
    out.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps({"verified": result["artifacts_all_digests_valid"], "count": len(checks)}))
    return 0 if result["artifacts_all_digests_valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
