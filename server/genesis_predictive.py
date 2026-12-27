"""Versioned, advisory adapter for Genesis V3 executable world-model checkpoints.

Genesis remains the canonical neural world-model home. This adapter reads a
checkpoint once with strict no-follow/size bounds, verifies integrity and schema,
normalises prediction distributions to versioned JSON-safe records, and performs
actual inference in a fresh isolated Python process using canonical Genesis code.
Predictive output is advisory and never bypasses permissions or evidence controls.
"""
from __future__ import annotations

import hashlib
import importlib
import json
import math
import os
import stat
import subprocess
import sys
import time
from pathlib import Path

ADAPTER_VERSION = "ergynth.genesis-adapter/v2"
CHECKPOINT_SCHEMA = "genesis.world-model.predictor-checkpoint/v1"
DISTRIBUTION_SCHEMA = "ergynth.genesis-distribution/v1"
NONHYBRID_KINDS = {"persistence", "movement_rule", "linear_observation", "jepa_v1"}
ALLOWED_KINDS = NONHYBRID_KINDS | {"genesis_hybrid_v3"}
MAX_CHECKPOINT_BYTES = 4 * 1024 * 1024
MAX_SAMPLES = 1000
SOURCE_FILES = ("world_model/jepa.py", "world_model/jepa_v2.py",
                "world_model/jepa_v3.py", "world_model/observable.py")
QUALIFIED_SOURCE_DIGESTS = {
    "76b4d3506f7190d86a1a5515358cb2b95a4cd3ba": "sha256:73a54a6597f1b4c18e2feb4aac1f737ecbef0691784724d3143d78b1dbd712fe",
    "6ca94ba74d3d509bcb7a83a0235bc7e7443f48f4": "sha256:3ed082cd5b8eb8ba1d83156cbc69a13f5dcb8f5af5a48beb5c9e5610fafb0750",
}


class GenesisCheckpointError(Exception):
    pass


class GenesisAdapterUnavailable(Exception):
    pass


def _reject_constant(value):
    raise GenesisCheckpointError("non-finite checkpoint value: " + str(value))


