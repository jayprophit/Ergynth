"""Stage 97: versioned executable build profiles for the seven canonical projects.

Profiles are declarative, argv-only command contracts. Execution is explicit,
toolchain-preflighted and fail-closed; no shell interpretation occurs. Hive Mind
is recorded as blocked because no canonical public repository was discovered.
"""
from __future__ import annotations

import hashlib, importlib.util, os, re, shutil, subprocess, time

PROFILE_SCHEMA = "ergynth.project-profile/v1"
MANIFEST_SCHEMA = "ergynth.project-profile-manifest/v1"
OBSERVED_AT = "2026-12-27"

# Canonical ownership retained; retired/absorbed sources are not recreated.
OWNERSHIP = {
    "Aetherius-OS": ["IDE-Workspace", "Poietek", "Universal-Bridge"],
    "Genesis": ["Genesis-Model"],
}

PROFILES = [
    {
        "id": "ergynth", "name": "Ergynth", "repository": "jayprophit/Ergynth",
        "default_branch": "main", "observed_revision": "26a3b45486a27c1d0fa150452c6e48c05d86182259996290d78a0fd58b686a3e",
        "status": "profile_ready", "languages": ["python", "javascript", "html", "css"],
        "frameworks": ["stdlib-http", "sqlite", "vite", "vitest"],
        "license": "MIT", "toolchains": ["python3", "npm", "node"],
        "environment": {"python": ">=3.12", "node": ">=20", "notes": "stdlib backend; frontend app/package-lock.json"},
        "commands": {
            "build": [["python3", "-m", "compileall", "-q", "server"],
                      ["npm", "--prefix", "app", "ci"], ["npm", "--prefix", "app", "run", "build"]],
            "test": [["python3", "-m", "unittest", "discover", "-s", "server/tests", "-q"],
                     ["npm", "--prefix", "app", "run", "test"]],
        },
        "required_files": ["server/api.py", "server/db.py", "app/package.json", "LICENSE"],
        "integration_contracts": ["REST /api/v1/health", "REST /api/v1/ecosystem/capabilities",
                                  "repository import and contained tests"],
        "deployment": {"target": "GitHub Pages static frontend + separately configured backend",
                       "workflow": ".github/workflows/pages.yml"},
        "rollback": "Revert to previous immutable commit and redeploy Pages/backend from that revision.",
    },
    {
        "id": "genesis", "name": "Genesis", "repository": "jayprophit/Genesis",
        "default_branch": "main", "observed_revision": "6ca94ba74d3d509bcb7a83a0235bc7e7443f48f4",
        "status": "profile_ready", "languages": ["python"], "frameworks": ["pytorch", "unittest", "pytest"],
        "license": "AGPL-3.0-or-later", "toolchains": ["python3"],
        "environment": {"python": ">=3.10", "packages": ["torch>=2.2", "numpy>=1.24", "pytest>=8"],
                        "install": [[os.environ.get("PYTHON", "python3"), "-m", "pip", "install", "-e", ".[dev]"]]},
        "commands": {
            "build": [["python3", "-m", "compileall", "-q", "world_model", "genesis_model"]],
            "test": [["python3", "-m", "pytest", "-q", "tests"]],
        },
        "required_files": ["world_model/jepa_v3.py", "genesis_model/checkpoint.py", "pyproject.toml", "LICENSE"],
        "integration_contracts": ["executable world-model checkpoint schema genesis.world-model.predictor-checkpoint/v1",
                                  "verified source digest consumed by Ergynth adapter"],
        "deployment": {"target": "library / CPU qualification workers", "workflow": ".github/workflows/jepa-prototype-qualification.yml"},
        "rollback": "Revert to prior tagged commit; preserve checkpoint schema compatibility and reject incompatible checkpoints.",
    },
    {
        "id": "aetherius_one", "name": "Aetherius ONE", "repository": "jayprophit/Aetherius_One",
        "default_branch": "main", "observed_revision": "8ca9effa76d27300bdcfd5f09459f0d10263da16cdad8383cab2899c0ed4d93d",
        "status": "profile_ready", "languages": ["python", "typescript"], "frameworks": ["stdlib", "unittest"],
        "license": "AGPL-3.0-or-later", "toolchains": ["python3"],
        "environment": {"python": ">=3.10", "packages": ["pyyaml (qualification workflows)", "typescript test runtime optional"]},
        "commands": {
            "build": [["python3", "-m", "compileall", "-q", "harness", "web", "tools"]],
            "test": [["python3", "-m", "unittest", "discover", "-s", "harness/tests", "-p", "test_*.py", "-v"]],
            "integration": [["python3", "tools/coordination_demo.py", "--out", "dist/coordination-report.json"],
                            ["python3", "harness/crosswalk.py", "--check", "."]],
            "security": [["python3", "tools/secret_scan.py"]],
        },
        "required_files": ["harness/requirements_engine.py", "pyproject.toml", "LICENSE", "SECURITY.md"],
        "integration_contracts": ["provider harness", "Ergynth adapter", "evidence dependencies"],
        "deployment": {"target": "Python harness / web surfaces", "workflow": ".github/workflows/validate.yml"},
        "rollback": "Revert commit and restore prior evidence baseline; never rewrite requirement history.",
    },
    {
        "id": "aetherius_os", "name": "Aetherius OS", "repository": "jayprophit/Aetherius-OS",
        "default_branch": "main", "observed_revision": "133c5d8d71dceaf4a6d239ec633b1bfb808683e2",
        "status": "partial_profile", "languages": ["typescript", "javascript", "python", "c++"],
        "frameworks": ["react", "vite", "native-components"], "license": "see repository",
        "toolchains": ["npm", "node"],
        "environment": {"node": ">=20", "notes": "Absorbs IDE-Workspace, Poietek and Universal-Bridge; foundational kernel architecture preserved."},
        "commands": {
            "build": [["npm", "ci"], ["npm", "run", "build"]],
            "test": [],
        },
        "test_status": "no_upstream_test_harness_discovered_at_observed_revision",
        "required_files": ["package.json", "components/SystemRequirements.tsx"],
        "integration_contracts": ["Aetherius OS native services", "absorbed IDE/visual/Universal-Bridge capabilities",
                                  "kernel/AUDF/TCB architecture requirements remain authoritative"],
        "deployment": {"target": "web/native clients and OS distribution", "workflow": "repository-defined"},
        "rollback": "Revert commit; preserve absorbed-source history and retirement evidence; never recreate retired repos.",
    },
    {
        "id": "agent_bridge", "name": "Agent-Bridge", "repository": "jayprophit/Agent-Bridge",
        "default_branch": "main", "observed_revision": "25f855080f2ce994141b328119f144fbe3a2b0fe",
        "status": "profile_ready", "languages": ["python", "javascript", "c++"],
        "frameworks": ["pytest", "node:test", "native universal bridge"], "license": "AGPL-3.0-or-later",
        "toolchains": ["python3"],
        "environment": {"python": ">=3.13", "install": [["python3", "-m", "pip", "install", "-r", "requirements-lock.txt"]]},
        "commands": {
            "build": [["python3", "-m", "compileall", "-q", "agent"]],
            "test": [["python3", "-m", "pytest", "tests", "-m", "not slow", "-q", "--no-header", "-p", "no:cacheprovider"]],
        },
        "required_files": ["pyproject.toml", "requirements-lock.txt", "tests", "LICENSE"],
        "integration_contracts": ["live cross-project agent identity and delegation", "native universal-bridge protocol"],
        "deployment": {"target": "library / runtime bridge", "workflow": ".github/workflows/ci.yml"},
        "rollback": "Revert to prior release commit; preserve protocol compatibility and evidence receipts.",
    },
    {
        "id": "mat", "name": "Materials Atlas Table Codex (MAT)", "repository": "jayprophit/Materials-Atlas-Table-Codex---MAT",
        "default_branch": "main", "observed_revision": "3b68842f993a31f8385579b47ad3f1d800c8e669",
        "status": "profile_ready", "languages": ["javascript", "python", "html"],
        "frameworks": ["node-esm", "node:test"], "license": "AGPL-3.0-or-later",
        "toolchains": ["npm", "node"],
        "environment": {"node": ">=20", "notes": "book build and validation toolchain"},
        "commands": {
            "build": [["npm", "ci"], ["npm", "run", "build:book"]],
            "test": [["npm", "run", "validate"], ["npm", "test"]],
            "security": [["npm", "run", "validate:universal"]],
        },
        "required_files": ["package.json", "scripts/validate-mat.mjs", "LICENSE"],
        "integration_contracts": ["read-only scientific adapter consumed by Ergynth", "validated materials records"],
        "deployment": {"target": "static book and validated API/data bundle", "workflow": ".github/workflows/validate.yml"},
        "rollback": "Rebuild from prior commit; preserve dataset provenance and validation evidence.",
    },
    {
        "id": "hive_mind", "name": "Hive Mind", "repository": "jayprophit/hive-mind-rea-template",
        "default_branch": "main", "observed_revision": "082d6d8c7466a57b61008259e843dc39291b9249",
        "status": "profile_ready", "languages": ["python"], "frameworks": ["stdlib", "http-federation", "agent-bridge-engineering-bridge"],
        "license": "AGPL-3.0-or-later", "toolchains": ["python3"],
        "environment": {"python": ">=3.12", "integration": "AGENT_BRIDGE_DIR must point to an authorised Agent-Bridge snapshot for engineering bridge qualification",
                        "documentation_note": "README historical note about absorption into retired Genesis-Model conflicts with current canonical ownership; preserve history but treat as stale documentation pending reconciliation."},
        "commands": {
            "build": [["python3", "-m", "compileall", "-q", "scripts"],
                      ["python3", "-m", "compileall", "-q", "federation"]],
            "test": [["python3", "-m", "unittest", "discover", "-s", "federation/tests", "-p", "test_*.py", "-v"]],
            "integration": [["python3", "federation/qualify_engineering_bridge.py"]],
        },
        "required_files": ["LICENSE", "README.md", "federation/node_process.py", "federation/qualify_engineering_bridge.py",
                           "federation/tests/test_federation.py", ".github/workflows/hive-engineering-bridge.yml"],
        "integration_contracts": ["optional federation only; no mandatory central Hive Mind",
                                  "independent Hive runtimes remain in Genesis, Ergynth, Aetherius ONE and Aetherius OS",
                                  "engineering.file_read cross-process qualification backed by Agent-Bridge"],
        "deployment": {"target": "shared Hive coordination component and optional federation peers",
                       "workflow": ".github/workflows/hive-federation-qualification.yml"},
        "rollback": "Revert to prior commit while preserving federation protocol compatibility, AGPL licensing and qualification evidence.",
    },
]

