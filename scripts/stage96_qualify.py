"""Stage 96 live qualification: canonical Genesis restored checkpoint + benchmark + Ergynth adapter."""
import argparse, json, os, sys, tempfile, time, traceback
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from server import genesis_predictive as gp, predictive_benchmark as pb

CANONICAL = "6ca94ba74d3d509bcb7a83a0235bc7e7443f48f4"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--genesis-root", required=True)
    ap.add_argument("--genesis-commit", default=CANONICAL)
    ap.add_argument("--output")
    a = ap.parse_args()
    report = {"stage": 96, "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "expenditure_gbp": 0, "canonical_genesis_commit": a.genesis_commit, "qualified": False}
    try:
        provenance = gp.source_provenance(a.genesis_root, expected_commit=a.genesis_commit)
        report["genesis_canonical_provenance"] = provenance
        # Generate an executable checkpoint using the restored canonical loader and exercise Ergynth adapter.
        import importlib
        if a.genesis_root not in sys.path: sys.path.insert(0, a.genesis_root)
        j3 = importlib.import_module("world_model.jepa_v3")
        j1 = importlib.import_module("world_model.jepa")
        split = j1.unseen_split_for_seed(2026)
        model = j3.HybridPredictor().fit(split["train"])
        with tempfile.TemporaryDirectory() as td:
            cp = os.path.join(td, "canonical_stage96.json")
            model.save_checkpoint(cp)
            samples = [{"obs": r["obs"], "action": r["action"], "next_state": r["next_state"]} for r in split["test"][:20]]
            inference = gp.run_predictive_inference(cp, samples, genesis_root=a.genesis_root,
                                                     genesis_commit=a.genesis_commit)
        report["adapter_inference"] = {"integrity": inference["integrity"], "provenance": inference["provenance"],
                                       "evaluation": inference["evaluation"], "resource": inference["resource"],
                                       "distribution_schema": inference["distribution_schema"],
                                       "advisory_only": inference["advisory_only"]}
        report["benchmark"] = pb.run_benchmark(a.genesis_root, list(range(2026, 2046)), list(range(2046, 2051)))
        report["qualified"] = bool(
            inference["provenance"]["verified_commit"] == a.genesis_commit
            and inference["provenance"]["source_digest_matches_qualified"] is True
            and inference["evaluation"]["evaluated"] > 0
            and report["benchmark"]["summary"]["genesis_hybrid_v3"]["runs"] == 25
            and all(c["test_train_overlap"] in (0, None) for c in report["benchmark"]["split_checks"]))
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
