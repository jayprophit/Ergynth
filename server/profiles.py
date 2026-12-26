"""Runtime profiles (POL-WP-051): one shared codebase, four operating editions.

standalone  independent harness — ecosystem adapters disabled
ecosystem   Genesis / Aetherius ONE / Agent Bridge adapters enabled
hybrid      standalone + optional ecosystem adapters (enabled when configured)
offline     local-first: no external/paid inference, deterministic business functions
"""
from __future__ import annotations

import os

PROFILES = {
    "standalone": {"ecosystem_adapters": False, "allow_live_inference": True, "offline_only": False,
                   "description": "Independent Ergynth: own harness, local or third-party models; no ecosystem dependency"},
    "ecosystem": {"ecosystem_adapters": True, "allow_live_inference": True, "offline_only": False,
                  "description": "Ergynth with Genesis, Aetherius ONE and Agent Bridge as authoritative services"},
    "hybrid": {"ecosystem_adapters": True, "allow_live_inference": True, "offline_only": False,
               "description": "Standalone harness plus optional ecosystem services and third-party agents"},
    "offline": {"ecosystem_adapters": False, "allow_live_inference": False, "offline_only": True,
                "description": "Local-first: local database, deterministic business functions, on-device inference only"},
}
DEFAULT_PROFILE = "standalone"


class ProfileError(ValueError):
    pass


def resolve(name: str | None = None) -> dict:
    """Resolve a profile from an explicit name or POLSIA_PROFILE (default standalone)."""
    key = (name if name is not None else os.environ.get("POLSIA_PROFILE", DEFAULT_PROFILE)).strip().lower()
    if key not in PROFILES:
        raise ProfileError("unknown runtime profile %r (expected one of %s)" % (key, ", ".join(PROFILES)))
    cfg = dict(PROFILES[key])
    cfg["name"] = key
    return cfg


def current() -> dict:
    return resolve()


def ecosystem_enabled(profile: dict | None = None) -> bool:
    return bool((profile or current())["ecosystem_adapters"])


def live_inference_allowed(profile: dict | None = None) -> bool:
    """Env gate still applies on top of the profile (defence in depth)."""
    p = profile or current()
    if not p["allow_live_inference"]:
        return False
    return os.environ.get("POLSIA_LIVE_INFERENCE", "") == "1"


def ecosystem_clients(profile: dict | None = None, **kwargs) -> dict:
    """Return configured ecosystem consumers, or {} when the profile disables them.
    Import is deferred so standalone never needs the integration module loaded."""
    if not ecosystem_enabled(profile):
        return {}
    from . import integration as I
    out = {}
    if kwargs.get("genesis_url"):
        out["genesis"] = I.GenesisClient(kwargs["genesis_url"], transport=kwargs.get("transport"))
    if kwargs.get("aetherius_url"):
        out["aetherius_one"] = I.AetheriusOneClient(kwargs["aetherius_url"], transport=kwargs.get("transport"))
    if kwargs.get("bridge_url"):
        out["agent_bridge"] = I.AgentBridgeClient(kwargs["bridge_url"], transport=kwargs.get("transport"))
    return out


def public_view(profile: dict | None = None) -> dict:
    p = profile or current()
    return {"profile": p["name"], "ecosystem_adapters": p["ecosystem_adapters"],
            "offline_only": p["offline_only"], "available": sorted(PROFILES)}
