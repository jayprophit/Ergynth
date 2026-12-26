"""Model router — provider-independent model selection (multi-model directive).

Operating modes (``MODE_*``): genesis | third_party | hybrid | hive | auto |
fallback | free_first | byok | offline | consensus. Routing is a pure function
over the provider catalogue so it can be unit-tested deterministically; the
runner executes the ordered chain and falls back on ProviderError.
"""
from __future__ import annotations

from . import providers

MODE_GENESIS = "genesis"
MODE_THIRD_PARTY = "third_party"
MODE_HYBRID = "hybrid"
MODE_HIVE = "hive"
MODE_AUTO = "auto"
MODE_FALLBACK = "fallback"
MODE_FREE_FIRST = "free_first"
MODE_BYOK = "byok"
MODE_OFFLINE = "offline"
MODE_CONSENSUS = "consensus"
MODES = (MODE_GENESIS, MODE_THIRD_PARTY, MODE_HYBRID, MODE_HIVE, MODE_AUTO, MODE_FALLBACK,
         MODE_FREE_FIRST, MODE_BYOK, MODE_OFFLINE, MODE_CONSENSUS)


def route(mode: str, available: list[str], task: str = "") -> list[str]:
    """Return the ordered provider chain for ``mode`` (empty = nothing usable).

    * offline     → local providers only (ollama, llamacpp, bitnet)
    * genesis     → genesis first, then (hybrid/auto only) others
    * third_party → non-local, non-genesis first
    * free_first / auto / fallback / hybrid / hive / byok
                  → free/local first, genesis next, paid external last
    * consensus   → at least two independent providers when available
    The task text only influences ordering when it mentions a capability hint
    ("code" prefers non-local coding providers); the router never invents a
    provider that is not in ``available``.
    """
    if mode not in MODES:
        raise ValueError("unknown routing mode: " + mode)
    cats = {k: providers.CATALOG.get(k, {}) for k in available}
    local_free = [k for k in available if cats[k].get("local")]
    genesis = [k for k in available if k == "genesis"]
    third_free = [k for k in available if not cats[k].get("local") and cats[k].get("free") and k != "genesis"]
    paid = [k for k in available if k not in local_free and k not in genesis and k not in third_free]
    if mode == MODE_OFFLINE:
        return local_free
    if mode == MODE_GENESIS:
        return genesis or free_first(local_free, third_free)
    if mode == MODE_THIRD_PARTY:
        return third_free + paid + local_free
    if mode == MODE_HYBRID:                                # POL-F099 modes are distinct
        return genesis + third_free + local_free + paid
    if mode == MODE_HIVE:                                  # diverse vendors first (adapter spread)
        ordered, seen = [], set()
        pool = genesis + third_free + local_free + paid
        for k in pool:
            adapter = (providers.CATALOG.get(k) or {}).get("adapter", "openai")
            if adapter not in seen:
                seen.add(adapter); ordered.append(k)
        return ordered + [k for k in pool if k not in ordered]
    if mode == MODE_BYOK:                                  # user-supplied keys: third-party first
        return third_free + paid + genesis + local_free
    chain = genesis + local_free + third_free + paid      # auto / fallback default ordering
    if mode == MODE_FREE_FIRST:
        chain = local_free + third_free + genesis + paid
    if mode == MODE_CONSENSUS:
        return chain[:2] if len(chain) >= 2 else chain
    return chain


def free_first(local_free, third_free):
    return list(local_free) + list(third_free)


def run_chain(chain: list[str], call, on_error=None):
    """Call ``call(kind)`` down the chain; first success wins (fallback mode)."""
    last = None
    for kind in chain:
        try:
            return kind, call(kind)
        except Exception as exc:  # noqa: BLE001 - fall back to the next model
            last = exc
            if on_error:
                on_error(kind, exc)
    if last is not None:
        raise last
    raise providers.ProviderError("no provider available in the routing chain")


def run_consensus(chain: list[str], call, agree=0.6):
    """Run the top candidates independently and compare their answers (POL-F100).

    Returns {results: {kind: text}, agreed: bool, chosen: text, similarity: float}.
    similarity = token-set Jaccard of the normalised answers; agreed when it is
    ≥ ``agree`` and both candidates succeeded. Never silently drops a failure —
    failures are recorded as {"error": ...} per provider."""
    results, texts = {}, {}
    for kind in chain[:2]:
        try:
            out = call(kind)
            results[kind] = out if isinstance(out, str) else (out or {}).get("text", "")
            texts[kind] = results[kind]
        except Exception as exc:  # noqa: BLE001
            results[kind] = {"error": type(exc).__name__}
    if not texts:
        raise providers.ProviderError("consensus: no provider returned a result")
    # POL-F107/F111: emptiness is judged per provider, independent of order
    nonempty = {k: str(v or "").strip() for k, v in texts.items() if str(v or "").strip()}
    empty = [k for k, v in texts.items() if not str(v or "").strip()]
    if not nonempty:
        raise providers.ProviderError("consensus: all providers returned empty responses")
    chosen = next(iter(nonempty.values()))
    if len(nonempty) < 2 or empty:
        return {"results": results, "agreed": False, "chosen": chosen, "similarity": 0.0,
                "empty_providers": empty, "note": "lexical similarity only; not factual verification"}
    vals = list(nonempty.values())
    a = set(vals[0].lower().split()); b = set(vals[1].lower().split())
    sim = (len(a & b) / len(a | b)) if (a | b) else 0.0
    return {"results": results, "agreed": sim >= agree, "chosen": vals[0], "similarity": round(sim, 3),
            "note": "lexical similarity only; not factual verification"}
