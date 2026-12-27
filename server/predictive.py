"""Standalone predictive engineering for Ergynth (World-model extension).

Predicts likely impact of proposed engineering actions from the development
graph, protected-path policy and historical prediction errors. Predictions are
advisory only: they never grant permissions, authorise actions, bypass approval
or replace execution/tests/acceptance evidence. The canonical neural world-model
engine belongs to Genesis; this module retains standalone capability when Genesis
is unavailable and exposes a stable interface for a future Genesis adapter.
"""
from __future__ import annotations

import hashlib, json, secrets

from . import dev_graph

MODEL_VERSION = "ergynth.predictive/1"
ACTION_TYPES = {"source_change", "dependency_update", "migration", "api_change", "config_change",
                "agent_assignment", "deploy", "test_run", "repair"}
PROTECTED_PREFIXES = (
    "server/auth.py", "server/budgets.py", "server/approvals.py", "server/provider_manager.py",
    "server/tools.py", "server/ai_tools.py", "server/ai_runtime.py", "server/ai_teams.py",
    "server/graph_executor.py", "server/api.py", "server/db.py", "requirements/",
    ".github/workflows/", "server/migrations/", "scripts/",
)


class PredictionError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _is_protected(path: str) -> bool:
    p = str(path or "").replace("\\", "/").lstrip("./")
    return any(p == pre or p.startswith(pre) for pre in PROTECTED_PREFIXES)


def predict_change(conn, tenant_id: str, project_id: str, action_type: str, changed_paths: list,
                   *, params: dict | None = None) -> dict:
    action_type = str(action_type or "").strip()
    if action_type not in ACTION_TYPES:
        raise PredictionError("action_type must be one of: " + ", ".join(sorted(ACTION_TYPES)))
    paths = [str(p).replace("\\", "/")[:300] for p in (changed_paths or []) if isinstance(p, str) and p]
    if not paths or len(paths) > 50:
        raise PredictionError("changed_paths must contain 1-50 paths")
    impact = dev_graph.impact(conn, tenant_id, project_id, paths)
    protected = sorted(p for p in paths if _is_protected(p))
    history = conn.execute("SELECT error, actual FROM world_model_predictions WHERE tenant_id = ? AND project_id = ? AND action_type = ? AND status = 'evaluated' ORDER BY predicted_at DESC LIMIT 30",
                           (tenant_id, project_id, action_type)).fetchall()
    hist_errors = [float(r["error"]) for r in history if r["error"] is not None]
    hist_error = sum(hist_errors) / len(hist_errors) if hist_errors else 0.5
    affected_tests = impact.get("affected_tests", []); affected_reqs = impact.get("affected_requirements", [])
    base_risk = {"high": 0.75, "medium": 0.45, "low": 0.2}.get(impact.get("risk"), 0.5)
    risk = min(1.0, base_risk + 0.08 * min(len(affected_tests), 3) + 0.05 * min(len(affected_reqs), 4) + 0.15 * hist_error)
    if protected:
        risk = 1.0
    predicted_tests_fail = bool(affected_tests or affected_reqs or protected)
    estimate_tokens = 1800 + 700 * len(paths) + 500 * len(affected_tests) + (1200 if action_type in ("migration", "deploy") else 0)
    alternatives = []
    base_pred = {"expected_passed": not predicted_tests_fail, "predicted_risk": round(risk, 3),
                 "affected_paths": paths, "affected_tests": affected_tests, "affected_requirements": affected_reqs,
                 "estimated_tokens": estimate_tokens, "protected_paths": protected,
                 "requires_approval_or_human_review": bool(protected or risk >= 0.7),
                 "uncertainty": round(min(0.95, 0.25 + 0.4 * hist_error + 0.1 * len(paths)), 3)}
    alternatives.append({"candidate": "direct_change", "steps": ["apply_change", "run_tests", "verify"], "prediction": base_pred})
    alternatives.append({"candidate": "test_first", "steps": ["add_or_update_tests", "apply_change", "run_tests", "verify"],
                         "prediction": {**base_pred, "predicted_risk": round(min(1.0, risk * 0.8 + 0.05), 3),
                                        "estimated_tokens": estimate_tokens + 700,
                                        "rationale": "write regression tests before mutation to catch failures earlier"}})
    alternatives.append({"candidate": "staged_change", "steps": ["small_patch", "run_tests", "inspect", "verify"],
                         "prediction": {**base_pred, "predicted_risk": round(max(0.1, risk * 0.7), 3),
                                        "estimated_tokens": estimate_tokens + 1200,
                                        "rationale": "reduce blast radius through bounded increments"}})
    recommended = "test_first" if (not protected and risk >= 0.35) else ("human_review_required" if protected else "direct_change")
    revision = conn.execute("SELECT COUNT(*) c FROM world_model_predictions WHERE tenant_id = ? AND project_id = ?", (tenant_id, project_id)).fetchone()["c"] + 1
    state = {"project_id": project_id, "action_type": action_type, "changed_paths": paths,
             "params": params if isinstance(params, dict) else {}, "impact": {
                 "risk": impact["risk"], "affected_tests": affected_tests,
                 "affected_requirements": affected_reqs, "affected_components": impact.get("affected_components", [])}}
    predicted = {"model_version": MODEL_VERSION, "revision": revision, "alternatives": alternatives,
                 "recommended_candidate": recommended, "risk": round(risk, 3),
                 "protected_paths": protected, "historical_error_mean": round(hist_error, 3),
                 "historical_samples": len(hist_errors),
                 "authoritative": False, "grants_permissions": False,
                 "note": "Advisory prediction only; actual execution and verification remain required."}
    pid = "wmp_" + secrets.token_hex(8); now = _now()
    with conn:
        conn.execute("INSERT INTO world_model_predictions (id, tenant_id, project_id, model_version, action_type, input_state, candidate_actions, predicted, uncertainty, predicted_at, status) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?, 'predicted')",
                     (pid, tenant_id, project_id, MODEL_VERSION, action_type, json.dumps(state, sort_keys=True),
                      json.dumps([a["candidate"] for a in alternatives]), json.dumps(predicted, sort_keys=True),
                      base_pred["uncertainty"], now))
        conn.execute("INSERT INTO dev_graph_events (id, tenant_id, project_id, at, event, detail) VALUES (?,?,?,?,?,?)",
                     ("dge_" + secrets.token_hex(8), tenant_id, project_id, now, "prediction_recorded",
                      json.dumps({"prediction_id": pid, "action_type": action_type, "risk": round(risk, 3),
                                  "recommended": recommended}, sort_keys=True)))
    return {"prediction_id": pid, "project_id": project_id, "model_version": MODEL_VERSION,
            "action_type": action_type, "predicted": predicted, "input_state_sha256": "sha256:" + hashlib.sha256(json.dumps(state, sort_keys=True).encode()).hexdigest(),
            "predicted_at": now, "status": "predicted"}


