"""Versioned, advisory adapter for Genesis V3 executable world-model checkpoints.

Genesis remains the canonical neural world-model home. This adapter verifies
checkpoint integrity and schema, then (when GENESIS_ROOT is supplied) imports
Genesis' own loader/predictors to perform actual inference. It never bypasses
permissions or evidence controls and never provides a fallback that silently
pretends a legacy provenance-only JSON file is executable.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import os
import sys
import time
from pathlib import Path

ADAPTER_VERSION = "ergynth.genesis-adapter/v1"
CHECKPOINT_SCHEMA = "genesis.world-model.predictor-checkpoint/v1"
ALLOWED_KINDS = {"genesis_hybrid_v3", "persistence", "movement_rule", "linear_observation", "jepa_v1"}
MAX_CHECKPOINT_BYTES = 4 * 1024 * 1024


class GenesisCheckpointError(Exception):
    pass


class GenesisAdapterUnavailable(Exception):
    pass


def _reject_constant(value):
    raise GenesisCheckpointError("non-finite checkpoint value: " + str(value))


def verify_checkpoint(path: str | os.PathLike) -> dict:
    """Static, no-code-execution verification of a Genesis V3 checkpoint."""
    p = Path(path)
    try:
        raw = p.read_bytes()
    except OSError as exc:
        raise GenesisCheckpointError("checkpoint unreadable: " + str(exc)) from exc
    if len(raw) == 0 or len(raw) > MAX_CHECKPOINT_BYTES:
        raise GenesisCheckpointError("checkpoint size outside allowed bounds")
    try:
        payload = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
    except GenesisCheckpointError:
        raise
    except Exception as exc:
        raise GenesisCheckpointError("invalid checkpoint JSON: " + str(exc)[:120]) from exc
    if not isinstance(payload, dict) or payload.get("schema") != CHECKPOINT_SCHEMA:
        raise GenesisCheckpointError(
            "not an executable Genesis V3 checkpoint; legacy provenance-only files are rejected")
    predictor = payload.get("predictor")
    if not isinstance(predictor, dict) or predictor.get("kind") not in ALLOWED_KINDS:
        raise GenesisCheckpointError("checkpoint predictor kind unsupported or missing")
    if predictor.get("kind") == "genesis_hybrid_v3":
        sel = predictor.get("selection")
        valid_list = isinstance(sel, list) and bool(sel) and all(
            isinstance(x, dict) and isinstance(x.get("name"), str) and isinstance(x.get("validation"), dict)
            for x in sel)
        valid_dict = isinstance(sel, dict) and sel.get("selected") in ALLOWED_KINDS - {"genesis_hybrid_v3"}
        if not (valid_list or valid_dict):
            raise GenesisCheckpointError("hybrid checkpoint lacks a valid validated selection")
        chosen = predictor.get("selected")
        if not isinstance(chosen, dict) or chosen.get("kind") not in ALLOWED_KINDS - {"genesis_hybrid_v3"}:
            raise GenesisCheckpointError("hybrid checkpoint lacks selected predictor state")
    return {"ok": True, "path": str(p), "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
            "bytes": len(raw), "schema": payload["schema"], "kind": predictor["kind"],
            "name": payload.get("name"), "version": payload.get("version"),
            "cost": payload.get("cost"), "limitations": payload.get("limitations", []),
            "assumptions": payload.get("assumptions", []),
            "selection": predictor.get("selection")}


def discover_checkpoints(roots: list[str | os.PathLike], *, max_depth: int = 4) -> list[dict]:
    found = []
    seen = set()
    for root in roots:
        base = Path(root)
        if not base.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(base, followlinks=False):
            depth = len(Path(dirpath).relative_to(base).parts)
            if depth >= max_depth:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and not os.path.islink(os.path.join(dirpath, d))]
            for name in sorted(filenames):
                if not name.endswith(".json"):
                    continue
                fp = os.path.join(dirpath, name)
                if os.path.islink(fp) or fp in seen:
                    continue
                seen.add(fp)
                try:
                    info = verify_checkpoint(fp)
                    found.append(info)
                except GenesisCheckpointError as exc:
                    # Discovery may encounter evidence JSON; report only executable candidates.
                    if "not an executable" not in str(exc):
                        found.append({"ok": False, "path": fp, "error": str(exc)})
    return sorted(found, key=lambda x: x["path"])


def load_genesis_module(genesis_root: str | os.PathLike):
    """Import the canonical Genesis world_model.jepa_v3 from an explicit checkout."""
    root = Path(genesis_root).resolve()
    if not (root / "world_model" / "jepa_v3.py").is_file():
        raise GenesisAdapterUnavailable("GENESIS_ROOT does not contain world_model/jepa_v3.py")
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))
    try:
        mod = importlib.import_module("world_model.jepa_v3")
    except Exception as exc:
        raise GenesisAdapterUnavailable("Genesis module import failed: " + str(exc)[:160]) from exc
    if getattr(mod, "CHECKPOINT_SCHEMA", None) != CHECKPOINT_SCHEMA:
        raise GenesisAdapterUnavailable(
            "Genesis module lacks executable checkpoint schema; upstream checkout may be older "
            "or regressed relative to qualified revision 76b4d3506f7190d86a1a5515358cb2b95a4cd3ba")
    if not hasattr(mod, "HybridPredictor"):
        raise GenesisAdapterUnavailable("Genesis HybridPredictor unavailable")
    return mod


def run_predictive_inference(checkpoint_path: str | os.PathLike, samples: list[dict], *,
                             genesis_root: str | os.PathLike | None = None,
                             genesis_commit: str | None = None) -> dict:
    """Run actual Genesis inference on verified executable checkpoints.

    samples: [{"obs": [...], "action": int, "next_state": [x, y] optional}]
    Predictive output is advisory and carries provenance, integrity and baselines.
    """
    integrity = verify_checkpoint(checkpoint_path)
    root = genesis_root or os.environ.get("GENESIS_ROOT")
    if not root:
        raise GenesisAdapterUnavailable("GENESIS_ROOT not configured; no genuine inference performed")
    mod = load_genesis_module(root)
    model = mod.HybridPredictor()
    try:
        model.load_checkpoint(str(checkpoint_path))
    except Exception as exc:
        raise GenesisCheckpointError("Genesis loader rejected checkpoint: " + str(exc)[:160]) from exc
    baseline = mod.PersistencePredictor().fit([])
    predictions, started = [], time.monotonic()
    correct = baseline_correct = evaluated = 0
    for sample in samples[:1000]:
        obs, action = sample.get("obs"), sample.get("action")
        if not isinstance(obs, list) or not isinstance(action, int):
            raise GenesisCheckpointError("sample requires obs list and integer action")
        t0 = time.monotonic()
        pred = list(model.predict(obs, action))
        elapsed_ms = (time.monotonic() - t0) * 1000.0
        uncertainty = model.estimate_uncertainty(obs, action)
        distribution = model.predict_distribution(obs, action)
        base = list(baseline.predict(obs, action))
        row = {"prediction": pred, "persistence_baseline": base,
               "uncertainty": uncertainty, "distribution": distribution,
               "inference_ms": round(elapsed_ms, 4)}
        if "next_state" in sample:
            actual = list(sample["next_state"])
            row["actual"] = actual
            row["correct"] = pred == actual
            row["persistence_correct"] = base == actual
            evaluated += 1; correct += int(row["correct"]); baseline_correct += int(row["persistence_correct"])
        predictions.append(row)
    total_ms = (time.monotonic() - started) * 1000.0
    return {"adapter_version": ADAPTER_VERSION, "genesis_commit_claimed": genesis_commit,
            "genesis_root": str(root), "integrity": integrity, "advisory_only": True,
            "predictions": predictions, "resource": {"samples": len(predictions), "elapsed_ms": round(total_ms, 3)},
            "evaluation": {"evaluated": evaluated, "correct": correct,
                           "accuracy": (correct / evaluated) if evaluated else None,
                           "persistence_accuracy": (baseline_correct / evaluated) if evaluated else None},
            "independence": {"independent_model_verified": False,
                             "note": "Adapter delegates to canonical Genesis code; not an independent model verification."}}
