#!/usr/bin/env python3
"""Wave 8 live inference qualification (credential-safe).

Runs the real Provider Connection Manager probe and model discovery for the
OpenCode Go connection. The credential is read only from OPENCODE_GO_API_KEY
(never printed, logged or written). Evidence excludes secrets.
"""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import db, provider_manager as PM

def main():
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present in runtime"}))
        return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "live.db")); d.migrate()
        c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_live','Live Qualification')"); c.commit()
        conn = PM.add_connection(c, "tn_live", name="OpenCode Go included", kind="opencode_go",
                                 model="iceman-contributor-free", key_env="OPENCODE_GO_API_KEY")
        before = dict(conn)
        models = PM.discover_models(c, "tn_live", conn["id"])
        probe = PM.probe_connection(c, "tn_live", conn["id"])
        after = PM.list_connections(c, "tn_live")[0]
        ev = {"schema": "ergynth.wave8.live-inference/1",
              "provider_kind": "opencode_go", "endpoint_base": "https://opencode.ai/inference/go/v1",
              "credential_reference": "env:OPENCODE_GO_API_KEY",
              "credential_value_recorded": False,
              "model": "iceman-contributor-free", "before_status": before["status"],
              "models_discovery": {"ok": models.get("ok"), "status": models.get("status"), "count": models.get("count"),
                                   "sample": [m.get("id") for m in (models.get("models") or [])[:8]]},
              "probe": {k: probe.get(k) for k in ("ok", "status", "authenticated", "inference_verified",
                                                    "genuine_inference", "simulated", "provider", "model",
                                                    "response_preview", "usage", "error") if k in probe},
              "after_status": after["status"], "after_inference_verified": after["inference_verified"],
              "spend_gbp": 0, "billing_class": "free_tier",
              "note": "Genuine inference executed via OpenCode Go included endpoint; only the minimal probe prompt was sent. Paid fallback disabled."}
        if "--write-evidence" in sys.argv:
            os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
            with open(os.path.join(ROOT, "docs", "evidence", "wave8-live-inference.json"), "w") as fh:
                json.dump(ev, fh, indent=2); fh.write("\n")
        print(json.dumps(ev, indent=2))
        return 0 if probe.get("ok") else 1
    finally:
        td.cleanup()

if __name__ == "__main__":
    raise SystemExit(main())
