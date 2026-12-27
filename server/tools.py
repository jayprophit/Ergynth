"""Authoritative tool execution boundary (POL-WP-067 / WP-052h).

Registered tools expose a deliberately small, fail-closed subset of JSON Schema.
The registry validates bounded data, permissions and cooperative cancellation on
both sides of a handler call. Version-two receipts bind the canonical output to
the tool, capability, tenant, input digest and execution context. Digests prove
internal consistency, not authenticity or business-level acceptance by themselves.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import math
import re
import threading

TOOL_SCHEMA = "ergynth.tool/2"
_NAME = re.compile(r"^[a-z][a-z0-9_.-]{1,63}$")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
MAX_JSON_BYTES = 64 * 1024
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 10_000
MAX_SCHEMA_BYTES = 16 * 1024
MAX_CONTEXT_BYTES = 8 * 1024
MAX_RECEIPT_BYTES = MAX_JSON_BYTES + MAX_CONTEXT_BYTES + 4096
_TYPES = frozenset({"object", "array", "string", "integer", "number", "boolean", "null"})
_COMMON = frozenset({"type", "enum", "const", "description", "title"})
_KEYWORDS = {
    "object": frozenset({"properties", "required", "additionalProperties", "minProperties", "maxProperties"}),
    "array": frozenset({"items", "minItems", "maxItems"}),
    "string": frozenset({"minLength", "maxLength"}),
    "integer": frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}),
    "number": frozenset({"minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"}),
    "boolean": frozenset(), "null": frozenset(),
}


class ToolError(Exception):
    pass


def _canonical(value, *, limit: int = MAX_JSON_BYTES) -> bytes:
    """Canonical strict JSON with resource bounds applied before serialisation.

    Reject Python-only values, non-string keys, non-finite numbers, invalid
    Unicode, deep/cyclic or oversized inputs. JSON's escaped representation is
    bounded too, not only the source string lengths.
    """
    nodes = 0
    text_bytes = 0

    def check(v, depth):
        nonlocal nodes, text_bytes
        nodes += 1
        if depth > MAX_JSON_DEPTH or nodes > MAX_JSON_NODES:
            raise ToolError("tool JSON is too complex")
        typ = type(v)
        if typ is str:
            if len(v) > limit:
                raise ToolError("tool JSON exceeds byte limit")
            try:
                text_bytes += len(v.encode("utf-8"))
            except UnicodeError:
                raise ToolError("tool JSON contains invalid Unicode") from None
            if text_bytes > limit:
                raise ToolError("tool JSON exceeds byte limit")
        elif typ is int:
            if v.bit_length() > 256:
                raise ToolError("tool JSON integer is too large")
        elif typ is float:
            if not math.isfinite(v):
                raise ToolError("tool JSON requires finite numbers")
        elif typ is dict:
            if len(v) > MAX_JSON_NODES:
                raise ToolError("tool JSON is too complex")
            for key, val in v.items():
                if type(key) is not str:
                    raise ToolError("tool JSON object keys must be strings")
                check(key, depth + 1)
                check(val, depth + 1)
        elif typ is list:
            if len(v) > MAX_JSON_NODES:
                raise ToolError("tool JSON is too complex")
            for item in v:
                check(item, depth + 1)
        elif v is not None and typ is not bool:
            raise ToolError("tool data must contain only JSON values")

    check(value, 0)
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    except (TypeError, ValueError, UnicodeError, RecursionError):
        raise ToolError("tool data is not strict JSON") from None
    if len(encoded) > limit:
        raise ToolError("tool JSON exceeds byte limit")
    return encoded


def _digest(value, *, limit: int = MAX_JSON_BYTES) -> str:
    return "sha256:" + hashlib.sha256(_canonical(value, limit=limit)).hexdigest()


def _type_matches(value, typ: str) -> bool:
    # In particular, bool is a Python subclass of int but not a JSON integer.
    if typ == "number":
        return type(value) in (int, float)
    return type(value) is {"object": dict, "array": list, "string": str,
                           "integer": int, "boolean": bool, "null": type(None)}[typ]


def _schema_check(schema):
    """Reject unsupported/ill-formed constraints at registration time."""
    if type(schema) is not dict or type(schema.get("type")) is not str or schema["type"] not in _TYPES:
        raise ToolError("tool schema requires one supported type")
    typ = schema["type"]
    if set(schema) - _COMMON - _KEYWORDS[typ]:
        raise ToolError("tool schema contains unsupported constraints")
    for annotation in ("description", "title"):
        if annotation in schema and type(schema[annotation]) is not str:
            raise ToolError("invalid tool schema annotation")
    if "enum" in schema:
        values = schema["enum"]
        if type(values) is not list or not values:
            raise ToolError("tool schema enum must be a non-empty array")
        if len({_canonical(value) for value in values}) != len(values):
            raise ToolError("tool schema enum members must be unique")
    if typ == "object":
        properties = schema.get("properties", {})
        required = schema.get("required", [])
        if type(properties) is not dict or type(required) is not list or any(type(k) is not str for k in required):
            raise ToolError("invalid tool object schema")
        if len(set(required)) != len(required) or set(required) - set(properties):
            raise ToolError("tool schema required fields must be declared once")
        for child in properties.values():
            _schema_check(child)
        additional = schema.get("additionalProperties", True)
        if type(additional) is not bool:
            _schema_check(additional)
    elif typ == "array" and "items" in schema:
        _schema_check(schema["items"])
    for lower, upper in (("minProperties", "maxProperties"), ("minItems", "maxItems"), ("minLength", "maxLength")):
        for key in (lower, upper):
            if key in schema and (type(schema[key]) is not int or schema[key] < 0):
                raise ToolError("tool schema length bounds must be non-negative integers")
        if lower in schema and upper in schema and schema[lower] > schema[upper]:
            raise ToolError("invalid tool schema length bounds")
    for key in ("minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum"):
        if key in schema and type(schema[key]) not in (int, float):
            raise ToolError("invalid tool schema numeric bound")
    if "minimum" in schema and "maximum" in schema and schema["minimum"] > schema["maximum"]:
        raise ToolError("invalid tool schema numeric bounds")
    if "exclusiveMinimum" in schema and "exclusiveMaximum" in schema and schema["exclusiveMinimum"] >= schema["exclusiveMaximum"]:
        raise ToolError("invalid tool schema numeric bounds")


def _validate(value, schema):
    typ = schema["type"]
    if not _type_matches(value, typ):
        raise ToolError("tool arguments violate schema type")
    if "enum" in schema and _canonical(value) not in {_canonical(v) for v in schema["enum"]}:
        raise ToolError("tool arguments violate schema enum")
    if "const" in schema and _canonical(value) != _canonical(schema["const"]):
        raise ToolError("tool arguments violate schema constant")
    if typ == "object":
        props = schema.get("properties", {})
        if set(schema.get("required", [])) - set(value):
            raise ToolError("tool arguments omit required fields")
        additional = schema.get("additionalProperties", True)
        for key, val in value.items():
            if key in props:
                _validate(val, props[key])
            elif additional is False:
                raise ToolError("tool arguments contain undeclared fields")
            elif type(additional) is dict:
                _validate(val, additional)
    elif typ == "array" and "items" in schema:
        for item in value:
            _validate(item, schema["items"])
    length_keys = {"object": ("minProperties", "maxProperties"), "array": ("minItems", "maxItems"),
                   "string": ("minLength", "maxLength")}
    if typ in length_keys:
        lower, upper = length_keys[typ]
        if (lower in schema and len(value) < schema[lower]) or (upper in schema and len(value) > schema[upper]):
            raise ToolError("tool arguments violate schema length bounds")
    if typ in ("integer", "number"):
        if ("minimum" in schema and value < schema["minimum"]) or ("maximum" in schema and value > schema["maximum"]) or ("exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]) or ("exclusiveMaximum" in schema and value >= schema["exclusiveMaximum"]):
            raise ToolError("tool arguments violate schema numeric bounds")


def _identity(value, label: str, limit: int = 128):
    if type(value) is not str or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise ToolError("invalid tool " + label)


def _check_cancelled(signal):
    if signal is None:
        return
    try:
        check = signal if callable(signal) else getattr(signal, "is_set", None)
        if not callable(check):
            raise ValueError("unsupported cancellation signal")
        flagged = check()
        if type(flagged) is not bool:
            raise ValueError("invalid cancellation state")
    except Exception:
        raise ToolError("tool cancellation check failed closed") from None
    if flagged:
        raise ToolError("tool invocation cancelled")


def _receipt_digest(metadata, output) -> str:
    return _digest({**metadata, "output": output}, limit=MAX_RECEIPT_BYTES)


def verify_receipt(result: dict, *, tenant_id: str, capability: str | None = None,
                   tool_name: str | None = None, args: dict | None = None,
                   context: dict | None = None) -> bool:
    """Recompute a v2 receipt against trusted expected scope and stored output.

    This verifies internal consistency, not a signature or proof of a real
    external action. Callers should bind expected context, inputs and registered
    tool/capability independently from the immutable job and plan records.
    """
    try:
        _identity(tenant_id, "tenant")
        if type(result) is not dict or "output" not in result:
            return False
        receipt = result.get("receipt")
        if type(receipt) is not dict or set(receipt) != {"schema", "tool", "capability", "tenant_id", "input_digest", "context", "evidence_digest"}:
            return False
        if receipt["schema"] != TOOL_SCHEMA or receipt["tenant_id"] != tenant_id:
            return False
        if type(receipt["tool"]) is not str or not _NAME.fullmatch(receipt["tool"]):
            return False
        _identity(receipt["capability"], "capability")
        if capability is not None and receipt["capability"] != capability:
            return False
        if tool_name is not None and receipt["tool"] != tool_name:
            return False
        recorded = receipt["evidence_digest"]
        digest = result.get("evidence_digest")
        input_digest = receipt["input_digest"]
        if any(type(d) is not str or not _DIGEST.fullmatch(d) for d in (recorded, digest, input_digest)):
            return False
        if not hmac.compare_digest(recorded, digest):
            return False
        if type(receipt["context"]) is not dict:
            return False
        actual_context = _canonical(receipt["context"], limit=MAX_CONTEXT_BYTES)
        if context is not None and (type(context) is not dict or actual_context != _canonical(context, limit=MAX_CONTEXT_BYTES)):
            return False
        if args is not None and (type(args) is not dict or not hmac.compare_digest(input_digest, _digest(args))):
            return False
        _canonical(result["output"])
        metadata = {k: v for k, v in receipt.items() if k != "evidence_digest"}
        return hmac.compare_digest(recorded, _receipt_digest(metadata, result["output"]))
    except (ToolError, TypeError, ValueError, KeyError, UnicodeError, RecursionError):
        return False


class ToolRegistry:
    def __init__(self):
        self._tools: dict[str, dict] = {}

    def register(self, name: str, capability: str, handler, description: str = "", inputs: dict | None = None):
        if type(name) is not str or not _NAME.fullmatch(name):
            raise ToolError("invalid tool name")
        _identity(capability, "capability")
        if not callable(handler):
            raise ToolError("tool handler must be callable")
        if type(description) is not str:
            raise ToolError("tool description must be text")
        if name in self._tools:
            raise ToolError("tool name already registered")
        schema = json.loads(_canonical({"type": "object"} if inputs is None else inputs, limit=MAX_SCHEMA_BYTES))
        _schema_check(schema)
        if schema["type"] != "object":
            raise ToolError("tool input schema must be an object")
        self._tools[name] = {"name": name, "capability": capability, "handler": handler,
                             "description": description[:300], "inputs": schema}

    def names(self) -> list[str]:
        return sorted(self._tools)

    def describe(self, name: str) -> dict:
        t = self._get(name)
        # No caller may silently weaken a registered schema via a nested alias.
        return {"name": name, "capability": t["capability"], "description": t["description"],
                "inputs": json.loads(_canonical(t["inputs"], limit=MAX_SCHEMA_BYTES))}

    def _get(self, name: str) -> dict:
        if type(name) is not str:
            raise ToolError("invalid tool name")
        t = self._tools.get(name)
        if t is None:
            raise ToolError("unknown tool")
        return t

    def invoke(self, name: str, args: dict, *, granted: set[str] | list[str], tenant_id: str,
               signal=None, context: dict | None = None, _approval_granted: bool = False) -> dict:
        """Validate, invoke and issue a bounded, tenant- and context-bound receipt."""
        t = self._get(name)
        _identity(tenant_id, "tenant")
        if consequential(name, t["capability"]) and not _approval_granted:
            raise ToolError("consequential tool requires approved execution (invoke_approved)")
        if not isinstance(granted, (set, list, tuple, frozenset)) or any(type(cap) is not str for cap in granted) or t["capability"] not in granted:
            raise ToolError("required capability is not granted")
        if type(args) is not dict:
            raise ToolError("tool arguments must be an object")
        canonical_args = _canonical(args)
        clean_args = json.loads(canonical_args)
        _validate(clean_args, t["inputs"])
        if context is not None and type(context) is not dict:
            raise ToolError("tool execution context must be an object")
        clean_context = json.loads(_canonical(context if context is not None else {}, limit=MAX_CONTEXT_BYTES))
        # Snapshot permitted inputs before passing a detached copy to the handler.
        metadata = {"schema": TOOL_SCHEMA, "tool": name, "capability": t["capability"], "tenant_id": tenant_id,
                    "input_digest": "sha256:" + hashlib.sha256(canonical_args).hexdigest(), "context": clean_context}
        _check_cancelled(signal)
        try:
            out = t["handler"](clean_args, {"tenant_id": tenant_id, "signal": signal})
        except Exception as exc:
            # The handler is not trusted to keep exception text free of secrets.
            raise ToolError("tool %s failed: %s" % (name, type(exc).__name__)) from None
        _check_cancelled(signal)
        clean_out = json.loads(_canonical(out))
        evidence = _receipt_digest(metadata, clean_out)
        _check_cancelled(signal)
        return {"output": clean_out, "evidence_digest": evidence,
                "receipt": {**metadata, "evidence_digest": evidence}}

    def invoke_approved(self, name: str, args: dict, *, granted: set[str] | list[str], tenant_id: str,
                        conn, approval_id: str, requester: str, executor: str, idempotency_key: str,
                        signal=None, context: dict | None = None) -> dict:
        """Invoke a consequential tool under a single-use approval bound to the
        exact tool name, arguments, grant set and context. Consumption and a
        durable execution intent are recorded before the handler runs; a crash
        mid-handler leaves an uncertain intent for reconciliation rather than
        silently re-running the side effect."""
        from . import approvals
        t = self._get(name)
        _identity(tenant_id, "tenant")
        if not isinstance(granted, (set, list, tuple, frozenset)) or any(type(cap) is not str for cap in granted) or t["capability"] not in granted:
            raise ToolError("required capability is not granted")
        action = "tool.invoke:" + t["capability"]
        payload = {"tool": name, "args": args, "granted": sorted(set(granted)),
                   "context": context if context is not None else {}}

        def _run(_provider_key):
            return self.invoke(name, args, granted=granted, tenant_id=tenant_id, signal=signal,
                               context=context, _approval_granted=True)

        return approvals.execute_external(conn, tenant_id, approval_id, action, payload, requester,
                                          executor, idempotency_key, _run)


CONSEQUENTIAL_CAPABILITY_PREFIXES = ("payment", "finance.write", "delete", "publish", "deploy",
                                     "role.change", "credential", "transfer", "purchase")


def consequential(name: str, capability: str) -> bool:
    """True when a tool may cause an irreversible/high-impact external effect."""
    cap = (capability or "").lower()
    nm = (name or "").lower()
    if any(cap == p or cap.startswith(p + ".") for p in CONSEQUENTIAL_CAPABILITY_PREFIXES):
        return True
    return any(k in nm for k in ("pay", "publish", "delete", "deploy", "transfer", "purchase"))


def default_registry(workspace_root: str | None = None, *, workspace_tenant: str | None = None,
                     isolated_runner=None) -> ToolRegistry:
    """Small deterministic read-only tool set available offline. Filesystem and
    terminal tools are only registered when an explicit tenant workspace root is
    supplied (WP-071/072) and remain capability-gated inside this boundary.
    Bind workspace_tenant explicitly for service use. Legacy direct callers bind
    a private registry to the first authenticated tenant; never share an unbound
    registry between tenants. Terminal execution needs a trusted, separately
    qualified isolated runner; a working host subprocess is not isolation."""
    if workspace_tenant is not None:
        _identity(workspace_tenant, "tenant")
    if isolated_runner is not None and (not callable(isolated_runner) or not workspace_root or workspace_tenant is None):
        raise ToolError("isolated runner requires an explicit tenant workspace")
    r = ToolRegistry()
    no_args = {"type": "object", "additionalProperties": False}
    r.register("crm.list_accounts", "crm.read",
               lambda a, ctx: {"accounts": list(ctx["tenant_id"] and []) or ["(no accounts provisioned)"], "simulated": True},
               "List CRM accounts for the tenant (placeholder)", inputs=no_args)
    r.register("finance.trial_balance", "finance.read",
               lambda a, ctx: {"tenant_id": ctx["tenant_id"], "note": "use /api/v1/trial-balance for live figures", "simulated": True},
               "Read-only finance summary (placeholder)", inputs=no_args)
    if workspace_root:
        from . import sandbox
        jail = sandbox.WorkspaceJail(workspace_root)
        bound_tenant = workspace_tenant
        binding_lock = threading.Lock()

        def check_workspace(ctx):
            nonlocal bound_tenant
            with binding_lock:
                if bound_tenant is None:
                    bound_tenant = ctx["tenant_id"]
                if ctx["tenant_id"] != bound_tenant:
                    raise ToolError("workspace tenant mismatch")

        def read_workspace(args, ctx):
            check_workspace(ctx)
            return jail.read(args["path"])

        def write_workspace(args, ctx):
            check_workspace(ctx)
            return jail.write(args["path"], args["text"])

        def run_workspace(args, ctx):
            check_workspace(ctx)
            if isolated_runner is None:
                raise ToolError("terminal isolation backend is not configured")
            return sandbox.run_command(jail, args["argv"], timeout=args.get("timeout", 10),
                                       runner=isolated_runner)
        r.register("fs.read", "fs.read",
                   read_workspace,
                   "Read a UTF-8 text file inside the tenant workspace",
                   inputs={"type": "object", "additionalProperties": False, "required": ["path"],
                           "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 400}}})
        r.register("fs.write", "fs.write",
                   write_workspace,
                   "Atomically write a UTF-8 text file inside the tenant workspace",
                   inputs={"type": "object", "additionalProperties": False, "required": ["path", "text"],
                           "properties": {"path": {"type": "string", "minLength": 1, "maxLength": 400},
                                          "text": {"type": "string", "maxLength": 1000000}}})
        r.register("terminal.run", "terminal.run",
                   run_workspace,
                   "Run an allowlisted argv command via an explicitly configured isolated runner",
                   inputs={"type": "object", "additionalProperties": False, "required": ["argv"],
                           "properties": {"argv": {"type": "array", "minItems": 1, "maxItems": 64,
                                                   "items": {"type": "string", "minLength": 1, "maxLength": 1000}},
                                          "timeout": {"type": "number", "minimum": 0.1, "maximum": 120}}})
    def _mat():
        from . import mat as mat_mod
        return mat_mod.default_adapter()
    r.register("mat.records", "mat.read",
               lambda a, ctx: {"records": _mat().records()[:200],
                               "repository": "jayprophit/Materials-Atlas-Table-Codex---MAT",
                               "revision": _mat().revision},
               "List canonical MAT scientific records (read-only snapshot)",
               inputs={"type": "object", "additionalProperties": False,
                       "properties": {"record_class": {"type": "string", "maxLength": 40}}})
    r.register("mat.lookup", "mat.read",
               lambda a, ctx: _mat().get(a["mat_id"]),
               "Look up one canonical MAT record with validation and provenance",
               inputs={"type": "object", "additionalProperties": False, "required": ["mat_id"],
                       "properties": {"mat_id": {"type": "string", "minLength": 1, "maxLength": 20}}})
    r.register("mat.element", "mat.read",
               lambda a, ctx: _mat().element(a["identifier"]),
               "Look up a chemical element by atomic number, symbol or name in MAT",
               inputs={"type": "object", "additionalProperties": False, "required": ["identifier"],
                       "properties": {"identifier": {"type": "string", "minLength": 1, "maxLength": 40}}})
    r.register("mat.properties", "mat.read",
               lambda a, ctx: _mat().properties(a["mat_id"]),
               "Extract valued properties with units and source attribution from a MAT record",
               inputs={"type": "object", "additionalProperties": False, "required": ["mat_id"],
                       "properties": {"mat_id": {"type": "string", "minLength": 1, "maxLength": 20}}})
    r.register("mat.source", "mat.read",
               lambda a, ctx: _mat().source(a["source_id"]),
               "Resolve a MAT scientific source ID or alias with registry provenance",
               inputs={"type": "object", "additionalProperties": False, "required": ["source_id"],
                       "properties": {"source_id": {"type": "string", "minLength": 1, "maxLength": 80}}})
    r.register("mat.search", "mat.read",
               lambda a, ctx: {"results": _mat().search(a["query"], record_class=a.get("record_class"),
                                                         limit=a.get("limit", 25)),
                               "revision": _mat().revision},
               "Search canonical MAT records by name, symbol, atomic number or ID",
               inputs={"type": "object", "additionalProperties": False, "required": ["query"],
                       "properties": {"query": {"type": "string", "minLength": 1, "maxLength": 120},
                                      "record_class": {"type": "string", "maxLength": 40},
                                      "limit": {"type": "integer", "minimum": 1, "maximum": 100}}})
    r.register("report.render", "report.render",
               lambda a, ctx: {"report": a.get("title") or "Business report", "lines": a.get("lines", [])},
               "Render a deterministic structured report", inputs={"type": "object", "additionalProperties": False,
                   "properties": {"title": {"type": "string", "maxLength": 200},
                                  "lines": {"type": "array", "maxItems": 100, "items": {"type": "string", "maxLength": 500}}}})
    return r