REQUIRED_PROFILE_KEYS = ("id", "name", "repository", "status", "languages", "toolchains",
                         "environment", "commands", "integration_contracts", "deployment", "rollback")
PHASES = ("build", "test", "integration", "security")


class ProfileError(Exception):
    pass


def manifest() -> dict:
    return {"schema": MANIFEST_SCHEMA, "observed_at": OBSERVED_AT,
            "ownership": OWNERSHIP, "profiles": PROFILES}


def validate_manifest() -> dict:
    errors, ids = [], []
    for idx, p in enumerate(PROFILES):
        for key in REQUIRED_PROFILE_KEYS:
            if key not in p:
                errors.append("profile %d missing %s" % (idx, key))
        if p.get("id") in ids:
            errors.append("duplicate profile id " + str(p.get("id")))
        ids.append(p.get("id"))
        if p.get("repository") and not str(p["repository"]).startswith("jayprophit/"):
            errors.append(p["id"] + " repository must be under jayprophit/")
        for phase, commands in (p.get("commands") or {}).items():
            if not isinstance(commands, list):
                errors.append(p["id"] + "." + phase + " must be a command list"); continue
            for cmd in commands:
                if (not isinstance(cmd, list) or not cmd or
                        any(not isinstance(a, str) or not a or "\x00" in a for a in cmd)):
                    errors.append(p["id"] + "." + phase + " command must be non-empty argv strings")
    required_ids = {"ergynth", "genesis", "aetherius_one", "aetherius_os", "agent_bridge", "mat", "hive_mind"}
    if set(ids) != required_ids:
        errors.append("canonical profile ids mismatch")
    return {"ok": not errors, "errors": errors, "profile_count": len(ids), "schema": MANIFEST_SCHEMA}


