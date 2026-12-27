"""Compact CPU world-model research prototype (JEPA-inspired) for Ergynth.

This is a deliberately small latent-prediction experiment, NOT a full I-JEPA or
V-JEPA implementation and not evidence of general intelligence. Genesis is the
canonical home for neural world-model research; this standalone module provides
a reusable predictive interface and reproducible CPU-only evaluation while
Ergynth remains independent of Genesis availability.
"""
from __future__ import annotations

import hashlib, json, math, random


def _encoder(vec, dim=3):
    # deterministic fixed random linear projection + tanh (no training of encoder)
    rng = random.Random(1337)
    w = [[rng.uniform(-1, 1) for _ in range(len(vec))] for _ in range(dim)]
    return [math.tanh(sum(w[i][j] * vec[j] for j in range(len(vec)))) for i in range(dim)]


def _dataset(seed=7, n=500):
    rng = random.Random(seed)
    data = []
    for _ in range(n):
        # software-like synthetic state: [queue, energy, risk]
        s = [rng.uniform(-1, 1), rng.uniform(-1, 1), rng.uniform(-1, 1)]
        a = rng.randrange(3)
        effect = [[0.25, 0.0, -0.1], [-0.1, 0.2, 0.15], [0.0, -0.2, 0.2]][a]
        nxt = [max(-1.0, min(1.0, s[i] * 0.92 + effect[i] + rng.gauss(0, 0.02))) for i in range(3)]
        data.append((s, a, nxt))
    return data


def _train_predictor(data, seed, hidden=8, epochs=60, lr=0.12):
    rng = random.Random(seed)
    # input dim 3 state + 3 action one-hot = 6 -> hidden -> latent dim 3
    W1 = [[rng.uniform(-0.4, 0.4) for _ in range(6)] for _ in range(hidden)]
    b1 = [0.0] * hidden
    W2 = [[rng.uniform(-0.4, 0.4) for _ in range(hidden)] for _ in range(3)]
    b2 = [0.0] * 3

    def forward(x):
        h = [math.tanh(sum(W1[i][j] * x[j] for j in range(6)) + b1[i]) for i in range(hidden)]
        y = [sum(W2[k][i] * h[i] for i in range(hidden)) + b2[k] for k in range(3)]
        return h, y

    for epoch in range(epochs):
        for s, a, nxt in data:
            x = s + [1.0 if a == i else 0.0 for i in range(3)]
            target = _encoder(nxt)
            h, y = forward(x)
            dy = [2.0 * (y[k] - target[k]) / 3.0 for k in range(3)]
            for k in range(3):
                for i in range(hidden): W2[k][i] -= lr * dy[k] * h[i]
                b2[k] -= lr * dy[k]
            dh = [sum(W2[k][i] * dy[k] for k in range(3)) * (1.0 - h[i] * h[i]) for i in range(hidden)]
            for i in range(hidden):
                for j in range(6): W1[i][j] -= lr * dh[i] * x[j]
                b1[i] -= lr * dh[i]
    return {"W1": W1, "b1": b1, "W2": W2, "b2": b2, "hidden": hidden}


def _predict(model, s, a):
    x = s + [1.0 if a == i else 0.0 for i in range(3)]
    h = [math.tanh(sum(model["W1"][i][j] * x[j] for j in range(6)) + model["b1"][i]) for i in range(model["hidden"])]
    return [sum(model["W2"][k][i] * h[i] for i in range(model["hidden"])) + model["b2"][k] for k in range(3)]


def _mse(model, data, action_aware=True):
    total = 0.0
    for s, a, nxt in data:
        pred = _predict(model, s, a) if action_aware else _encoder(s)
        target = _encoder(nxt)
        total += sum((pred[k] - target[k]) ** 2 for k in range(3)) / 3.0
    return total / max(1, len(data))


def run_qualification(seed=7, train_n=450, eval_n=120):
    data = _dataset(seed=seed, n=train_n + eval_n)
    train, heldout = data[:train_n], data[train_n:]
    model = _train_predictor(train, seed=seed)
    model_mse = _mse(model, heldout, True)
    baseline_mse = _mse(model, heldout, False)
    # anti-collapse: variance of encoded target latents across held-out states
    enc = [_encoder(nxt) for _, _, nxt in heldout]
    means = [sum(e[k] for e in enc) / len(enc) for k in range(3)]
    var = sum(sum((e[k] - means[k]) ** 2 for e in enc) / len(enc) for k in range(3)) / 3.0
    collapse = var < 0.01
    # checkpoint round-trip
    blob = json.dumps(model, sort_keys=True)
    reloaded = json.loads(blob)
    roundtrip = _mse(reloaded, heldout, True) == model_mse
    # uncertainty proxy: ensemble of two seeds
    m2 = _train_predictor(train, seed=seed + 1)
    disagreements = []
    for s, a, _ in heldout[:40]:
        p1 = _predict(model, s, a); p2 = _predict(m2, s, a)
        disagreements.append(sum((p1[k] - p2[k]) ** 2 for k in range(3)) / 3.0)
    uncertainty = sum(disagreements) / max(1, len(disagreements))
    improvement = (baseline_mse / model_mse) if model_mse > 1e-12 else None
    return {
        "architecture": "compact latent-predictor prototype (JEPA-inspired; not full I-JEPA/V-JEPA)",
        "canonical_home": "Genesis (neural world-model engine); Ergynth standalone prototype for predictive engineering",
        "model_version": "ergynth.jepa.proto/0.1",
        "training_examples": train_n, "eval_examples": eval_n,
        "latent_prediction_mse": round(model_mse, 6),
        "action_agnostic_baseline_mse": round(baseline_mse, 6),
        "improvement_ratio_over_baseline": round(improvement, 3) if improvement else None,
        "representation_variance": round(var, 6), "collapse_detected": collapse,
        "anti_collapse_monitor": {"threshold": 0.01, "passed": not collapse, "strategy": "variance monitor (no SIGReg/PolarReg claim)"},
        "checkpoint_roundtrip_ok": bool(roundtrip),
        "ensemble_uncertainty_mse": round(uncertainty, 6),
        "cpu_pure_python": True, "external_model_weights": False,
        "limits": ["synthetic 3D state transitions only", "linear/tiny MLP latent predictor; not a foundation world model",
                   "does not establish causal reasoning or general intelligence", "Genesis neural engine not yet connected"],
        "deterministic": True,
    }