def record_actual(conn, tenant_id: str, prediction_id: str, actual: dict) -> dict:
    row = conn.execute("SELECT * FROM world_model_predictions WHERE id = ? AND tenant_id = ?", (prediction_id, tenant_id)).fetchone()
    if row is None:
        raise PredictionError("prediction not found")
    if not isinstance(actual, dict):
        raise PredictionError("actual must be an object")
    predicted = json.loads(row["predicted"] or "{}")
    state = json.loads(row["input_state"] or "{}")
    expected_passed = bool(next((a["prediction"]["expected_passed"] for a in predicted.get("alternatives", []) if a["candidate"] == "direct_change"), True))
    actual_passed = bool(actual.get("passed")) if "passed" in actual else None
    pass_error = 0.0 if actual_passed is None or actual_passed == expected_passed else 1.0
    pred_paths = set(state.get("changed_paths") or [])
    actual_paths = set(actual.get("changed_paths") or [])
    path_surprise = (len(pred_paths ^ actual_paths) / max(1, len(pred_paths | actual_paths))) if actual_paths else 0.0
    actual_tokens = int(actual.get("tokens_used") or 0)
    pred_tokens = int(next((a["prediction"]["estimated_tokens"] for a in predicted.get("alternatives", []) if a["candidate"] == "direct_change"), 0))
    token_error = min(1.0, abs(actual_tokens - pred_tokens) / max(1, pred_tokens)) if actual_tokens else None
    components = [pass_error, path_surprise] + ([token_error] if token_error is not None else [])
    error = round(sum(components) / len(components), 4)
    now = _now()
    with conn:
        conn.execute("UPDATE world_model_predictions SET actual = ?, error = ?, status = 'evaluated' WHERE id = ? AND tenant_id = ?",
                     (json.dumps(actual, sort_keys=True), error, prediction_id, tenant_id))
        conn.execute("INSERT INTO dev_graph_events (id, tenant_id, project_id, at, event, detail) VALUES (?,?,?,?,?,?)",
                     ("dge_" + secrets.token_hex(8), tenant_id, row["project_id"], now, "prediction_evaluated",
                      json.dumps({"prediction_id": prediction_id, "error": error, "pass_error": pass_error,
                                  "path_surprise": round(path_surprise, 4)}, sort_keys=True)))
    return {"prediction_id": prediction_id, "status": "evaluated", "error": error,
            "components": {"pass_error": pass_error, "path_surprise": round(path_surprise, 4), "token_error": token_error},
            "actual": actual, "evaluated_at": now}


def calibration(conn, tenant_id: str, project_id: str | None = None) -> dict:
    q = "SELECT action_type, error, status FROM world_model_predictions WHERE tenant_id = ?"; args = [tenant_id]
    if project_id: q += " AND project_id = ?"; args.append(project_id)
    rows = conn.execute(q, args).fetchall()
    by_type = {}
    for r in rows:
        s = by_type.setdefault(r["action_type"], {"predicted": 0, "evaluated": 0, "errors": []})
        s["predicted"] += 1
        if r["status"] == "evaluated" and r["error"] is not None:
            s["evaluated"] += 1; s["errors"].append(float(r["error"]))
    out = {}
    for k, s in by_type.items():
        out[k] = {"predicted": s["predicted"], "evaluated": s["evaluated"],
                  "mean_error": round(sum(s["errors"]) / len(s["errors"]), 4) if s["errors"] else None}
    return {"model_version": MODEL_VERSION, "by_action": out,
            "note": "Error is an internal advisory discrepancy measure, not a causal or acceptance claim."}


def list_predictions(conn, tenant_id: str, project_id: str, limit: int = 50) -> list[dict]:
    rows = conn.execute("SELECT * FROM world_model_predictions WHERE tenant_id = ? AND project_id = ? ORDER BY rowid DESC LIMIT ?",
                        (tenant_id, project_id, max(1, min(int(limit), 200)))).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        for k in ("input_state", "candidate_actions", "predicted", "actual"):
            try: d[k] = json.loads(d[k] or "{}")
            except ValueError: d[k] = {}
        out.append(d)
    return out