def _finite_number(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise GenesisCheckpointError("non-finite or non-numeric " + label)
    return value


def normalize_distribution(raw) -> dict:
    """Convert upstream dict (including tuple keys) to deterministic JSON-safe v1."""
    if not isinstance(raw, dict) or not raw:
        raise GenesisCheckpointError("prediction distribution must be a non-empty dict")
    entries = []
    for key, probability in raw.items():
        _finite_number(probability, "probability")
        if probability < 0 or probability > 1:
            raise GenesisCheckpointError("probability outside [0, 1]")
        if isinstance(key, (tuple, list)):
            coords = [_finite_number(x, "state coordinate") for x in key]
        elif isinstance(key, (int, float)) and not isinstance(key, bool):
            coords = [key]
        else:
            raise GenesisCheckpointError("unsupported distribution state key")
        if not coords:
            raise GenesisCheckpointError("empty distribution state key")
        entries.append((coords, float(probability)))
    entries.sort(key=lambda item: json.dumps(item[0], sort_keys=True, separators=(",", ":")))
    total = sum(p for _, p in entries)
    if not math.isfinite(total) or total <= 0:
        raise GenesisCheckpointError("distribution probability sum invalid")
    return {"schema": DISTRIBUTION_SCHEMA,
            "states": [{"state": c, "probability": p} for c, p in entries],
            "sum_probability": total}


def _read_verified_checkpoint(path: str | os.PathLike) -> tuple[bytes, dict]:
    p = os.fspath(path)
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(p, flags)
    except OSError as exc:
        raise GenesisCheckpointError("checkpoint unreadable or symlink rejected: " + str(exc)) from exc
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise GenesisCheckpointError("checkpoint must be a regular file")
        if st.st_size <= 0 or st.st_size > MAX_CHECKPOINT_BYTES:
            raise GenesisCheckpointError("checkpoint size outside allowed bounds")
        chunks, remaining = [], st.st_size + 1
        while remaining > 0:
            chunk = os.read(fd, min(65536, remaining))
            if not chunk:
                break
            chunks.append(chunk); remaining -= len(chunk)
        raw = b"".join(chunks)
    finally:
        os.close(fd)
    if len(raw) != st.st_size or len(raw) > MAX_CHECKPOINT_BYTES:
        raise GenesisCheckpointError("checkpoint changed or exceeded size limit during read")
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
        names = set()
        if isinstance(sel, list):
            if not sel:
                raise GenesisCheckpointError("hybrid selection list is empty")
            for item in sel:
                if not isinstance(item, dict) or item.get("name") not in NONHYBRID_KINDS:
                    raise GenesisCheckpointError("hybrid selection contains unsupported candidate")
                val = item.get("validation")
                if not isinstance(val, dict) or _finite_number(val.get("accuracy"), "candidate accuracy") < 0:
                    raise GenesisCheckpointError("hybrid candidate lacks validation metrics")
                names.add(item["name"])
        elif isinstance(sel, dict):
            chosen = sel.get("selected")
            if chosen not in NONHYBRID_KINDS:
                raise GenesisCheckpointError("hybrid selection dict invalid")
            names.add(chosen)
        else:
            raise GenesisCheckpointError("hybrid checkpoint lacks validated selection")
        chosen_state = predictor.get("selected")
        if (not isinstance(chosen_state, dict) or chosen_state.get("kind") not in NONHYBRID_KINDS
                or chosen_state.get("kind") not in names):
            raise GenesisCheckpointError("hybrid selected predictor state invalid or mismatched")
    integrity = {"ok": True, "path": p, "sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                 "bytes": len(raw), "schema": payload["schema"], "kind": predictor["kind"],
                 "name": payload.get("name"), "version": payload.get("version"),
                 "cost": payload.get("cost"), "limitations": payload.get("limitations", []),
                 "assumptions": payload.get("assumptions", []),
                 "selection": predictor.get("selection")}
    return raw, integrity


def verify_checkpoint(path: str | os.PathLike) -> dict:
    """Static, no-code-execution verification of a Genesis V3 checkpoint."""
    _, integrity = _read_verified_checkpoint(path)
    return integrity


def discover_checkpoints(roots: list[str | os.PathLike], *, max_depth: int = 4) -> list[dict]:
    found, seen = [], set()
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
                    found.append(verify_checkpoint(fp))
                except GenesisCheckpointError as exc:
                    if "not an executable" not in str(exc):
                        found.append({"ok": False, "path": fp, "error": str(exc)})
    return sorted(found, key=lambda x: x["path"])


def _source_digest(root: Path) -> tuple[str, dict]:
    h = hashlib.sha256(); file_hashes = {}
    for rel in SOURCE_FILES:
        fp = root / rel
        if os.path.islink(fp) or not fp.is_file():
            raise GenesisAdapterUnavailable("Genesis source missing or symlink: " + rel)
        data = fp.read_bytes()[:MAX_CHECKPOINT_BYTES + 1]
        if len(data) > MAX_CHECKPOINT_BYTES:
            raise GenesisAdapterUnavailable("Genesis source file too large: " + rel)
        digest = hashlib.sha256(data).hexdigest()
        file_hashes[rel] = "sha256:" + digest
        h.update(rel.encode() + b"\0" + digest.encode() + b"\n")
    return "sha256:" + h.hexdigest(), file_hashes


def source_provenance(genesis_root: str | os.PathLike, expected_commit: str | None = None) -> dict:
    """Record claimed vs independently verified source revision and source digest."""
    root = Path(genesis_root).resolve()
    if not (root / "world_model" / "jepa_v3.py").is_file():
        raise GenesisAdapterUnavailable("GENESIS_ROOT does not contain world_model/jepa_v3.py")
    digest, file_hashes = _source_digest(root)
    verified_commit, method = None, "unverified_no_git_metadata"
    if (root / ".git").exists():
        try:
            proc = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                  capture_output=True, text=True, timeout=10,
                                  env={"PATH": "/usr/bin:/bin:/usr/local/bin", "LC_ALL": "C"})
            if proc.returncode == 0 and len(proc.stdout.strip()) == 40:
                verified_commit = proc.stdout.strip(); method = "git rev-parse HEAD"
        except Exception:
            pass
    if expected_commit:
        if verified_commit is None:
            raise GenesisAdapterUnavailable(
                "claimed Genesis commit cannot be verified without git metadata in GENESIS_ROOT")
        if verified_commit != expected_commit:
            raise GenesisAdapterUnavailable(
                "Genesis checkout revision %s does not match claimed %s" % (verified_commit, expected_commit))
    expected_digest = QUALIFIED_SOURCE_DIGESTS.get(expected_commit or "") or QUALIFIED_SOURCE_DIGESTS.get(verified_commit or "")
    if expected_digest and digest != expected_digest:
        raise GenesisAdapterUnavailable("Genesis source digest does not match qualified revision digest")
    return {"claimed_commit": expected_commit,
            "verified_commit": verified_commit,
            "commit_verification": method,
            "source_digest": digest,
            "source_digest_matches_qualified": (digest == expected_digest) if expected_digest else None,
            "source_files": file_hashes}


