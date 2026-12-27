"""WP-071/072: sandboxed filesystem + terminal primitives (deterministic local evidence)."""
from __future__ import annotations
import os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import sandbox as S


class TestJail(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(os.path.join(self._td.name, "ws")); os.makedirs(self.root)
        self.jail = S.WorkspaceJail(self.root)
    def tearDown(self):
        self._td.cleanup()

    def test_read_write_list_roundtrip(self):
        w = self.jail.write("notes/a.txt", "hello")
        self.assertEqual(w, {"path": "notes/a.txt", "bytes": 5})
        self.assertEqual(self.jail.read("notes/a.txt")["text"], "hello")
        self.assertEqual(self.jail.list("notes"), ["a.txt"])
        with self.assertRaises(S.SandboxError): self.jail.read("notes/missing.txt")
        with self.assertRaises(S.SandboxError): self.jail.read("notes")
        with self.assertRaises(S.SandboxError): self.jail.list("nope")

    def test_traversal_absolute_and_symlink_escape_refused(self):
        secret = os.path.join(self._td.name, "secret.txt")
        open(secret, "w").write("top secret")
        for bad in ("../secret.txt", "/etc/passwd", "a/../../secret.txt", "x\x00y", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(S.SandboxError): self.jail.read(bad)
                with self.assertRaises(S.SandboxError): self.jail.write(bad, "x")
        os.symlink(secret, os.path.join(self.root, "link.txt"))
        with self.assertRaises(S.SandboxError): self.jail.read("link.txt")     # realpath escape

    def test_size_limits(self):
        with self.assertRaises(S.SandboxError): self.jail.write("big.txt", "x" * (S.MAX_WRITE_BYTES + 1))
        with self.assertRaises(S.SandboxError): self.jail.write("bin.dat", b"\xff".decode("latin1") or "ok") if False else self.jail.write("ok.txt", 123)


class TestTerminal(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.root = self._td.name
        self.jail = S.WorkspaceJail(self.root)

    def tearDown(self):
        self._td.cleanup()

    def test_allowlist_and_metacharacter_refusal(self):
        calls = []
        runner = lambda argv, cwd, timeout: (calls.append((argv, cwd, timeout)) or {"stdout": "ok", "stderr": "", "returncode": 0})
        out = S.run_command(self.jail, ["ls", "-la"], runner=runner)
        self.assertEqual(out["stdout"], "ok"); self.assertEqual(out["returncode"], 0)
        self.assertEqual(calls[0][1], self.root); self.assertEqual(calls[0][2], 10.0)
        for bad in (["rm", "-rf", "/"], ["curl", "http://x"], "ls; cat /etc/passwd", ["ls", "|", "sh"], [], "a\x00b"):
            with self.subTest(bad=bad):
                with self.assertRaises(S.SandboxError): S.run_command(self.jail, bad, runner=runner)
        with self.assertRaises(S.SandboxError): S.run_command(self.jail, ["ls"], timeout=0, runner=runner)
        with self.assertRaises(S.SandboxError): S.run_command(self.jail, ["ls"], timeout=999, runner=runner)
        self.assertEqual(len(calls), 1)                      # nothing disallowed reached the runner

    def test_output_cap_and_truncation_flag(self):
        runner = lambda argv, cwd, timeout: {"stdout": "x" * 100_000, "stderr": "e", "returncode": 2, "truncated": True}
        out = S.run_command(self.jail, ["ls"], runner=runner, max_output=50)
        self.assertEqual(len(out["stdout"]), 50); self.assertTrue(out["truncated"]); self.assertEqual(out["returncode"], 2)

    def test_real_subprocess_when_available(self):
        try:
            import subprocess
        except ImportError:
            self.skipTest("no subprocess support in this environment")
        try:
            out = S.run_command(self.jail, ["echo", "hi"], allowlist=("echo",), timeout=5)
        except S.SandboxError as exc:
            self.skipTest("subprocess unavailable here: %s" % exc)
        self.assertEqual(out["returncode"], 0); self.assertEqual(out["stdout"].strip(), "hi")


class TestSandboxTools(unittest.TestCase):
    def test_workspace_tools_require_capability_and_stay_in_jail(self):
        from server import tools
        td = tempfile.TemporaryDirectory(); root = os.path.join(td.name, "ws"); os.makedirs(root)
        try:
            # Test-only adapter exercises the real subprocess path when supported.
            # Production must supply a genuinely isolated backend instead.
            def diagnostic_runner(argv, cwd, timeout):
                return S.run_command(S.WorkspaceJail(cwd), argv, timeout=timeout)
            reg = tools.default_registry(workspace_root=root, workspace_tenant="tn_a",
                                         isolated_runner=diagnostic_runner)
            self.assertIn("fs.read", reg.names()); self.assertIn("fs.write", reg.names()); self.assertIn("terminal.run", reg.names())
            reg.invoke("fs.write", {"path": "a.txt", "text": "hi"}, granted={"fs.write"}, tenant_id="tn_a")
            got = reg.invoke("fs.read", {"path": "a.txt"}, granted={"fs.read"}, tenant_id="tn_a")
            self.assertEqual(got["output"], {"path": "a.txt", "text": "hi", "bytes": 2})
            self.assertRegex(got["evidence_digest"], r"^sha256:[0-9a-f]{64}$")
            with self.assertRaises(tools.ToolError): reg.invoke("fs.read", {"path": "../x"}, granted={"fs.read"}, tenant_id="tn_a")
            with self.assertRaises(tools.ToolError): reg.invoke("fs.read", {"path": "a.txt"}, granted={"crm.read"}, tenant_id="tn_a")
            # terminal.run: real execution where the OS permits it, explicit refusal otherwise
            try:
                run = reg.invoke("terminal.run", {"argv": ["ls"]}, granted={"terminal.run"}, tenant_id="tn_a")
            except tools.ToolError as exc:
                self.assertIn("SandboxError", str(exc))     # e.g. iOS: handler failure sanitised to type name
            else:
                self.assertEqual(run["output"]["returncode"], 0)
                self.assertIn("a.txt", run["output"]["stdout"])
                self.assertEqual(run["receipt"]["tool"], "terminal.run")
            with self.assertRaises(tools.ToolError):
                reg.invoke("terminal.run", {"argv": ["rm", "-rf", "/"]}, granted={"terminal.run"}, tenant_id="tn_a")
            self.assertNotIn("fs.read", tools.default_registry().names())   # no workspace → no fs tools
        finally:
            td.cleanup()


class TestToolBoundaryRegression(unittest.TestCase):
    """Guard: the hardened ergynth.tool/2 boundary must remain in place (P0 regression)."""
    def test_v2_schema_depth_context_and_sandbox_tools(self):
        from server import tools
        self.assertEqual(tools.TOOL_SCHEMA, "ergynth.tool/2")
        self.assertTrue(hasattr(tools, "MAX_JSON_DEPTH"))
        td = tempfile.TemporaryDirectory(); root = os.path.join(td.name, "ws"); os.makedirs(root)
        try:
            reg = tools.default_registry(workspace_root=root)
            out = reg.invoke("fs.write", {"path": "a.txt", "text": "hi"}, granted={"fs.write"},
                             tenant_id="tn_a", context={"run": "r1"})
            self.assertEqual(out["receipt"]["schema"], "ergynth.tool/2")
            self.assertEqual(out["receipt"]["context"], {"run": "r1"})
            self.assertTrue(out["receipt"]["input_digest"].startswith("sha256:"))
            self.assertTrue(tools.verify_receipt(out, tenant_id="tn_a", capability="fs.write",
                                                 tool_name="fs.write", args={"path": "a.txt", "text": "hi"},
                                                 context={"run": "r1"}))
            with self.assertRaises(tools.ToolError):
                reg.invoke("fs.read", {"path": "a.txt"}, granted={"fs.read"}, tenant_id="tn_a", context="not-obj")
            deep = {"a": {}}
            for _ in range(tools.MAX_JSON_DEPTH + 2): deep = {"a": deep}
            with self.assertRaises(tools.ToolError):
                reg.invoke("fs.write", {"path": "d.json", "text": "x"}, granted={"fs.write"}, tenant_id="tn_a", context=deep)
            with self.assertRaises(tools.ToolError):
                reg.invoke("fs.write", {"path": "a.txt", "text": "x", "extra": 1}, granted={"fs.write"}, tenant_id="tn_a")
        finally:
            td.cleanup()


class TestSandboxHardening(unittest.TestCase):
    def test_terminal_requires_explicit_isolated_backend(self):
        from server import tools
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as root:
            reg = tools.default_registry(workspace_root=root, workspace_tenant="tn_a")
            with patch.object(S, "run_command") as run:
                with self.assertRaises(tools.ToolError):
                    reg.invoke("terminal.run", {"argv": ["ls"]}, granted={"terminal.run"}, tenant_id="tn_a")
                run.assert_not_called()
            with self.assertRaises(tools.ToolError):
                tools.default_registry(workspace_root=root, isolated_runner=lambda *a: {})
            calls = []
            def isolated_fixture(argv, cwd, timeout):
                calls.append((argv, cwd, timeout))
                return {"stdout": "fixture", "returncode": 0}
            reg = tools.default_registry(workspace_root=root, workspace_tenant="tn_a", isolated_runner=isolated_fixture)
            result = reg.invoke("terminal.run", {"argv": ["ls"]}, granted={"terminal.run"}, tenant_id="tn_a")
            self.assertEqual(result["output"]["stdout"], "fixture")
            self.assertTrue(tools.verify_receipt(result, tenant_id="tn_a", tool_name="terminal.run"))
            with self.assertRaises(tools.ToolError):
                reg.invoke("terminal.run", {"argv": ["ls"]}, granted={"terminal.run"}, tenant_id="tn_b")
            self.assertEqual(len(calls), 1)

    def test_workspace_tenant_binding(self):
        from server import tools
        with tempfile.TemporaryDirectory() as root:
            for reg in (tools.default_registry(workspace_root=root, workspace_tenant="tn_a"),
                        tools.default_registry(workspace_root=root)):
                reg.invoke("fs.write", {"path": "a", "text": "private"}, granted={"fs.write"}, tenant_id="tn_a")
                with self.assertRaises(tools.ToolError):
                    reg.invoke("fs.read", {"path": "a"}, granted={"fs.read"}, tenant_id="tn_b")
                with self.assertRaises(tools.ToolError):
                    reg.invoke("fs.write", {"path": "a", "text": "changed"}, granted={"fs.write"}, tenant_id="tn_b")
                self.assertEqual(reg.invoke("fs.read", {"path": "a"}, granted={"fs.read"}, tenant_id="tn_a")["output"]["text"], "private")

    def test_links_and_temporary_file_safety(self):
        with tempfile.TemporaryDirectory() as td:
            root = os.path.join(td, "ws")
            os.mkdir(root)
            outside = os.path.join(td, "outside")
            with open(outside, "w") as f:
                f.write("private")
            jail = S.WorkspaceJail(root)
            os.link(outside, os.path.join(root, "hard"))
            os.symlink(td, os.path.join(root, "dir"))
            os.symlink(outside, os.path.join(root, "a.tmp~"))
            for path in ("hard", "dir/outside", "a.tmp~"):
                with self.subTest(path=path):
                    with self.assertRaises(S.SandboxError):
                        jail.read(path)
                    with self.assertRaises(S.SandboxError):
                        jail.write(path, "changed")
            jail.write("a", "safe")
            with open(outside) as f:
                self.assertEqual(f.read(), "private")

    def test_direct_runner_refuses_unsafe_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            jail = S.WorkspaceJail(root)
            calls = []
            def runner(*args):
                calls.append(args)
                return {"stdout": "", "stderr": "long", "returncode": 1}
            for argv in ("ls", ["/usr/bin/ls"], ["sh"], ["python3"], ["git"]):
                with self.subTest(argv=argv), self.assertRaises(S.SandboxError):
                    S.run_command(jail, argv, runner=runner)
            for timeout in (float("nan"), float("inf"), True):
                with self.assertRaises(S.SandboxError):
                    S.run_command(jail, ["ls"], timeout=timeout, runner=runner)
            self.assertEqual(calls, [])
            out = S.run_command(jail, ["ls"], runner=runner, max_output=2)
            self.assertTrue(out["truncated"])
            self.assertEqual(out["stderr"], "lo")


if __name__ == "__main__":
    unittest.main()
