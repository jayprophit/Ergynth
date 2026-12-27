"""Stage 96B reproducible predictive benchmark using canonical Genesis predictors.

Advisory research evaluation only. Reports equivalent held-out metrics and keeps
deterministic rules distinct from learned predictors and hybrid selection.
"""
from __future__ import annotations
import json, os, tempfile, time, tracemalloc
from pathlib import Path

SOLUTION_CLASS = {"persistence": "deterministic_rule", "movement_rule": "deterministic_rule",
                  "linear_observation": "learned_linear", "jepa_v1": "learned_latent",
                  "genesis_hybrid_v3": "hybrid_validation_selected"}
CANDIDATES = ("persistence", "movement_rule", "linear_observation", "jepa_v1")


def _make(mod, name, seed):
    if name == "persistence": return mod.PersistencePredictor()
    if name == "movement_rule": return mod.MovementRulePredictor()
    if name == "linear_observation": return mod.LinearObservationPredictor(seed=seed + 11, epochs=10)
    if name == "jepa_v1": return mod.JepaV1Predictor(seed=seed, epochs=15)
    raise ValueError("unknown candidate")


def summarise_records(records: list[dict]) -> dict:
    models = sorted({r["model"] for r in records})
    summary = {}
    for m in models:
        rows = [r for r in records if r["model"] == m]
        n = len(rows)
        def avg(k):
            vals = [float(r[k]) for r in rows if r.get(k) is not None]
            return sum(vals) / len(vals) if vals else None
        summary[m] = {"runs": n, "solution_class": rows[0]["solution_class"],
                      "mean_exact_accuracy": avg("accuracy"),
                      "mean_manhattan": avg("mean_manhattan"),
                      "mean_fit_ms": avg("fit_ms"), "mean_eval_ms": avg("eval_ms"),
                      "mean_checkpoint_bytes": avg("checkpoint_bytes"),
                      "mean_confidence": avg("mean_confidence"),
                      "calibration_gap": avg("calibration_gap")}
    return summary


def run_benchmark(genesis_root: str, training_seeds, heldout_seeds) -> dict:
    root = Path(genesis_root).resolve()
    import sys
    if str(root) not in sys.path: sys.path.insert(0, str(root))
    from world_model import jepa as v1, jepa_v3 as v3
    records, split_checks = [], []
    all_seeds = list(training_seeds) + list(heldout_seeds)
    heldout_set = set(heldout_seeds)
    for seed in all_seeds:
        split = v1.unseen_split_for_seed(seed)
        train, test = split["train"], split["test"]
        overlap = split.get("test_train_overlap")
        split_checks.append({"seed": seed, "group": "heldout_seed" if seed in heldout_set else "training_seed",
                             "train": len(train), "test": len(test), "test_train_overlap": overlap})
        if overlap not in (0, None):
            raise ValueError("seed split leakage detected")
        for name in CANDIDATES:
            tracemalloc.start(); t0 = time.perf_counter()
            model = _make(v3, name, seed).fit(train)
            fit_ms = (time.perf_counter() - t0) * 1000.0
            _, peak = tracemalloc.get_traced_memory(); tracemalloc.stop()
            with tempfile.TemporaryDirectory() as td:
                cp = os.path.join(td, "cp.json"); model.save_checkpoint(cp)
                cp_bytes = os.path.getsize(cp)
            t0 = time.perf_counter(); metrics = model.evaluate(test); eval_ms = (time.perf_counter() - t0) * 1000.0
            confidences = [float(model.estimate_uncertainty(r["obs"], r["action"]).get("confidence", 0.0)) for r in test[:20]]
            mean_conf = sum(confidences) / len(confidences) if confidences else 0.0
            records.append({"seed": seed, "group": "heldout_seed" if seed in heldout_set else "training_seed",
                            "model": name, "solution_class": SOLUTION_CLASS[name],
                            "accuracy": metrics["accuracy"], "mean_manhattan": metrics.get("mean_manhattan_error", metrics.get("mean_manhattan", 0.0)),
                            "correct": metrics["correct"], "total": metrics["total"],
                            "fit_ms": fit_ms, "eval_ms": eval_ms, "checkpoint_bytes": cp_bytes,
                            "fit_peak_bytes": peak, "mean_confidence": mean_conf,
                            "calibration_gap": (metrics["accuracy"] - mean_conf) if name != "genesis_hybrid_v3" else None})
        t0 = time.perf_counter()
        hy = v3.HybridPredictor().fit(train, candidates=[_make(v3, n, seed) for n in CANDIDATES])
        fit_ms = (time.perf_counter() - t0) * 1000.0
        with tempfile.TemporaryDirectory() as td:
            cp = os.path.join(td, "hybrid.json"); hy.save_checkpoint(cp)
            cp_bytes = os.path.getsize(cp)
            payload = json.loads(Path(cp).read_text())
            selection = payload.get("predictor", {}).get("selection", [])
            chosen = hy.selected_name
        t0 = time.perf_counter(); metrics = hy.evaluate(test); eval_ms = (time.perf_counter() - t0) * 1000.0
        records.append({"seed": seed, "group": "heldout_seed" if seed in heldout_set else "training_seed",
                        "model": "genesis_hybrid_v3", "solution_class": SOLUTION_CLASS["genesis_hybrid_v3"],
                        "selected_model": chosen, "selection_candidates": [x.get("name") for x in selection],
                        "accuracy": metrics["accuracy"], "mean_manhattan": metrics.get("mean_manhattan_error", metrics.get("mean_manhattan", 0.0)),
                        "correct": metrics["correct"], "total": metrics["total"],
                        "fit_ms": fit_ms, "eval_ms": eval_ms, "checkpoint_bytes": cp_bytes,
                        "fit_peak_bytes": None, "mean_confidence": 1.0, "calibration_gap": None})
    selections = {}
    for r in records:
        if r["model"] == "genesis_hybrid_v3":
            selections[r["selected_model"]] = selections.get(r["selected_model"], 0) + 1
    return {"schema": "ergynth.predictive-benchmark/v1", "training_seeds": list(training_seeds),
            "heldout_seeds": list(heldout_seeds), "split_checks": split_checks, "records": records,
            "summary": summarise_records(records), "hybrid_selection_counts": selections,
            "leakage_controls": {"model_selection_uses_test_data": False,
                                 "selection_uses_validation_split_inside_training_only": True},
            "limitations": ["grid-observation micro-domain", "deterministic rule baselines are not learned world models",
                            "confidence values are often constant; calibration gap is reported honestly",
                            "JEPA V2 and neural V1/V2 benchmarks remain in canonical Genesis evidence",
                            "multi-step and accelerator measurements not included in this baseline"]}
