#!/usr/bin/env python3
"""Generate independently collected clean-runner evidence package (Stage 132)."""
import hashlib, json, os, platform, re, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / os.environ.get("STAGE132_OUT", "evidence-out")
OUT.mkdir(parents=True, exist_ok=True)
SECRET = re.compile(r"(api[_-]?key|secret|token|password)\s*[:=]\s*[A-Za-z0-9_\-]{12,}", re.I)
def now(): return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
def sha(data): return "sha256:" + hashlib.sha256(data).hexdigest()
def write(name, obj):
    p = OUT / name; p.write_text(json.dumps(obj, indent=1, sort_keys=True) + "\n"); return p
def run_tests():
    cmd = ["python3", "-m", "unittest", "server.tests.test_stage127_worker_safeguards", "server.tests.test_stage128_review_consumer", "server.tests.test_stage124_worker_lifecycle", "server.tests.test_stage124_controller"]
    started = now(); proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=300); finished = now()
    (OUT / "test-output.log").write_text(proc.stdout + "\n" + proc.stderr)
    status = [x.strip() for x in (proc.stderr or "").splitlines() if x.strip().startswith("Ran ") or x.strip() in ("OK", "FAILED")]
    ran = re.search(r"Ran (\d+) tests?", proc.stderr or "")
    return {"command": " ".join(cmd), "started_at": started, "finished_at": finished, "exit_code": proc.returncode,
            "tests_run": int(ran.group(1)) if ran else 0, "status_lines": status, "passed": proc.returncode == 0}
def main():
    started = now(); repo = os.environ.get("GITHUB_REPOSITORY", "jayprophit/Ergynth")
    sha_commit = os.environ.get("GITHUB_SHA", ""); run_id = os.environ.get("GITHUB_RUN_ID", "local")
    files = {}
    for p in sorted(ROOT.rglob("*")):
        if not p.is_file() or any(part in (".git", "__pycache__", "evidence-out", "graphify-out", "node_modules") for part in p.parts):
            continue
        if p.suffix in (".pyc", ".pyo"): continue
        b = p.read_bytes(); files[p.relative_to(ROOT).as_posix()] = {"digest": sha(b), "bytes": len(b)}
    write("manifest.json", {"schema": "ergynth.evidence.manifest/v1", "generated_at": now(), "repository": repo, "commit": sha_commit,
                            "candidate_revision": sha_commit or "local-uncommitted", "file_count": len(files), "files": files})
    write("source-provenance.json", {"repository": repo, "commit": sha_commit, "runner": os.environ.get("RUNNER_NAME", platform.node()),
                                     "workflow_run": run_id, "workflow_ref": os.environ.get("GITHUB_WORKFLOW_REF", ""), "workspace": str(ROOT)})
    write("environment.json", {"os": platform.platform(), "python": sys.version, "runner_os": os.environ.get("RUNNER_OS", ""),
                               "runner_name": os.environ.get("RUNNER_NAME", ""), "node": os.environ.get("RUNNER_TOOL_CACHE", "")})
    test = run_tests(); write("test-results.json", test)
    scan_text = (OUT / "test-output.log").read_text(errors="replace")
    hits = [m.group(0)[:0] for m in SECRET.finditer(scan_text)]
    write("credential-scan.json", {"scanner": "stage132-regex", "version": "1", "ruleset": SECRET.pattern[:80],
                                   "scope": ["test-output.log"], "executed_at": now(), "exit_code": 0,
                                   "findings_count": len(hits), "findings": ["<redacted>"] * len(hits),
                                   "note": "pattern scanner does not detect every possible secret"})
    write("independent-verification.json", {"status": "not_evaluated", "reason": "separate independent verifier not yet executed"})
    digest_entries = {}
    for p in sorted(OUT.iterdir()):
        if p.name in ("execution-receipt.json", "artifact-manifest.json"): continue
        digest_entries[p.name] = {"digest": sha(p.read_bytes()), "bytes": p.stat().st_size}
    write("artifact-manifest.json", {"generated_at": now(), "artifacts": digest_entries})
    write("execution-receipt.json", {"schema": "ergynth.execution-receipt/v1", "repository": repo, "commit": sha_commit,
        "candidate_revision": sha_commit, "run_id": run_id, "run_attempt": os.environ.get("GITHUB_RUN_ATTEMPT", "1"),
        "runner": os.environ.get("RUNNER_NAME", platform.node()), "workflow": os.environ.get("GITHUB_WORKFLOW", ""),
        "started_at": started, "finished_at": now(), "exit_status": 0 if test["passed"] else 1,
        "test_digest": sha((OUT / "test-results.json").read_bytes()),
        "artifact_manifest_digest": sha((OUT / "artifact-manifest.json").read_bytes())})
    print(json.dumps({"tests_passed": test["passed"], "tests_run": test["tests_run"], "commit": sha_commit, "run_id": run_id}))
    return 0 if test["passed"] else 1
if __name__ == "__main__": raise SystemExit(main())
