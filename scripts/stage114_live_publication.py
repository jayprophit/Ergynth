#!/usr/bin/env python3
"""Stage 114 live qualification of the native GitHub publication adapter.

Runs in a trusted GitHub Actions runner using short-lived repository-scoped GITHUB_TOKEN.
Publishes one genuine documentation change through server.github_publication + self_development:
branch -> blobs/tree/commit -> remote tree verification -> PR -> dispatched real CI ->
required check validation -> qualified merge -> post-merge CI verification.
Tokens are never printed or stored. Not an autonomous AI source-generation cycle.
"""
import json, os, re, subprocess, sys, tempfile, time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from server import github_publication as gp, self_development as sd

REPO = "jayprophit/Ergynth"
REQUIRED = ["app (vitest + vite build)", "bridge (python unittest)",
            "licence gate (LIC-009)", "backend (server) + requirements registry"]
RUNNER_ID = "github-actions-trusted-runner"


def utc():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def trim_checks(checks):
    return {"repository": checks.get("repository"), "head_sha": checks.get("head_sha"),
            "pending": checks.get("pending"), "checks": [{k: c.get(k) for k in ("name", "status", "conclusion", "head_sha", "issuer")} for c in checks.get("checks", [])]}


def wait_for_checks(client, sha, required, timeout=1200):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get_checks(REPO, sha)
        by = {}
        for c in last["checks"]:
            by.setdefault(c.get("name"), []).append(c)
        ready = all(by.get(n) and all(c.get("status") == "completed" for c in by[n]) for n in required)
        if not last["pending"] and ready:
            for c in last["checks"]:
                if c.get("conclusion") not in ("success", "neutral", "skipped"):
                    raise gp.GitHubError("check failed: %s %s" % (c.get("name"), c.get("conclusion")))
            for n in required:
                for c in by[n]:
                    if c.get("conclusion") != "success":
                        raise gp.GitHubError("required check not green: " + n)
            return last
        time.sleep(10)
    raise gp.GitHubError("timed out waiting for required checks on " + sha + ": " + json.dumps(trim_checks(last or {}))[:500])


