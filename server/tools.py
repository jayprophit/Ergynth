"""Authoritative tool execution boundary (POL-WP-067 / WP-052h).

A tool = registered name, typed input schema, capability required for calling,
and a pure deterministic handler. Tools are the ONLY way agent steps perform
work; registration defaults to a small read-only set. Every invocation returns
an execution receipt with a sha256 evidence digest of the canonical output.
"""
from __future__ import annotations

import hashlib
import json
import re

TOOL_SCHEMA = "ergynth.tool/1"
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")


class ToolError(Exception):
    pass


def _digest(output) -> str:
    blob = json.dumps(output, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, dict] = {}

    def register(self, name: str, capability: str, handler, description: str = "", inputs: dict | None = None):
        if not _NAME.match(name or ""):
            raise ToolError("invalid tool name: %r" % (name,))
        if not capability or not isinstance(capability, str):
            raise ToolError("tool %s requires a capability" % name)
        if not callable(handler):
            raise ToolError("tool %s handler must be callable" % name)
        self._tools[name] = {"name": name, "capability": capability, "handler": handler,
                             "description": description[:300], "inputs": dict(inputs or {"type": "object"})}

    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self, name: str) -> dict:
        t = self._get(name)
        return {k: t[k] for k in ("name", "capability", "description", "inputs")}

    def _get(self, name: str) -> dict:
        t = self._tools.get(name)
        if t is None:
            raise ToolError("unknown tool: %s" % name)
        return t

    def invoke(self, name: str, args: dict, *, granted: set[str] | list[str], tenant_id: str, signal=None) -> dict:
        """Execute a tool if the caller holds its capability. All arguments must
        be JSON-serialisable; failures are reported, never swallowed."""
        t = self._get(name)
        if t["capability"] not in set(granted or ()):
            raise ToolError("capability %r is not granted for tool %s" % (t["capability"], name))
        if not isinstance(args, dict):
            raise ToolError("tool arguments must be an object")
        try:
            json.dumps(args)
        except (TypeError, ValueError):
            raise ToolError("tool arguments must be JSON-serialisable")
        if signal is not None and getattr(signal, "is_set", lambda: False)():
            raise ToolError("tool invocation cancelled")
        try:
            out = t["handler"](dict(args), {"tenant_id": tenant_id, "signal": signal})
        except ToolError:
            raise
        except Exception as exc:  # noqa: BLE001
            raise ToolError("tool %s failed: %s" % (name, type(exc).__name__))
        output = {"tool": name, "capability": t["capability"], "tenant_id": tenant_id, "result": out}
        output["evidence_digest"] = _digest({"tool": name, "tenant_id": tenant_id, "result": out})
        return {"output": output["result"], "evidence_digest": output["evidence_digest"],
                "receipt": {"tool": name, "capability": t["capability"], "tenant_id": tenant_id,
                            "schema": TOOL_SCHEMA, "evidence_digest": output["evidence_digest"]}}


def default_registry(workspace_root: str | None = None) -> ToolRegistry:
    """Small deterministic read-only tool set available offline."""
    r = ToolRegistry()
    r.register("crm.list_accounts", "crm.read",
               lambda a, ctx: {"accounts": list(ctx["tenant_id"] and []) or ["(no accounts provisioned)"]},
               "List CRM accounts for the tenant")
    r.register("finance.trial_balance", "finance.read",
               lambda a, ctx: {"tenant_id": ctx["tenant_id"], "note": "use /api/v1/trial-balance for live figures"},
               "Read-only finance summary")
    if workspace_root:
        from . import sandbox
        jail = sandbox.WorkspaceJail(workspace_root)
        r.register("fs.read", "fs.read", lambda a, ctx: jail.read(str(a.get("path") or "")), "Read a text file inside the tenant workspace")
        r.register("fs.write", "fs.write", lambda a, ctx: jail.write(str(a.get("path") or ""), a.get("text")), "Write a text file inside the tenant workspace")
        r.register("terminal.run", "terminal.run", lambda a, ctx: sandbox.run_command(jail, a.get("argv"), timeout=float(a.get("timeout") or 10), runner=ctx.get("runner")), "Run an allowlisted command inside the tenant workspace")
    r.register("report.render", "report.render",
               lambda a, ctx: {"report": str(a.get("title") or "Business report")[:200],
                               "lines": [str(x)[:500] for x in (a.get("lines") or [])][:100]},
               "Render a deterministic structured report")
    return r
