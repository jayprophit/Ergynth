"""Focused regressions for the bounded tool boundary and v2 receipts."""
from __future__ import annotations

import copy
import math
import threading
import unittest

from server import tools


SCHEMA = {
    "type": "object", "required": ["count", "nested"], "additionalProperties": False,
    "properties": {
        "count": {"type": "integer", "minimum": 1, "maximum": 4},
        "nested": {"type": "object", "required": ["items"], "additionalProperties": False,
                   "properties": {"items": {"type": "array", "minItems": 1, "maxItems": 2,
                                            "items": {"type": "string", "enum": ["a", "b"]}}}},
        "enabled": {"type": "boolean"},
    },
}
VALID = {"count": 2, "nested": {"items": ["a"]}, "enabled": True}
CONTEXT = {"plan_id": "plan-1", "revision": 2, "step_key": "read", "job_id": "job-1", "agent_id": "agent-1"}


class ToolBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.registry = tools.ToolRegistry()
        def record(args, ctx):
            self.calls.append(copy.deepcopy(args))
            return {"received": args, "scope": ctx["tenant_id"]}
        self.registry.register("demo.read", "demo.read", record, inputs=copy.deepcopy(SCHEMA))

    def invoke(self, args, **kwargs):
        return self.registry.invoke("demo.read", args, granted={"demo.read"}, tenant_id="tenant-a", **kwargs)

    def test_valid_and_required_types_nested_and_ranges(self):
        result = self.invoke(copy.deepcopy(VALID), context=CONTEXT)
        self.assertEqual(result["output"]["received"], VALID)
        self.assertEqual(len(self.calls), 1)
        bad = [
            {}, {"count": 2, "nested": {}}, {**VALID, "count": "2"}, {**VALID, "count": True},
            {**VALID, "count": 2.0}, {**VALID, "count": 0}, {**VALID, "count": 5},
            {**VALID, "enabled": "true"}, {**VALID, "extra": True}, {**VALID, "nested": []},
            {**VALID, "nested": {"items": ["z"]}}, {**VALID, "nested": {"items": ["a", "b", "a"]}},
            {**VALID, "nested": {"items": []}}, {**VALID, "nested": {"items": [1]}},
        ]
        for invalid in bad:
            with self.subTest(invalid=invalid), self.assertRaises(tools.ToolError):
                self.invoke(invalid)
        self.assertEqual(len(self.calls), 1)

    def test_schema_validation_fails_closed_and_is_immutable(self):
        unsupported = [
            {}, {"type": ["object", "null"]}, {"type": "object", "$ref": "#/defs/missing"},
            {"type": "object", "properties": {"value": {"type": "string", "pattern": "a"}}},
            {"type": "object", "required": ["missing"]}, {"type": "object", "additionalProperties": "yes"},
            {"type": "object", "minProperties": 2, "maxProperties": 1},
            {"type": "object", "properties": {"n": {"type": "integer", "maximum": True}}},
        ]
        r = tools.ToolRegistry()
        for schema in unsupported:
            with self.subTest(schema=schema), self.assertRaises(tools.ToolError):
                r.register("x.invalid", "read", lambda a, c: None, inputs=schema)
        mutable = copy.deepcopy(SCHEMA)
        r.register("x.immutable", "read", lambda a, c: a, inputs=mutable)
        mutable["required"].clear()
        desc = r.describe("x.immutable")
        desc["inputs"]["required"].clear()
        with self.assertRaises(tools.ToolError):
            r.invoke("x.immutable", {}, granted={"read"}, tenant_id="t")
        with self.assertRaises(tools.ToolError):
            r.register("x.immutable", "read", lambda a, c: a)

    def test_bounded_strict_json_inputs_outputs_and_context(self):
        calls = []
        r = tools.ToolRegistry()
        r.register("x.echo", "read", lambda a, c: calls.append(a) or a)
        cyc = []; cyc.append(cyc)
        deep = []
        for _ in range(tools.MAX_JSON_DEPTH + 2):
            deep = [deep]
        invalid_values = [math.nan, math.inf, -math.inf, 2**257, {1: "integer key"}, ("tuple",),
                          {"set"}, "\ud800", cyc, deep, "a" * (tools.MAX_JSON_BYTES + 1),
                          [None] * (tools.MAX_JSON_NODES + 1), "\n" * tools.MAX_JSON_BYTES]
        for value in invalid_values:
            with self.subTest(type=type(value).__name__), self.assertRaises(tools.ToolError):
                r.invoke("x.echo", {"value": value}, granted={"read"}, tenant_id="t")
        self.assertEqual(calls, [])
        for value in (math.nan, {1: "key"}, "x" * (tools.MAX_JSON_BYTES + 1), cyc):
            rr = tools.ToolRegistry()
            rr.register("x.output", "read", lambda a, c, v=value: v)
            with self.assertRaises(tools.ToolError):
                rr.invoke("x.output", {}, granted={"read"}, tenant_id="t")
        with self.assertRaises(tools.ToolError):
            self.invoke(VALID, context={"oversize": "x" * tools.MAX_CONTEXT_BYTES})
        self.assertEqual(self.calls, [])

    def test_cancellation_callable_and_event_pre_and_post_handler(self):
        event = threading.Event(); event.set()
        for signal in (event, lambda: True, object(), lambda: 1):
            with self.assertRaises(tools.ToolError):
                self.invoke(VALID, signal=signal)
        self.assertEqual(self.calls, [])
        def broken():
            raise RuntimeError("private signal detail")
        with self.assertRaisesRegex(tools.ToolError, "failed closed"):
            self.invoke(VALID, signal=broken)
        self.assertEqual(self.calls, [])
        event.clear()
        r = tools.ToolRegistry()
        def cancels(args, ctx):
            event.set()
            return {"must_not_publish": True}
        r.register("x.work", "read", cancels)
        for signal in (event, event.is_set):
            event.clear()
            with self.assertRaisesRegex(tools.ToolError, "cancelled"):
                r.invoke("x.work", {}, granted={"read"}, tenant_id="t", signal=signal)
        event.clear()
        self.assertEqual(self.invoke(VALID, signal=event)["output"]["received"], VALID)

    def test_receipt_is_recomputed_and_scope_bound(self):
        result = self.invoke(VALID, context=CONTEXT)
        expected = {"tenant_id": "tenant-a", "capability": "demo.read", "tool_name": "demo.read", "args": VALID, "context": CONTEXT}
        self.assertTrue(tools.verify_receipt(result, **expected))
        self.assertEqual(result["receipt"]["schema"], tools.TOOL_SCHEMA)
        for changes in ({"tenant_id": "tenant-b"}, {"capability": "other"}, {"tool_name": "x.other"},
                        {"args": {**VALID, "count": 3}}, {"context": {**CONTEXT, "revision": 3}},
                        {"context": {**CONTEXT, "job_id": "job-2"}}):
            self.assertFalse(tools.verify_receipt(result, **{**expected, **changes}))
        for field, value in (("tool", "x.other"), ("capability", "other"), ("tenant_id", "tenant-b"),
                             ("schema", "ergynth.tool/1"), ("input_digest", "sha256:" + "a" * 64),
                             ("context", {**CONTEXT, "step_key": "other"}), ("evidence_digest", "sha256:" + "a" * 64)):
            tampered = copy.deepcopy(result)
            tampered["receipt"][field] = value
            self.assertFalse(tools.verify_receipt(tampered, **expected))
        tampered = copy.deepcopy(result); tampered["output"]["received"]["count"] = 4
        self.assertFalse(tools.verify_receipt(tampered, **expected))
        self.assertFalse(tools.verify_receipt({"evidence_digest": result["evidence_digest"]}, **expected))
        self.assertFalse(tools.verify_receipt({**result, "evidence_digest": "sha256:" + "a" * 64}, **expected))
        self.assertNotEqual(self.invoke(VALID, context={**CONTEXT, "revision": 3})["evidence_digest"], result["evidence_digest"])

    def test_detached_arguments_and_sanitised_handler_errors(self):
        r = tools.ToolRegistry()
        def mutate(args, ctx):
            args["nested"]["items"].append("b")
            return args
        r.register("x.mutate", "read", mutate)
        initial = copy.deepcopy(VALID)
        returned = r.invoke("x.mutate", initial, granted={"read"}, tenant_id="t")
        self.assertEqual(initial, VALID)
        self.assertTrue(tools.verify_receipt(returned, tenant_id="t", args=VALID))
        def fail(args, ctx):
            raise tools.ToolError("do not leak secret")
        r.register("x.fail", "read", fail)
        with self.assertRaises(tools.ToolError) as caught:
            r.invoke("x.fail", {}, granted={"read"}, tenant_id="t")
        self.assertNotIn("secret", str(caught.exception))

    def test_placeholder_tools_are_labelled_and_schema_enforced(self):
        r = tools.default_registry()
        for name, cap in (("crm.list_accounts", "crm.read"), ("finance.trial_balance", "finance.read")):
            result = r.invoke(name, {}, granted={cap}, tenant_id="t")
            self.assertTrue(result["output"]["simulated"])
            self.assertTrue(tools.verify_receipt(result, tenant_id="t", capability=cap, tool_name=name, args={}))
        report = r.invoke("report.render", {}, granted={"report.render"}, tenant_id="t")
        self.assertEqual(report["output"]["report"], "Business report")
        for bad in ({"lines": "string"}, {"lines": [1]}, {"title": "x" * 201}, {"unknown": 1}):
            with self.assertRaises(tools.ToolError):
                r.invoke("report.render", bad, granted={"report.render"}, tenant_id="t")
        with self.assertRaises(tools.ToolError):
            r.invoke("report.render", {}, granted="report.render", tenant_id="t")


if __name__ == "__main__":
    unittest.main()