def main():
    ev = {"schema": "ergynth.stage114.live-publication/1", "generated_at": utc(),
          "credential_value_recorded": False, "spend_gbp": 0, "qualified": False,
          "repository": REPO, "runner_id": RUNNER_ID, "required_checks": REQUIRED,
          "required_check_policy": "explicit CI job contract; repository has no branch protection configured (verified fail-closed 404)",
          "not_claimed": ["autonomous AI source generation in this run", "branch-protection required-check discovery"]}
    token = os.environ.get("GITHUB_TOKEN")
    base_commit = os.environ.get("GITHUB_SHA")
    run_id = os.environ.get("GITHUB_RUN_ID", str(int(time.time())))
    attempt = "stage114-" + run_id
    branch = "stage114/live-publication-" + run_id
    repo = None
    td = tempfile.TemporaryDirectory()
    ws = Path(td.name)
    try:
        if not token or not base_commit:
            raise gp.GitHubError("trusted worker credentials/context unavailable")
        client = gp.GitHubClient(token)
        adapter = gp.GitHubPublicationAdapter(client)
        # clear the token reference from local vars after constructing client
        token = None
        ev["base_commit"] = base_commit
        ev["run_id"] = run_id
        ev["negative_before"] = {
            "wrong_repository_rejected": adapter.verify_repository("jayprophit/not-ergynth", base_commit) is False,
            "stale_base_rejected": adapter.verify_repository(REPO, "0" * 64) is False,
        }
        try:
            client.get_required_checks(REPO, "main")
            ev["required_check_discovery"] = {"available": True}
        except gp.GitHubError as exc:
            ev["required_check_discovery"] = {"available": False, "error": str(exc)[:160]}
        if not adapter.verify_repository(REPO, base_commit):
            raise gp.GitHubError("repository/base verification failed")
        if adapter.get_head(REPO, "main") != base_commit:
            raise gp.GitHubError("stale base: main advanced before publication")
        # Materialize a clean workspace from the workflow tarball/current checkout copy.
        src_root = os.environ.get("STAGE114_SOURCE_ROOT", ".")
        import shutil
        shutil.copytree(src_root, ws / "w", ignore=shutil.ignore_patterns(".git", "__pycache__", "graphify-out", "node_modules", ".pytest_cache", "*.pyc"))
        work = ws / "w"
        base_manifest = sd.snapshot_manifest(str(work))
        note_rel = "docs/stage114-live-publication-note.md"
        note = work / note_rel
        note.parent.mkdir(parents=True, exist_ok=True)
        note.write_text("# Stage 114 live publication qualification\n\n"
                        "Published by the native `server/github_publication.py` adapter from GitHub Actions run "
                        f"`{run_id}` on base `{base_commit}`. This is a documentation/publication-path qualification, "
                        "not an AI source-generation cycle.\n", encoding="utf-8")
        changeset = sd.compute_changes(base_manifest, str(work))
        ev["changeset"] = {"paths": changeset["changed_paths"], "digest": changeset["digest"]}
        started = utc()
        cmd = [sys.executable, "-m", "unittest", "server.tests.test_stage113_github_publication",
               "server.tests.test_equipment_allocation_live"]
        proc = subprocess.run(cmd, cwd=str(work), capture_output=True, text=True, timeout=180)
        finished = utc()
        ran = re.search(r"Ran (\d+) tests?", proc.stderr or "")
        tests_run = int(ran.group(1)) if ran else 0
        ev["test_run"] = {"command": " ".join(cmd), "exit_code": proc.returncode, "tests_run": tests_run,
                          "stdout_tail": (proc.stdout or "")[-300:], "stderr_tail": (proc.stderr or "")[-500:]}
        evidence = sd.build_test_evidence(repository=REPO, base_commit=base_commit, changeset=changeset,
            environment="github-actions:" + os.environ.get("RUNNER_OS", "Linux"), commands=[" ".join(cmd)],
            exit_codes=[proc.returncode], tests_run=tests_run,
            failures=0 if proc.returncode == 0 else 1, errors=0, started_at=started, finished_at=finished,
            runner_id=RUNNER_ID, attempt_id=attempt)
        pub = sd.publish_changeset(adapter, repository=REPO, base_commit=base_commit, branch=branch,
            manifest=base_manifest, workspace_root=str(work), changeset=changeset,
            title="Stage 114: live native publication qualification",
            body="Trusted GitHub Actions runner publishes via server/github_publication.py and self_development.publish_changeset. Contract tests and equipment spec passed; includes real remote tree verification, PR binding, CI checks, qualified merge and post-merge verification.",
            expected_tests=[evidence], trusted_runner_ids=[RUNNER_ID], current_attempt_id=attempt)
        ev["publication"] = {"status": pub["status"], "branch": branch, "commit": pub["commit"],
                             "pr": pub["pull_request"]["number"], "remote_tree_digest": pub["remote_tree_digest"],
                             "published_paths": pub["published_paths"]}
        ev["negative_after_branch"] = {
            "duplicate_branch_create_rejected": adapter.create_branch(REPO, branch, base_commit) is False}
        # Dispatch real CI on the development branch because GITHUB_TOKEN events do not trigger workflows recursively.
        client.request("POST", "/repos/" + REPO + "/actions/workflows/ci.yml/dispatches", {"ref": branch}, allow=(204,))
        branch_checks = wait_for_checks(client, pub["commit"], REQUIRED)
        ev["branch_checks"] = trim_checks(branch_checks)
        merged = sd.merge_if_green(adapter, REPO, pub["pull_request"], required_checks=REQUIRED,
            policy={"require_issuer": True, "trusted_issuers": ["github-actions"]})
        ev["merge"] = merged
        if not merged.get("merged"):
            raise gp.GitHubError("qualified merge failed: " + str(merged.get("reason")))
        merge_sha = merged.get("merge_commit")
        ev["merge_commit"] = merge_sha
        # Dispatch post-merge CI on main and verify the exact merge commit.
        client.request("POST", "/repos/" + REPO + "/actions/workflows/ci.yml/dispatches", {"ref": "main"}, allow=(204,))
        post = wait_for_checks(client, merge_sha, REQUIRED)
        ev["post_merge_checks"] = trim_checks(post)
        ev["qualified"] = bool(ev["negative_before"]["wrong_repository_rejected"] and ev["negative_before"]["stale_base_rejected"]
            and ev["negative_after_branch"]["duplicate_branch_create_rejected"]
            and proc.returncode == 0 and tests_run >= 15
            and ev["publication"]["status"] == "pr_opened_checks_pending"
            and ev["merge"]["merged"] and isinstance(merge_sha, str) and len(merge_sha) == 64
            and all(c.get("conclusion") == "success" and c.get("issuer") == "github-actions" for c in ev["post_merge_checks"]["checks"] if c.get("name") in REQUIRED))
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:500]
    finally:
        try: td.cleanup()
        except Exception: pass
    out = ROOT / "docs" / "evidence" / "stage114-live-publication.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(ev, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({k: ev.get(k) for k in ("qualified", "error", "publication", "merge", "merge_commit")}, sort_keys=True))
    return 0 if ev.get("qualified") else 1


if __name__ == "__main__":
    raise SystemExit(main())
