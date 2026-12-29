"""Protected Stage 132 reproduction profile. Run on the trusted workflow ref only."""
import ast
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import selectors
import time

MODULES = ("test_stage127_worker_safeguards", "test_stage128_review_consumer",
           "test_stage124_worker_lifecycle", "test_stage124_controller")
SECURITY = ["source-manifest", "credential-scan"]
PROFILE = "stage132-reproduction-v1"
SECRET = re.compile(rb"(api[_-]?key|secret|token|password)\s*[:=]\s*[A-Za-z0-9_\-]{12,}", re.I)


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def inventory(root):
    tests, files = [], {}
    for module in MODULES:
        name = f"server/tests/{module}.py"
        data = (root / name).read_bytes()
        files[name] = digest(data)
        for cls in ast.parse(data).body:
            if isinstance(cls, ast.ClassDef):
                tests.extend(f"server.tests.{module}.{cls.name}.{node.name}" for node in cls.body
                             if isinstance(node, ast.FunctionDef) and node.name.startswith("test_"))
    require(tests and len(tests) == len(set(tests)), "invalid test inventory")
    return sorted(tests), files


def confirm(log, tests):
    require(len(log) <= 2**20 and not SECRET.search(log), "test output limit or credential check failed")
    text = log.decode("utf-8")
    results = re.findall(r"^([\w]+) \(([\w.]+)\) \.\.\. ok$", text, re.M)
    actual = [name if name.endswith("." + method) else name + "." + method for method, name in results]
    require(sorted(actual) == tests and text.rstrip().endswith("\nOK"), "incomplete independent execution")


def reproduce(root, tests):
    image = os.environ["PYTHON_IMAGE"]
    require(re.fullmatch(r"python:3\.12-slim@sha256:[0-9a-f]{64}", image), "pin the Python image")
    name = "erg-" + secrets.token_hex(12)
    cmd = ["docker", "run", "--rm", "--name", name, "--network=none", "--read-only",
           "--user=65534:65534", "--cap-drop=ALL", "--security-opt=no-new-privileges",
           "--memory=1g", "--cpus=2", "--pids-limit=128", "--tmpfs=/tmp:rw,nosuid,nodev,size=256m",
           "--mount", f"type=bind,source={root.resolve()},target=/candidate,readonly",
           "--workdir=/candidate", image, "python", "-B", "-m", "unittest", "-v", *tests]
    log = bytearray()
    deadline = time.monotonic() + 300
    try:
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(proc.stdout, selectors.EVENT_READ)
                    while True:
                        remaining = deadline - time.monotonic()
                        require(remaining > 0 and sel.select(remaining), "test deadline")
                        block = os.read(proc.stdout.fileno(), 65536)
                        if not block:
                            break
                        log.extend(block)
                        require(len(log) <= 2**20, "test output limit")
                require(proc.wait(timeout=max(0, deadline-time.monotonic())) == 0, "failed tests")
                confirm(bytes(log), tests)
            finally:
                if proc.poll() is None:
                    proc.kill()
    finally:
        subprocess.run(["docker", "rm", "-f", name], timeout=20, check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main():
    env = os.environ
    evidence, root = Path("evidence-in"), Path("candidate")
    load = lambda name: json.loads((evidence / name).read_bytes())
    receipt = load("execution-receipt.json")
    report = json.loads(Path("checked.json").read_bytes())
    repo = env["GITHUB_REPOSITORY"]
    require(report["provenance"].get("matches") is True and report["artifacts_all_digests_valid"] is True,
            "unverified provenance")
    require(receipt["repository"] == repo and receipt["exit_status"] == 0 and
            str(receipt["run_id"]) == env["ORIGINAL_RUN"] and str(receipt["run_attempt"]) == env["ORIGINAL_ATTEMPT"] and
            str(receipt["run_id"]) != env["GITHUB_RUN_ID"], "wrong original run")
    hashes = {x["artifact"] for x in report["checks"] if x["passed"]}
    require({"manifest.json","source-provenance.json","test-results.json","credential-scan.json"} <= hashes,
            "incomplete artifact coverage")
    require(receipt["artifact_manifest_digest"] == digest((evidence/"artifact-manifest.json").read_bytes()) and
            receipt["test_digest"] == digest((evidence/"test-results.json").read_bytes()), "receipt mismatch")
    commit = env["CANDIDATE"]
    manifest = load("manifest.json")
    require(manifest["commit"] == receipt["commit"] == commit and manifest["repository"] == repo,
            "candidate mismatch")
    actual = {}
    for path in root.rglob("*"):
        require(not path.is_symlink(), "candidate symlink")
        rel = path.relative_to(root)
        if not path.is_file() or set(rel.parts) & {".git","__pycache__","evidence-out","graphify-out","node_modules"} or path.suffix in (".pyc",".pyo"):
            continue
        data = path.read_bytes()
        actual[rel.as_posix()] = {"bytes":len(data), "digest":digest(data)}
    require(actual == manifest["files"], "source manifest differs")
    tests, files = inventory(Path("trusted"))
    require(inventory(root) == (tests, files), "candidate changed protected tests")
    results = load("test-results.json")
    require(results["passed"] is True and results["tests_run"] == len(tests) and
            load("credential-scan.json")["findings_count"] == 0, "original checks failed")
    reproduce(root, tests)
    binding = json.loads(env["BINDING"])
    require(set(binding) == {"tenant_id","cycle_id","work_item_id","independent_execution_id"} and
            all(isinstance(v,str) and re.fullmatch(r"[A-Za-z0-9_.:-]{1,200}",v) for v in binding.values()),
            "invalid controller identifiers")
    now = dt.datetime.now(dt.timezone.utc)
    passed = lambda ids: [{"id":v, "status":"passed"} for v in ids]
    subject = dict(binding, repository=repo, candidate_commit=commit, git_tree=env["TREE"],
        source_manifest_digest=digest((evidence/"manifest.json").read_bytes()),
        test_suite_digest=digest(canonical(files)),
        acceptance_criteria_digest=digest(canonical([PROFILE, tests, SECURITY, env["PYTHON_IMAGE"]])),
        original_execution_id=env["ORIGINAL_RUN"], evidence_manifest_digest=receipt["artifact_manifest_digest"],
        verification_policy_revision=PROFILE, tests=passed(tests), security=passed(SECURITY), outcome="passed",
        verifier_id="https://github.com/" + env["GITHUB_WORKFLOW_REF"],
        issuer_id="https://token.actions.githubusercontent.com", nonce=secrets.token_hex(24),
        issued_at=now.isoformat(), expires_at=(now+dt.timedelta(hours=1)).isoformat())
    Path("verification-result.json").write_bytes(canonical(subject))


if __name__ == "__main__":
    main()
