#!/usr/bin/env python3
"""Stage 163: reconcile Stage 162 evidence lineage against authoritative GitHub state."""
import base64, io, json, os, time, urllib.error, urllib.request, zipfile
from pathlib import Path

REPO = "jayprophit/Ergynth"
TOKEN = os.environ.get("GITHUB_TOKEN", "")
CTRL_RUN = 52690840748
VER_RUN = 52691287158
CI_RUN = 52690881700
REQUESTED_CANDIDATE = "0caf4fb6e177ab224478de7d93f2d98d2d4ad30c5b1e233b1340ab4132be73ee"
REQUESTED_TREE = "d23581a1da7194a8afa6660507bc8a3c348889413a6592dc24a8e467bebd16b2"
BASE = "3ba5e9d3b5f3d125f5c7bc497657d160bc7057ee21b96ce6895a0a75da69ca5e"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def api_url(url, raw=False):
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + TOKEN, "Accept": "application/vnd.github+json", "User-Agent": "ergynth-stage163"})
    try:
        with urllib.request.build_opener(_NoRedirect).open(req, timeout=120) as resp:
            data = resp.read()
    except urllib.error.HTTPError as exc:
        if exc.code not in (301, 302, 303, 307, 308) or not exc.headers.get("Location"):
            raise
        grant = urllib.request.Request(exc.headers["Location"], headers={"User-Agent": "ergynth-stage163"})
        with urllib.request.urlopen(grant, timeout=120) as resp:
            data = resp.read()
    return data if raw else json.loads(data.decode())


def api(path, raw=False):
    return api_url("https://api.github.com" + path, raw)


def artifact(run_id, name):
    arts = api("/repos/" + REPO + "/actions/runs/" + str(run_id) + "/artifacts")["artifacts"]
    a = next(x for x in arts if x["name"] == name)
    return zipfile.ZipFile(io.BytesIO(api_url(a["archive_download_url"], raw=True)))

ctrl = artifact(CTRL_RUN, "stage162-autonomous-cycle-evidence")
res = json.loads(ctrl.read("stage162-autonomous-cycle-2-result.json"))
ver = artifact(VER_RUN, "stage162-independent-verification")
vres = json.loads(ver.read("stage162-independent-verification.json"))
branch = api("/repos/" + REPO + "/git/ref/heads/" + res["branch"])["object"]["sha"]
commit = api("/repos/" + REPO + "/git/commits/" + REQUESTED_CANDIDATE)
tree = (commit.get("tree") or {}).get("sha")
parents = [p["sha"] for p in commit.get("parents", [])]
main_sha = api("/repos/" + REPO + "/git/ref/heads/main")["object"]["sha"]
compare = api("/repos/" + REPO + "/compare/" + BASE + "..." + main_sha)
ci = api("/repos/" + REPO + "/actions/runs/" + str(CI_RUN))
evidence_content = api("/repos/" + REPO + "/contents/docs/evidence/stage162-autonomous-cycle-2-v2-qualified.json")
evidence_doc = json.loads(base64.b64decode(evidence_content["content"]).decode())
try:
    main_prod = api("/repos/" + REPO + "/contents/server/trust_boundary.py")
    production_integrated = isinstance(main_prod, dict) and bool(main_prod.get("sha"))
except Exception:
    production_integrated = False
checks = {
    "candidate_matches_controller_result": res["commit_sha"] == REQUESTED_CANDIDATE,
    "candidate_matches_requested": REQUESTED_CANDIDATE == "0caf4fb6e177ab224478de7d93f2d98d2d4ad30c5b1e233b1340ab4132be73ee",
    "tree_matches": res["tree_sha"] == REQUESTED_TREE and tree == REQUESTED_TREE,
    "parent_is_qualified_base": res["base_commit"] == BASE and BASE in parents,
    "branch_head_matches_candidate": branch == REQUESTED_CANDIDATE,
    "independent_verifier_all_checks_true": vres.get("verified") is True and all(vres.get("checks", {}).values()),
    "ci_success_for_candidate": ci.get("conclusion") == "success" and ci.get("head_sha") == REQUESTED_CANDIDATE,
    "evidence_doc_matches_candidate": evidence_doc.get("candidate_commit") == REQUESTED_CANDIDATE and evidence_doc.get("qualified") is True,
    "base_is_ancestor_of_current_main": compare.get("status") in ("ahead", "identical"),
    "production_main_integrated": production_integrated,
}
result = {
    "schema": "ergynth.stage163.evidence-reconciliation/1",
    "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "controller_run": CTRL_RUN, "verifier_run": VER_RUN, "ci_run": CI_RUN,
    "candidate_commit": REQUESTED_CANDIDATE, "tree_sha": REQUESTED_TREE, "base_commit": BASE,
    "current_main_sha": main_sha, "branch_head": branch, "parents": parents,
    "compare_status": compare.get("status"),
    "checks": checks,
    "lineage_reconciled": all(v for k, v in checks.items() if k != "production_main_integrated"),
    "production_integrated": production_integrated,
    "production_integration_blocker": None if production_integrated else "Qualified Stage 162 candidate files are not yet integrated into current production main; candidate qualification must not be conflated with production integration.",
    "trust_boundary_note": "verify_identity_separation currently enforces distinct non-empty claimed identifiers; binding to authenticated identity evidence remains a separate follow-up requirement.",
    "spend_gbp": 0,
}
Path("stage163-evidence-reconciliation.json").write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps(result, indent=1, sort_keys=True))
raise SystemExit(0 if result["lineage_reconciled"] else 1)