def load_genesis_module(genesis_root: str | os.PathLike):
    """In-process loader retained only for explicitly non-isolated diagnostics."""
    root = Path(genesis_root).resolve()
    provenance = source_provenance(root)
    if not (root / "world_model" / "jepa_v3.py").is_file():
        raise GenesisAdapterUnavailable("GENESIS_ROOT does not contain world_model/jepa_v3.py")
    for name in list(sys.modules):
        if name == "world_model" or name.startswith("world_model."):
            sys.modules.pop(name, None)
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


def _validate_samples(samples, max_samples: int) -> list[dict]:
    if not isinstance(samples, list):
        raise GenesisCheckpointError("samples must be a list")
    if len(samples) > max_samples:
        raise GenesisCheckpointError(
            "inference batch %d exceeds max_samples %d; silent truncation is forbidden" % (len(samples), max_samples))
    clean = []
    for i, sample in enumerate(samples):
        if not isinstance(sample, dict):
            raise GenesisCheckpointError("sample %d must be an object" % i)
        obs, action = sample.get("obs"), sample.get("action")
        if not isinstance(obs, list) or not obs:
            raise GenesisCheckpointError("sample %d requires non-empty obs list" % i)
        for x in obs:
            _finite_number(x, "observation")
        if isinstance(action, bool) or not isinstance(action, int) or action < 0:
            raise GenesisCheckpointError("sample %d requires non-negative integer action" % i)
        row = {"obs": obs, "action": action}
        if "next_state" in sample:
            ns = sample["next_state"]
            if not isinstance(ns, (list, tuple)) or not ns:
                raise GenesisCheckpointError("sample %d next_state invalid" % i)
            for x in ns:
                _finite_number(x, "next_state")
            row["next_state"] = list(ns)
        clean.append(row)
    return clean


