"""Safe tool registry for isolated actual-repository self-development workspaces."""
from __future__ import annotations

import hashlib, io, os, sys, unittest
from pathlib import Path
from . import self_development as sd, tools

PROTECTED = sd.PROTECTED_PREFIXES


def _safe_rel(path):
    p = str(path or "").replace("\\", "/")
    if not p or p.startswith("/") or "\x00" in p or any(x in ("", ".", "..") for x in p.split("/")):
        raise ValueError("unsafe repository path")
    return p


def build_repo_registry(root: str, *, max_read_chars: int = 30000, allowed_write_prefixes=None):
    base = Path(root).resolve()
    r = tools.ToolRegistry()
    write_prefixes = tuple(allowed_write_prefixes) if allowed_write_prefixes else None

    def _path(p):
        rel = _safe_rel(p)
        full = (base / rel).resolve()
        if base != full and base not in full.parents:
            raise ValueError("path escapes workspace")
        if os.path.islink(base / rel):
            raise ValueError("symlink paths rejected")
        if sd.is_protected(rel) or (write_prefixes is not None and not rel.startswith(write_prefixes)):
            raise ValueError("protected or non-authorised path: " + rel)
        return rel, full

    def list_files(a, ctx):
        out = []
        for dp, dn, fn in os.walk(base):
            dn[:] = sorted(d for d in dn if d not in sd.IGNORED_DIRS and d not in (".hive", "docs/evidence"))
            for f in sorted(fn):
                rel = os.path.relpath(os.path.join(dp, f), base).replace(os.sep, "/")
                if rel.endswith((".pyc", ".pyo")): continue
                out.append(rel)
                if len(out) >= 1200: return {"files": out, "truncated": True}
        return {"files": out, "count": len(out)}

    def read_file(a, ctx):
        rel, full = _path(a.get("path"))
        if not full.is_file(): raise ValueError("file not found")
        text = full.read_text(encoding="utf-8", errors="replace")
        limit = min(int(a.get("max_chars", max_read_chars)), max_read_chars)
        digest = "sha256:" + hashlib.sha256(full.read_bytes()).hexdigest()
        return {"path": rel, "content": text[:limit], "size": len(text), "digest": digest,
                "expected_digest": digest, "truncated": len(text) > limit}

    def create_file(a, ctx):
        rel, full = _path(a.get("path"))
        if full.exists(): raise ValueError("file already exists; use apply_patch")
        content = a.get("content")
        if not isinstance(content, str) or len(content) > 200000: raise ValueError("invalid content")
        if sd.SECRET_RE.search(content): raise ValueError("credential-like content rejected")
        full.parent.mkdir(parents=True, exist_ok=True); full.write_text(content, encoding="utf-8")
        digest = "sha256:" + hashlib.sha256(content.encode()).hexdigest()
        return {"ok": True, "path": rel, "digest": digest}

    def apply_patch(a, ctx):
        rel, full = _path(a.get("path"))
        if not full.is_file(): raise ValueError("file not found")
        raw = full.read_bytes(); current = "sha256:" + hashlib.sha256(raw).hexdigest()
        if a.get("expected_digest") and a.get("expected_digest") != current:
            raise ValueError("expected_digest mismatch")
        text = raw.decode("utf-8")
        for patch in a.get("patches") or []:
            find, repl = patch.get("find"), patch.get("replace")
            if not isinstance(find, str) or not find or not isinstance(repl, str): raise ValueError("invalid patch")
            if sd.SECRET_RE.search(repl): raise ValueError("credential-like content rejected")
            if text.count(find) != 1: raise ValueError("patch find text must match exactly once")
            text = text.replace(find, repl, 1)
        full.write_text(text, encoding="utf-8")
        digest = "sha256:" + hashlib.sha256(text.encode()).hexdigest()
        return {"ok": True, "path": rel, "digest": digest}

    def run_tests(a, ctx):
        modules = a.get("modules") or []
        if not isinstance(modules, list) or not modules or any(not isinstance(m, str) or not m for m in modules):
            raise ValueError("modules list required")
        old_path = list(sys.path); saved = {}
        for name in list(sys.modules):
            if name == "server" or name.startswith("server."):
                saved[name] = sys.modules.pop(name)
        sys.path.insert(0, str(base))
        stream = io.StringIO(); result = None
        try:
            loader = unittest.defaultTestLoader
            suite = loader.loadTestsFromNames(modules)
            result = unittest.TextTestRunner(stream=stream, verbosity=1).run(suite)
        finally:
            for name in list(sys.modules):
                if name == "server" or name.startswith("server."):
                    sys.modules.pop(name, None)
            sys.modules.update(saved)
            sys.path[:] = old_path
        out = stream.getvalue()[-6000:]
        return {"passed": bool(result and result.wasSuccessful() and result.testsRun > 0),
                "tests_run": result.testsRun if result else 0,
                "failures": len(result.failures) if result else 0,
                "errors": len(result.errors) if result else 0,
                "output": out,
                "output_sha256": "sha256:" + hashlib.sha256(out.encode()).hexdigest()}

    r.register("repo.list_files", "creation.read", list_files, "List files in isolated repository workspace",
               inputs={"type": "object", "additionalProperties": False, "properties": {}})
    r.register("repo.read_file", "creation.read", read_file, "Read one repository source file",
               inputs={"type": "object", "additionalProperties": False, "required": ["path"],
                       "properties": {"path": {"type": "string", "maxLength": 300}, "max_chars": {"type": "integer", "minimum": 64, "maximum": max_read_chars}}})
    r.register("repo.create_file", "creation.write", create_file, "Create a new non-protected repository file",
               inputs={"type": "object", "additionalProperties": False, "required": ["path", "content"],
                       "properties": {"path": {"type": "string", "maxLength": 300}, "content": {"type": "string", "maxLength": 200000}}})
    r.register("repo.apply_patch", "creation.write", apply_patch, "Apply exact find/replace patches to a repository file",
               inputs={"type": "object", "additionalProperties": False, "required": ["path", "patches"],
                       "properties": {"path": {"type": "string", "maxLength": 300},
                                      "expected_digest": {"type": "string", "maxLength": 120},
                                      "patches": {"type": "array", "minItems": 1, "maxItems": 20,
                                                  "items": {"type": "object", "additionalProperties": False,
                                                            "required": ["find", "replace"],
                                                            "properties": {"find": {"type": "string"}, "replace": {"type": "string"}}}}}})
    r.register("repo.run_python_tests", "creation.test", run_tests, "Run selected Python unittest modules from the isolated workspace",
               inputs={"type": "object", "additionalProperties": False, "required": ["modules"],
                       "properties": {"modules": {"type": "array", "minItems": 1, "maxItems": 20,
                                                  "items": {"type": "string", "maxLength": 200}}}})
    return r
