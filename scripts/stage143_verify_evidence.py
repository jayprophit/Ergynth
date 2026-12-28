#!/usr/bin/env python3
"""Independent verification of Stage132 evidence package (no candidate code execution)."""
import hashlib, json, sys, time
from pathlib import Path

evdir = Path(sys.argv[1] if len(sys.argv) > 1 else "evidence-in")
out = Path(sys.argv[2] if len(sys.argv) > 2 else "verification-result.json")
manifest = json.loads((evdir / "artifact-manifest.json").read_text())
receipt = json.loads((evdir / "execution-receipt.json").read_text())
checks = []
for name, meta in sorted(manifest.get("artifacts", {}).items()):
    p = evdir / name
    ok = p.is_file() and "sha256:" + hashlib.sha256(p.read_bytes()).hexdigest() == meta.get("digest")
    checks.append({"artifact": name, "expected": meta.get("digest"), "passed": bool(ok)})
result = {
    "schema": "ergynth.independent-verification-result/v1",
    "verified_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    "original_commit": receipt.get("commit"), "original_run_id": receipt.get("run_id"),
    "original_runner": receipt.get("runner"), "artifact_count": len(checks),
    "artifacts_all_digests_valid": all(c["passed"] for c in checks), "checks": checks,
    "policy_revision": "stage143-independent-evidence-v1",
    "note": "Validates original artifact digests in a separately controlled workflow; does not execute candidate code in signing job.",
}
out.write_text(json.dumps(result, indent=1, sort_keys=True) + "\n")
print(json.dumps({"verified": result["artifacts_all_digests_valid"], "count": len(checks)}))
raise SystemExit(0 if result["artifacts_all_digests_valid"] else 1)