def _infer_from_bytes(mod, checkpoint_bytes: bytes, samples: list[dict], expected_sha: str,
                      timeout_seconds: float | None = None) -> list[dict]:
    import tempfile
    if "sha256:" + hashlib.sha256(checkpoint_bytes).hexdigest() != expected_sha:
        raise GenesisCheckpointError("staged checkpoint bytes failed integrity check")
    action_count = getattr(getattr(mod, "v1", None), "ACTION_COUNT", 5)
    with tempfile.TemporaryDirectory(prefix="ergynth_genesis_cp_") as td:
        os.chmod(td, 0o700)
        cp = os.path.join(td, "checkpoint.json")
        fd = os.open(cp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(checkpoint_bytes)
        model = mod.HybridPredictor()
        try:
            model.load_checkpoint(cp)
        except Exception as exc:
            raise GenesisCheckpointError("Genesis loader rejected checkpoint: " + str(exc)[:160]) from exc
        baseline = mod.PersistencePredictor().fit([])
        rows, started = [], time.monotonic()
        for sample in samples:
            if sample["action"] >= action_count:
                raise GenesisCheckpointError("action outside Genesis action domain")
            t0 = time.monotonic()
            pred = [int(x) if isinstance(x, int) and not isinstance(x, bool) else _finite_number(x, "prediction")
                    for x in model.predict(sample["obs"], sample["action"])]
            elapsed_ms = (time.monotonic() - t0) * 1000.0
            if timeout_seconds is not None and time.monotonic() - started > timeout_seconds:
                raise GenesisCheckpointError("inference exceeded wall-clock timeout")
            uncertainty = model.estimate_uncertainty(sample["obs"], sample["action"])
            distribution = normalize_distribution(model.predict_distribution(sample["obs"], sample["action"]))
            base = [int(x) if isinstance(x, int) and not isinstance(x, bool) else _finite_number(x, "baseline")
                    for x in baseline.predict(sample["obs"], sample["action"])]
            row = {"prediction": pred, "persistence_baseline": base,
                   "uncertainty": uncertainty, "distribution": distribution,
                   "inference_ms": round(elapsed_ms, 4)}
            if "next_state" in sample:
                actual = list(sample["next_state"])
                row["actual"] = actual
                row["correct"] = pred == actual
                row["persistence_correct"] = base == actual
            rows.append(row)
        return rows, round((time.monotonic() - started) * 1000.0, 3)


def run_predictive_inference(checkpoint_path: str | os.PathLike, samples: list[dict], *,
                             genesis_root: str | os.PathLike | None = None,
                             genesis_commit: str | None = None,
                             isolated: bool = True, max_samples: int = MAX_SAMPLES,
                             timeout: float = 60.0) -> dict:
    """Run actual Genesis inference on verified executable checkpoints.

    By default a fresh isolated Python process receives only the verified checkpoint
    bytes and validated samples; module caching across revisions is impossible.
    """
    raw, integrity = _read_verified_checkpoint(checkpoint_path)
    root = genesis_root or os.environ.get("GENESIS_ROOT")
    if not root:
        raise GenesisAdapterUnavailable("GENESIS_ROOT not configured; no genuine inference performed")
    clean_samples = _validate_samples(samples, max_samples)
    provenance = source_provenance(root, expected_commit=genesis_commit)
    if isolated:
        worker = os.path.join(os.path.dirname(os.path.abspath(__file__)), "genesis_predictive_worker.py")
        task = {"genesis_root": str(Path(root).resolve()), "checkpoint_b64": __import__("base64").b64encode(raw).decode(),
                "checkpoint_sha256": integrity["sha256"], "samples": clean_samples,
                "expected_source_digest": provenance["source_digest"], "timeout": float(timeout)}
        try:
            proc = subprocess.run([sys.executable, "-I", worker], input=json.dumps(task),
                                  capture_output=True, text=True, timeout=float(timeout) + 5,
                                  env={"PATH": "/usr/bin:/bin:/usr/local/bin", "PYTHONIOENCODING": "utf-8",
                                       "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"})
        except Exception as exc:
            raise GenesisAdapterUnavailable("isolated Genesis worker unavailable: " + str(exc)[:160]) from exc
        if proc.returncode != 0:
            raise GenesisCheckpointError("isolated Genesis worker failed: " + (proc.stderr or proc.stdout)[-240:])
        try:
            out = json.loads(proc.stdout)
        except Exception as exc:
            raise GenesisCheckpointError("isolated Genesis worker returned invalid JSON") from exc
        if out.get("source_digest") != provenance["source_digest"]:
            raise GenesisCheckpointError("Genesis source changed between provenance check and worker import")
        predictions, elapsed_ms = out["predictions"], out["elapsed_ms"]
    else:
        mod = load_genesis_module(root)
        predictions, elapsed_ms = _infer_from_bytes(mod, raw, clean_samples, integrity["sha256"], timeout)
    correct = sum(1 for row in predictions if row.get("correct") is True)
    base_correct = sum(1 for row in predictions if row.get("persistence_correct") is True)
    evaluated = sum(1 for row in predictions if "actual" in row)
    return {"adapter_version": ADAPTER_VERSION, "provenance": provenance,
            "integrity": integrity, "advisory_only": True, "distribution_schema": DISTRIBUTION_SCHEMA,
            "predictions": predictions,
            "resource": {"samples": len(predictions), "elapsed_ms": elapsed_ms,
                         "max_samples": max_samples, "truncated": False},
            "evaluation": {"evaluated": evaluated, "correct": correct,
                           "accuracy": (correct / evaluated) if evaluated else None,
                           "persistence_accuracy": (base_correct / evaluated) if evaluated else None},
            "independence": {"independent_model_verified": False,
                             "note": "Adapter delegates to canonical Genesis code; not an independent model verification."}}
