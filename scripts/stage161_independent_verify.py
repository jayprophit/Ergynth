#!/usr/bin/env python3
"""Independent verifier for Stage 161 autonomous cycle 1. Runs separately from the controller."""
import io, json, os, re, subprocess, tarfile, tempfile, time, urllib.request
from pathlib import Path

REPO = "jayprophit/Ergynth"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
BASE = os.environ["VERIFY_BASE"]
BRANCH = os.environ["VERIFY_BRANCH"]
COMMIT = os.environ["VERIFY_COMMIT"]
TREE = os.environ["VERIFY_TREE"]
CI_RUN = os.environ["VERIFY_CI_RUN"]
ALLOWED_FILES = set(os.environ.get("VERIFY_ALLOWED_FILES", "server/publication_verification.py,server/tests/test_stage161_autonomous_cycle.py").split(","))
TEST_MODULES = os.environ.get("VERIFY_TEST_MODULES", "server.tests.test_stage161_autonomous_cycle server.tests.test_stage160_publication_verification").split()

def api(path, raw=False):
    req = urllib.request.Request("https://api.github.com" + path, headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "ergynth-stage161-verifier"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
        return data if raw else json.loads(data.decode())

main_sha = api("/repos/" + REPO + "/git/ref/heads/main")["object"]["sha"]
branch_sha = api("/repos/" + REPO + "/git/ref/heads/" + BRANCH)["object"]["sha"]
commit_obj = api("/repos/" + REPO + "/git/commits/" + COMMIT)
commit_detail = api("/repos/" + REPO + "/commits/" + COMMIT)
files = sorted(f["filename"] for f in commit_detail.get("files", []))
parents = [p["sha"] for p in commit_obj.get("parents", [])]
run_obj = api("/repos/" + REPO + "/actions/runs/" + CI_RUN)
jobs_obj = api("/repos/" + REPO + "/actions/runs/" + CI_RUN + "/jobs?filter=latest&per_page=100")
jobs = [{"name": j.get("name"), "conclusion": j.get("conclusion")} for j in jobs_obj.get("jobs", [])]
checks = {
    "main_unchanged_equals_base": main_sha == BASE,
    "branch_head_equals_commit": branch_sha == COMMIT,
    "commit_tree_equals_expected": (commit_obj.get("tree") or {}).get("sha") == TREE,
    "base_is_parent": BASE in parents,
    "only_allowed_files_changed": set(files) == ALLOWED_FILES,
    "ci_run_success_for_commit": run_obj.get("status") == "completed" and run_obj.get("conclusion") == "success" and run_obj.get("head_sha") == COMMIT,
    "all_ci_jobs_success": bool(jobs) and all(j.get("conclusion") == "success" for j in jobs),
}
with tempfile.TemporaryDirectory() as td:
    blob = api("/repos/" + REPO + "/tarball/" + COMMIT, raw=True)
    with tarfile.open(fileobj=io.BytesIO(blob), mode="r:gz") as tf:
        root = td + "/candidate"
        tf.extractall(td)
        entries = [p for p in Path(td).iterdir() if p.is_dir()]
        if not entries:
            raise SystemExit("candidate tarball empty")
        src = entries[0]
        out = Path(td) / "verifier-output"
        out.mkdir(exist_ok=True)
        proc = subprocess.run([
            "docker", "run", "--rm", "--network", "none", "--read-only", "--memory", "2g", "--pids-limit", "256",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=256m", "-e", "PYTHONDONTWRITEBYTECODE=1", "-e", "HOME=/tmp",
            "-v", str(src) + ":/work:ro", "-v", str(out) + ":/out:rw", "-w", "/work", "python:3.12-slim",
            "sh", "-c", "python3 -m unittest -v " + " ".join(TEST_MODULES) + " > /out/tests.log 2>&1; echo $? > /out/exit.txt"
        ], capture_output=True, text=True, timeout=300)
        log = (out / "tests.log").read_text(errors="replace") if (out / "tests.log").exists() else proc.stderr
        exit_code = int((out / "exit.txt").read_text().strip()) if (out / "exit.txt").exists() else 1
        # Independent security scan over changed files at the exact published commit.
        patterns = [r"ghp_[A-Za-z0-9]{20,}", r"github_pat_[A-Za-z0-9_]{20,}", r"sk-[A-Za-z0-9]{20,}", r"-----BEGIN [A-Z ]*PRIVATE KEY-----", r"AKIA[0-9A-Z]{16}", r"xox[baprs]-[A-Za-z0-9-]{10,}", r"AIza[0-9A-Za-z_-]{35}"]
        hits = []
        scanned = {}
        for rel in sorted(ALLOWED_FILES):
            p = src / rel
            text = p.read_text(errors="replace")
            scanned[rel] = len(text.encode())
            for pat in patterns:
                if re.search(pat, text):
                    hits.append({"file": rel, "pattern": pat})
    checks["docker_tests_passed"] = exit_code == 0 and "Ran " in log and log.rstrip().endswith("OK")
    checks["security_scan_clean"] = not hits
    result = {
        "schema": "ergynth.stage161.independent-verification/1",
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "repository": REPO, "base_commit": BASE, "branch": BRANCH, "commit_sha": COMMIT, "tree_sha": TREE,
        "changed_files": files, "parents": parents,
        "ci_run": {"id": int(CI_RUN), "status": run_obj.get("status"), "conclusion": run_obj.get("conclusion"), "jobs": jobs},
        "docker_tests": {"exit_code": exit_code, "log_excerpt": log[-2000:]},
        "security_scan": {"patterns": len(patterns), "scanned_bytes": scanned, "hits": hits},
        "checks": checks,
        "verified": all(checks.values()),
    }
    Path("stage161-independent-verification.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
    print(json.dumps(result, indent=1, sort_keys=True))
    raise SystemExit(0 if result["verified"] else 1)
