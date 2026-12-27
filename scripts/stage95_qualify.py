"""Stage 95 live qualification: imported repository tests + Genesis V3 executable checkpoint."""
import argparse, json, os, sys, tempfile, time, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import containment, db, repo_execution, repo_intel, genesis_predictive as gp


def qualify_repository(commit):
    paths = ["server/__init__.py", "server/tests/__init__.py", "server/fullstack_templates.py", "server/tests/test_summarise.py"]
    files = {}
    for p in paths:
        with open(os.path.join(ROOT, p), "r", encoding="utf-8") as fh:
            files[p] = fh.read()
    with tempfile.TemporaryDirectory() as td:
        d = db.Database(os.path.join(td, "stage95.db")); d.migrate()
        c = d.connect()
        c.execute("INSERT INTO tenants (id,name) VALUES ('stage95','Stage95')")
        out = repo_intel.import_repository(c, "stage95", "ergynth-imported-snapshot", files,
                                           provider="github", source_url="https://github.com/jayprophit/Ergynth",
                                           commit_sha=commit, docs_ingest=False)
        res = repo_execution.run_repository_tests(c, "stage95", out["repository_id"], commit_sha=commit,
                                                  test_files=["server/tests/test_summarise.py"], timeout=30)
        c.close()
        if hasattr(d, "close"):
            d.close()
    return res


def qualify_genesis(genesis_root, genesis_commit):
    import importlib
    if genesis_root not in sys.path:
        sys.path.insert(0, genesis_root)
    j3 = importlib.import_module("world_model.jepa_v3")
    if getattr(j3, "CHECKPOINT_SCHEMA", None) != gp.CHECKPOINT_SCHEMA:
        raise RuntimeError("pinned Genesis revision lacks executable checkpoint schema")
    j1 = importlib.import_module("world_model.jepa")
    split = j1.unseen_split_for_seed(2026)
    train, test = split["train"], split["test"]
    model = j3.HybridPredictor().fit(train)
    with tempfile.TemporaryDirectory() as td:
        cp = os.path.join(td, "jepa_v3_stage95.json")
        model.save_checkpoint(cp)
        detail = gp.verify_checkpoint(cp)
        samples = [{"obs": r["obs"], "action": r["action"], "next_state": r["next_state"]} for r in test[:40]]
        inference = gp.run_predictive_inference(cp, samples, genesis_root=genesis_root,
                                                 genesis_commit=genesis_commit)
    return {"checkpoint": detail, "inference": inference,
            "upstream_revision": gp.source_provenance(genesis_root, expected_commit=genesis_commit)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--genesis-root", required=True)
    ap.add_argument("--genesis-commit", required=True)
    ap.add_argument("--commit", default=os.environ.get("GITHUB_SHA", "local"))
    ap.add_argument("--output")
    a = ap.parse_args()
    report = {"stage": 95, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "containment": containment.status(), "expenditure_gbp": 0,
              "commit": a.commit, "genesis_commit_claimed": a.genesis_commit,
              "qualified": False}
    try:
        report["repository_execution"] = qualify_repository(a.commit)
        report["genesis_v3"] = qualify_genesis(a.genesis_root, a.genesis_commit)
        ok = (report["containment"].get("os_containment") is True
              and report["repository_execution"].get("passed") is True
              and report["genesis_v3"]["inference"]["evaluation"]["evaluated"] > 0)
        report["qualified"] = bool(ok)
    except Exception as exc:
        report["error"] = type(exc).__name__ + ": " + str(exc)[:400]
        report["traceback"] = traceback.format_exc()[-2000:]
    text = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
    if a.output:
        os.makedirs(os.path.dirname(a.output), exist_ok=True)
        with open(a.output, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
    print(text)
    raise SystemExit(0 if report.get("qualified") is True else 1)


if __name__ == "__main__":
    main()