def get_profile(project_id: str) -> dict:
    for p in PROFILES:
        if p["id"] == project_id:
            return p
    raise ProfileError("unknown project profile: " + str(project_id))


def profile_for_repository(full_name: str) -> dict | None:
    for p in PROFILES:
        if p.get("repository") == full_name:
            return p
    return None


def plan(project_id: str, phase: str = "test") -> dict:
    if phase not in PHASES:
        raise ProfileError("unknown phase")
    p = get_profile(project_id)
    if p["status"].startswith("blocked"):
        raise ProfileError("profile blocked: " + str(p.get("next_executable_action")))
    commands = list((p.get("commands") or {}).get(phase) or [])
    return {"schema": "ergynth.profile-plan/v1", "project_id": project_id, "phase": phase,
            "repository": p.get("repository"), "observed_revision": p.get("observed_revision"),
            "commands": commands, "toolchains": p.get("toolchains", []),
            "environment": p.get("environment", {}),
            "availability": toolchain_readiness(commands, p.get("toolchains", [])),
            "fail_closed": True, "shell": False,
            "security_note": "Commands are static profile argv; imported untrusted repositories must execute in OS containment."}


def toolchain_readiness(commands: list, toolchains: list | None = None) -> dict:
    needed = set(toolchains or [])
    for cmd in commands or []:
        if isinstance(cmd, list) and cmd:
            needed.add(cmd[0])
    missing = []
    for exe in sorted(needed):
        if exe in ("python3", "python"):
            if not shutil.which(exe):
                missing.append(exe)
        elif shutil.which(exe) is None:
            missing.append(exe)
    return {"available": not missing, "missing": missing, "checked": sorted(needed)}


