"""Fresh isolated worker for Genesis V3 inference; reads verified bytes via stdin."""
import base64, hashlib, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from genesis_predictive import (GenesisCheckpointError, normalize_distribution,
                                source_provenance, _infer_from_bytes, CHECKPOINT_SCHEMA)

def main():
    task = json.load(sys.stdin)
    root = task["genesis_root"]
    provenance = source_provenance(root)
    if provenance["source_digest"] != task["expected_source_digest"]:
        raise GenesisCheckpointError("source digest mismatch in isolated worker")
    sys.path.insert(0, root)
    from world_model import jepa_v3 as mod
    if getattr(mod, "CHECKPOINT_SCHEMA", None) != CHECKPOINT_SCHEMA:
        raise GenesisCheckpointError("incompatible Genesis executable checkpoint module")
    raw = base64.b64decode(task["checkpoint_b64"], validate=True)
    predictions, elapsed_ms = _infer_from_bytes(
        mod, raw, task["samples"], task["checkpoint_sha256"], task["timeout"])
    json.dump({"source_digest": provenance["source_digest"],
               "predictions": predictions, "elapsed_ms": elapsed_ms},
              sys.stdout, allow_nan=False, sort_keys=True)

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(type(exc).__name__ + ": " + str(exc)[:300], file=sys.stderr)
        sys.exit(1)