ALLOWED_ENV_KEYS = ("PATH", "LANG", "LC_ALL", "TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT")
RUNTIME_ENV_ALLOWLIST = frozenset({"AGENT_BRIDGE_DIR"})


def build_minimal_env(extra: dict | None = None) -> dict:
    """Minimal credential-free subprocess environment; explicit allowlisted integration overrides only."""
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
           "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    for k in ("TMPDIR", "TEMP", "TMP", "SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT"):
        if k in os.environ:
            env[k] = os.environ[k]
    if extra:
        if not isinstance(extra, dict):
            raise ProfileError("runtime_env must be an object")
        if len(extra) > 8:
            raise ProfileError("runtime_env exceeds override limit")
        for k, v in extra.items():
            if not isinstance(k, str) or k not in RUNTIME_ENV_ALLOWLIST:
                raise ProfileError("runtime_env key not permitted: " + str(k)[:80])
            if not isinstance(v, str) or len(v) > 2000 or any(ord(c) < 32 for c in v):
                raise ProfileError("invalid runtime_env value")
            env[k] = v
    return env


def _default_runner(argv, cwd, timeout, env=None):
    t0 = time.perf_counter()
    proc = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=timeout, shell=False,
                          env=build_minimal_env() if env is None else env)
    return {"exit_code": proc.returncode, "stdout": proc.stdout[-4000:], "stderr": proc.stderr[-4000:],
            "duration_ms": round((time.perf_counter() - t0) * 1000.0, 2), "timed_out": False}


def execute_plan(plan_obj: dict, root: str, *, timeout: float = 300.0, runner=None,
                 commit_sha: str | None = None) -> dict:
    """Execute a plan argv-only, fail-closed, returning bounded reproducible evidence."""
    if not os.path.isdir(root):
        raise ProfileError("execution root is not a directory")
    if not plan_obj.get("commands"):
        return {"ok": False, "status": "no_commands_for_phase", "reason": "profile phase has no executable commands",
                "project_id": plan_obj.get("project_id"), "phase": plan_obj.get("phase"), "evidence": []}
    runner = runner or _default_runner
    steps = []
    ok = True
    runtime_env = (plan_obj.get("environment") or {}).get("runtime_env") or {}
    env = build_minimal_env(runtime_env)
    for argv in plan_obj["commands"]:
        if not isinstance(argv, list) or not argv or any(not isinstance(a, str) or not a for a in argv):
            raise ProfileError("invalid argv command")
        try:
            try:
                res = runner(list(argv), root, float(timeout), env=env)
            except TypeError:
                res = runner(list(argv), root, float(timeout))
        except Exception as exc:
            res = {"exit_code": -1, "stdout": "", "stderr": type(exc).__name__ + ": " + str(exc)[:200],
                   "duration_ms": 0, "timed_out": isinstance(exc, TimeoutError)}
        step = {"argv": list(argv), "exit_code": res.get("exit_code"), "timed_out": bool(res.get("timed_out")),
                "duration_ms": res.get("duration_ms", 0),
                "stdout_sha256": "sha256:" + hashlib.sha256(str(res.get("stdout", "")).encode()).hexdigest(),
                "stderr_sha256": "sha256:" + hashlib.sha256(str(res.get("stderr", "")).encode()).hexdigest(),
                "stdout_tail": str(res.get("stdout", ""))[-1000:],
                "stderr_tail": str(res.get("stderr", ""))[-1000:],
                "passed": res.get("exit_code") == 0 and not res.get("timed_out")}
        steps.append(step)
        if not step["passed"]:
            ok = False; break
    return {"schema": "ergynth.profile-execution-evidence/v1", "project_id": plan_obj.get("project_id"),
            "phase": plan_obj.get("phase"), "repository": plan_obj.get("repository"),
            "observed_revision": plan_obj.get("observed_revision"), "commit_sha": commit_sha,
            "ok": ok, "status": "passed" if ok else "failed", "steps_executed": len(steps),
            "steps_planned": len(plan_obj["commands"]), "shell": False, "evidence": steps,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
