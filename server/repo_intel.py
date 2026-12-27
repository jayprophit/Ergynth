"""Repository intelligence engine (Wave 8 batch 9).

Imports local repository file sets or authorised GitHub repositories, performs
incremental file-level analysis, extracts language symbols/dependencies/tests/
security-sensitive files/architecture, ingests documentation into the knowledge
engine, maps requirements and links the repository into the persistent
development graph. Python uses syntax-aware AST parsing; other languages use
clearly labelled text-pattern analyzers through a plugin registry.
"""
from __future__ import annotations

import ntpath
import ast, base64, hashlib, json, os, re, secrets, urllib.request, urllib.parse
from . import auto_dev, creation, dev_graph, knowledge as kn

MAX_FILES = 1200
MAX_TOTAL_BYTES = 8 * 1024 * 1024
MAX_SINGLE_BYTES = 1024 * 1024
LANGUAGE_BY_EXT = {".py": "python", ".js": "javascript", ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript",
                   ".rs": "rust", ".c": "c", ".h": "c", ".cpp": "cpp", ".cc": "cpp", ".cs": "csharp", ".go": "go",
                   ".java": "java", ".kt": "kotlin", ".swift": "swift", ".sh": "shell", ".sql": "sql", ".html": "html",
                   ".htm": "html", ".css": "css", ".wasm": "wasm", ".asm": "assembly", ".s": "assembly",
                   ".json": "json", ".yaml": "yaml", ".yml": "yaml", ".toml": "toml", ".md": "markdown", ".txt": "text",
                   ".xml": "xml", ".csv": "csv"}
SECURITY_NAME_RE = re.compile(r"(auth|crypto|secret|token|password|permission|rbac|acl|budget|approval|\.env|dockerfile|workflow|migration|security)", re.I)
TEXT_EXT = set(LANGUAGE_BY_EXT) | {".md", ".rst", ".txt", ".ini", ".cfg", ".conf", ".lock", ".csv", ".tsv", ".xml", ".yaml", ".yml"}


class RepoError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _sha(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _norm_path(p: str) -> str:
    # Validate the original spelling. Stripping dots aliases .env to env.
    if (not isinstance(p, str) or len(p) > 400 or ntpath.splitdrive(p)[0]
            or chr(92) in p or chr(0) in p
            or any(part in ("", ".", "..") for part in p.split("/"))):
        raise RepoError("unsafe repository path: " + str(p)[:80])
    return p


def _language(path: str) -> str:
    ext = os.path.splitext(path.lower())[1]
    if path.lower() in ("dockerfile", "makefile"): return path.lower()
    return LANGUAGE_BY_EXT.get(ext, "unknown")


# ---------------- analyzer plugin registry ----------------
ANALYZERS = {}


def register_analyzer(ext: str, fn, mode: str = "text-pattern"):
    ANALYZERS[ext.lower()] = (fn, mode)


def _python_analyzer(path, content):
    symbols, deps = [], []
    try:
        tree = ast.parse(content)
    except SyntaxError as exc:
        return [], [], {"syntax_error": str(exc)[:200]}
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            symbols.append({"type": "function", "name": node.name, "parent": "", "line": getattr(node, "lineno", 0),
                            "signature": ("async def " if isinstance(node, ast.AsyncFunctionDef) else "def ") + node.name,
                            "exported": not node.name.startswith("_")})
        elif isinstance(node, ast.ClassDef):
            symbols.append({"type": "class", "name": node.name, "parent": "", "line": getattr(node, "lineno", 0),
                            "signature": "class " + node.name, "exported": not node.name.startswith("_")})
            for child in node.body:
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    symbols.append({"type": "method", "name": child.name, "parent": node.name,
                                    "line": getattr(child, "lineno", 0), "signature": "def " + child.name, "exported": False})
        elif isinstance(node, ast.Import):
            for a in node.names:
                deps.append({"name": a.name, "ecosystem": "python", "kind": "import", "spec": "", "line": node.lineno})
        elif isinstance(node, ast.ImportFrom) and node.module:
            deps.append({"name": node.module, "ecosystem": "python", "kind": "import", "spec": "", "line": node.lineno})
    return symbols, deps, {"syntax_ok": True}


_PATTERNS = {
    ".js": [(r"\bfunction\s+([A-Za-z_$][\w$]*)", "function"), (r"\bclass\s+([A-Za-z_$][\w$]*)", "class"),
            (r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\(", "function")],
    ".ts": [(r"\bfunction\s+([A-Za-z_$][\w$]*)", "function"), (r"\bclass\s+([A-Za-z_$][\w$]*)", "class"),
            (r"\binterface\s+([A-Za-z_$][\w$]*)", "interface"), (r"\btype\s+([A-Za-z_$][\w$]*)\s*=", "type")],
    ".rs": [(r"\bfn\s+([A-Za-z_][\w]*)", "function"), (r"\bstruct\s+([A-Za-z_][\w]*)", "class"),
            (r"\btrait\s+([A-Za-z_][\w]*)", "interface"), (r"\bmod\s+([A-Za-z_][\w]*)", "module")],
    ".go": [(r"\bfunc\s+([A-Za-z_][\w]*)", "function"), (r"\btype\s+([A-Za-z_][\w]*)\s+struct", "class"),
            (r"\btype\s+([A-Za-z_][\w]*)\s+interface", "interface")],
    ".java": [(r"\bclass\s+([A-Za-z_][\w]*)", "class"), (r"\binterface\s+([A-Za-z_][\w]*)", "interface"),
              (r"\b(?:public|private|protected)\s+[\w<>\[\]]+\s+([A-Za-z_][\w]*)\s*\(", "method")],
    ".c": [(r"\b(?:static\s+)?[\w\*]+\s+([A-Za-z_]\w*)\s*\([^;]*\)\s*\{", "function"), (r"\bstruct\s+([A-Za-z_]\w*)", "class")],
}


def _pattern_analyzer(ext):
    rules = _PATTERNS.get(ext, _PATTERNS[".js"])
    def analyze(path, content):
        symbols, deps = [], []
        for i, line in enumerate(content.splitlines(), 1):
            for pat, typ in rules:
                m = re.search(pat, line)
                if m:
                    symbols.append({"type": typ, "name": m.group(1), "parent": "", "line": i,
                                    "signature": line.strip()[:240], "exported": bool(re.search(r"\bexport\b|\bpub\b|\bpublic\b", line))})
            m = re.search(r"\bimport\b.*?from\s+['\"]([^'\"]+)['\"]|require\(['\"]([^'\"]+)['\"]\)", line)
            if m:
                deps.append({"name": m.group(1) or m.group(2), "ecosystem": {"js":"npm", "ts":"npm"}.get(ext.lstrip("."), "generic"),
                             "kind": "import", "spec": "", "line": i})
        return symbols, deps, {}
    return analyze


def _generic_analyzer(path, content):
    symbols, deps = [], []
    if path.lower().endswith(".sql"):
        for i, line in enumerate(content.splitlines(), 1):
            m = re.search(r"(?i)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?([A-Za-z_][\w.]*)", line)
            if m: symbols.append({"type": "database_table", "name": m.group(1), "parent": "", "line": i, "signature": line.strip()[:200], "exported": True})
    elif path.lower().endswith((".sh", ".bash")):
        for i, line in enumerate(content.splitlines(), 1):
            m = re.match(r"^\s*(?:function\s+)?([A-Za-z_]\w*)\s*\(\)\s*\{?", line)
            if m: symbols.append({"type": "function", "name": m.group(1), "parent": "", "line": i, "signature": line.strip()[:200], "exported": True})
    elif path.lower().endswith(".json"):
        try:
            obj = json.loads(content)
            if isinstance(obj, dict) and path.endswith("package.json"):
                for k in ("dependencies", "devDependencies", "peerDependencies"):
                    for name, spec in (obj.get(k) or {}).items():
                        deps.append({"name": name, "ecosystem": "npm", "kind": k, "spec": str(spec)[:80], "line": 0})
                for k in ("scripts",):
                    for name in (obj.get(k) or {}): symbols.append({"type": "script", "name": name, "parent": "", "line": 0, "signature": str(obj[k][name])[:160], "exported": True})
        except ValueError:
            pass
    elif path.lower().endswith(("requirements.txt", ".txt")):
        if path.lower().endswith("requirements.txt"):
            for i, line in enumerate(content.splitlines(), 1):
                line = line.strip()
                if line and not line.startswith("#"):
                    m = re.match(r"([A-Za-z0-9_.-]+)\s*(.*)", line)
                    if m: deps.append({"name": m.group(1), "ecosystem": "python", "kind": "requirements", "spec": m.group(2)[:80], "line": i})
    return symbols, deps, {}


register_analyzer(".py", _python_analyzer, "syntax-aware-ast")
for _ext in (".js", ".jsx", ".ts", ".tsx", ".rs", ".go", ".java", ".c", ".h", ".cpp", ".cs", ".kt", ".swift"):
    register_analyzer(_ext, _pattern_analyzer(_ext), "text-pattern")
for _ext in (".sql", ".sh", ".json", ".txt", ".yaml", ".yml", ".toml", ".md", ".html", ".css", ".xml", ""):
    register_analyzer(_ext, _generic_analyzer, "text-pattern")


def analyze_file(path: str, content: str) -> dict:
    ext = os.path.splitext(path.lower())[1]
    fn, mode = ANALYZERS.get(ext, (_generic_analyzer, "text-pattern"))
    symbols, deps, meta = fn(path, content)
    base = os.path.basename(path).lower()
    is_test = bool(re.search(r"(^test_|_test\.|\.spec\.|\.test\.)", base)) or "/tests/" in "/" + path.lower() or "/__tests__/" in path.lower()
    is_doc = base.endswith((".md", ".rst", ".txt")) and "requirements" not in base
    language = _language(path)
    return {"language": language, "analysis_mode": mode, "symbols": symbols, "dependencies": deps,
            "meta": meta, "is_test": is_test, "is_doc": is_doc, "security_sensitive": bool(SECURITY_NAME_RE.search(path)),
            "lines": content.count("\n") + 1 if content else 0}


# ---------------- repository import and incremental analysis ----------------

def _detect_licence(files: dict) -> str:
    for p, content in files.items():
        if os.path.basename(p).lower().startswith(("license", "licence", "copying")):
            low = content.lower()[:5000]
            if "mit license" in low or "permission is hereby granted, free of charge" in low: return "MIT"
            if "apache license" in low: return "Apache-2.0"
            if "gnu general public license" in low: return "GPL"
            if "bsd" in low: return "BSD"
            return os.path.basename(p)
    return ""


def import_repository(conn, tenant_id: str, name: str, files: dict, *, provider: str = "local",
                      source_url: str = "", branch: str = "", commit_sha: str = "",
                      licence: str | None = None, docs_ingest: bool = True) -> dict:
    if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
        raise RepoError("unknown tenant")
    if not isinstance(files, dict) or not files:
        raise RepoError("repository files must be a non-empty mapping")
    if len(files) > MAX_FILES: raise RepoError("too many repository files")
    clean = {}; total = 0
    for path, content in files.items():
        p = _norm_path(path)
        if isinstance(content, bytes): content = content.decode("utf-8", "replace")
        if not isinstance(content, str): raise RepoError("file content must be text")
        raw = content.encode("utf-8", "replace")
        if len(raw) > MAX_SINGLE_BYTES: continue
        total += len(raw)
        if total > MAX_TOTAL_BYTES: raise RepoError("repository text exceeds total size limit")
        clean[p] = content
    if not clean: raise RepoError("no text files within size limits")
    source_url = str(source_url or ("local://" + str(name)))[:500]
    commit_sha = str(commit_sha or "")
    existing = conn.execute("SELECT * FROM repositories WHERE tenant_id = ? AND source_url = ? ORDER BY rowid DESC LIMIT 1",
                            (tenant_id, source_url)).fetchone()
    if existing is not None and commit_sha and existing["commit_sha"] == commit_sha:
        return {"duplicate": True, "repository_id": existing["id"], "commit_sha": commit_sha,
                "summary": json.loads(existing["analysis"] or "{}"), "changed_paths": []}
    now = _now(); rid = existing["id"] if existing is not None else "repo_" + secrets.token_hex(8)
    prior_files = {r["path"]: dict(r) for r in conn.execute("SELECT * FROM repository_files WHERE repository_id = ?", (rid,)).fetchall()} if existing else {}
    changed, added, removed, unchanged = [], [], [], []
    doc_ids = []; file_rows = []
    for path, content in sorted(clean.items()):
        raw = content.encode("utf-8"); sha = _sha(raw)
        prev = prior_files.get(path)
        if prev and prev["sha256"] == sha:
            unchanged.append(path); continue
        an = analyze_file(path, content)
        kind = "test" if an["is_test"] else ("documentation" if an["is_doc"] else ("dependency" if path.endswith(("requirements.txt", "package.json", "Cargo.toml", "go.mod", "pom.xml")) else "source"))
        file_rows.append({"path": path, "language": an["language"], "analysis_mode": an["analysis_mode"], "sha256": sha,
                          "size": len(raw), "kind": kind, "security_sensitive": an["security_sensitive"], "content": content,
                          "analysis": an})
        (added if prev is None else changed).append(path)
        if docs_ingest and an["is_doc"] and len(doc_ids) < 25 and len(content) <= 80_000:
            try:
                ing = kn.ingest_document(conn, tenant_id, os.path.basename(path), content, title=path,
                                         metadata={"repository": name, "repository_path": path, "commit_sha": commit_sha})
                doc_ids.append(ing["document"]["id"])
            except Exception:
                pass
    removed = sorted(set(prior_files) - set(clean))
    if existing is not None:
        cur_sha = commit_sha or existing["commit_sha"]
    else:
        cur_sha = commit_sha
    with conn:
        if existing is None:
            conn.execute("INSERT INTO repositories (id,tenant_id,name,provider,source_url,default_branch,commit_sha,licence,metadata,analysis,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (rid, tenant_id, str(name)[:200], provider[:40], source_url, branch[:120], cur_sha,
                          str(licence if licence is not None else _detect_licence(clean))[:120], json.dumps({"file_count": len(clean)}), "{}", now, now))
        else:
            conn.execute("UPDATE repositories SET name=?, provider=?, default_branch=?, commit_sha=?, licence=?, updated_at=? WHERE id=?",
                         (str(name)[:200], provider[:40], branch[:120], cur_sha,
                          str(licence if licence is not None else (existing["licence"] or _detect_licence(clean)))[:120], now, rid))
        for p in removed:
            conn.execute("DELETE FROM repository_files WHERE repository_id=? AND path=?", (rid, p))
            conn.execute("DELETE FROM repository_symbols WHERE repository_id=? AND path=?", (rid, p))
            conn.execute("DELETE FROM repository_dependencies WHERE repository_id=? AND path=?", (rid, p))
        for fr in file_rows:
            prev = prior_files.get(fr["path"])
            conn.execute("INSERT OR REPLACE INTO repository_files (id,tenant_id,repository_id,path,language,analysis_mode,sha256,size,kind,security_sensitive,content,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                         (prev["id"] if prev else "rf_" + secrets.token_hex(8), tenant_id, rid, fr["path"], fr["language"],
                          fr["analysis_mode"], fr["sha256"], fr["size"], fr["kind"], int(fr["security_sensitive"]), fr["content"], now))
            conn.execute("DELETE FROM repository_symbols WHERE repository_id=? AND path=?", (rid, fr["path"]))
            conn.execute("DELETE FROM repository_dependencies WHERE repository_id=? AND path=?", (rid, fr["path"]))
            for s in fr["analysis"]["symbols"]:
                if not s.get("name"): continue
                conn.execute("INSERT OR IGNORE INTO repository_symbols (id,tenant_id,repository_id,path,symbol_type,name,parent,line,signature,exported,parser_mode,attrs,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                             ("rs_" + secrets.token_hex(8), tenant_id, rid, fr["path"], s["type"], str(s["name"])[:200],
                              str(s.get("parent") or "")[:200], int(s.get("line") or 0), str(s.get("signature") or "")[:500],
                              int(bool(s.get("exported"))), fr["analysis"]["analysis_mode"], "{}", now))
            for d in fr["analysis"]["dependencies"]:
                if not d.get("name"): continue
                conn.execute("INSERT OR IGNORE INTO repository_dependencies (id,tenant_id,repository_id,path,ecosystem,name,spec,kind,updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                             ("rd_" + secrets.token_hex(8), tenant_id, rid, fr["path"], d.get("ecosystem", "generic"),
                              str(d["name"])[:300], str(d.get("spec") or "")[:200], str(d.get("kind") or "import")[:60], now))
    analysis = _analyse_repository(conn, tenant_id, rid, doc_ids)
    with conn:
        conn.execute("UPDATE repositories SET analysis=?, updated_at=? WHERE id=?", (json.dumps(analysis, sort_keys=True), now, rid))
    return {"duplicate": False, "repository_id": rid, "commit_sha": cur_sha, "changed_paths": changed,
            "added_paths": added, "removed_paths": removed, "unchanged_count": len(unchanged),
            "documents_ingested": doc_ids, "summary": analysis}


def _analyse_repository(conn, tenant_id: str, repo_id: str, doc_ids=None) -> dict:
    repo = conn.execute("SELECT * FROM repositories WHERE id=? AND tenant_id=?", (repo_id, tenant_id)).fetchone()
    files = conn.execute("SELECT path,language,kind,security_sensitive,size,content FROM repository_files WHERE repository_id=? ORDER BY path", (repo_id,)).fetchall()
    symbols = conn.execute("SELECT * FROM repository_symbols WHERE repository_id=? ORDER BY path,line", (repo_id,)).fetchall()
    deps = conn.execute("SELECT * FROM repository_dependencies WHERE repository_id=? ORDER BY ecosystem,name", (repo_id,)).fetchall()
    langs, modules, tests, sec_files, source_files = {}, {}, [], [], []
    endpoints = []; database_tables = []
    test_symbols = []; imported_modules = []
    for f in files:
        lang = f["language"]; langs[lang] = langs.get(lang, 0) + 1
        parts = f["path"].split("/"); mod = parts[0] if len(parts) > 1 else "root"
        modules[mod] = modules.get(mod, 0) + 1
        if f["kind"] == "test": tests.append(f["path"])
        if f["security_sensitive"]: sec_files.append(f["path"])
        if f["kind"] == "source": source_files.append(f["path"])
        content = f["content"] or ""
        for m in re.finditer(r"(?i)@(?:app|router)\.(?:route|get|post|put|delete)\(['\"]([^'\"]+)['\"]|(?:app|router)\.(get|post|put|delete)\(['\"]([^'\"]+)['\"]", content):
            endpoints.append({"path": m.group(1) or m.group(3), "file": f["path"], "method": (m.group(2) or "route").upper()})
        for m in re.finditer(r"(?i)\bcreate\s+table\s+(?:if\s+not\s+exists\s+)?([A-Za-z_][\w.]*)", content):
            database_tables.append({"name": m.group(1), "file": f["path"]})
        if f["path"].endswith((".py", ".js", ".ts")):
            for m in re.finditer(r"^\s*(?:from|import)\s+([A-Za-z_][\w.]*)", content, re.M):
                imported_modules.append(m.group(1))
    symbol_counts = {}
    for s in symbols:
        symbol_counts[s["symbol_type"]] = symbol_counts.get(s["symbol_type"], 0) + 1
    # architecture: dependencies between top-level modules by imported path tokens
    module_edges = set()
    for s in symbols:
        pass
    for d in deps:
        target_mod = d["name"].split(".")[0].split("/")[0]
        if d["path"].split("/")[0] != target_mod and target_mod in modules:
            module_edges.add((d["path"].split("/")[0], target_mod))
    # requirements mapping from knowledge blocks (explicit requirement blocks)
    req_blocks = conn.execute("SELECT id, description, document_id FROM knowledge_blocks WHERE tenant_id=? AND entity_type='requirement' ORDER BY rowid DESC LIMIT 300",
                              (tenant_id,)).fetchall()
    docs = set(doc_ids or [])
    req_map = []; missing = []
    symbol_names = {s["name"].lower(): s["name"] for s in symbols}
    test_contents = " ".join((f["content"] or "").lower() for f in files if f["kind"] == "test")
    for r in req_blocks:
        desc = (r["description"] or "").lower()
        if docs and r["document_id"] not in docs:
            # still map requirements from docs ingested earlier for this repo path? restrict to repository docs when available
            if not any(os.path.basename(r["description"] or "") in d for d in []):
                pass
        tokens = [t for t in re.findall(r"[a-z_][a-z0-9_]{3,}", desc) if t not in ("must", "shall", "system", "function", "return", "should", "with", "from", "that", "this", "ensure", "preserve", "existing")][:8]
        matches = []
        for t in tokens:
            for n in symbol_names:
                if t == n or t == n.replace("_", ""):
                    matches.append(symbol_names[n])
        impl_ref = sorted(set(matches))[:8]
        requirement_id = r["id"]
        if docs and r["document_id"] not in docs:
            continue
        tested = any(m.lower() in test_contents for m in impl_ref) if impl_ref else False
        item = {"block_id": requirement_id, "description": r["description"][:240], "matched_symbols": impl_ref,
                "implementation_status": "candidate-implemented" if impl_ref else "missing",
                "tested": tested}
        req_map.append(item)
        if not impl_ref: missing.append(item)
    untested = []
    test_blob = " ".join(f["path"].lower() + " " + (f["content"] or "").lower() for f in files if f["kind"] == "test")
    for path in source_files:
        base = os.path.splitext(os.path.basename(path))[0].lower()
        if len(base) >= 3 and base not in test_blob:
            untested.append(path)
    gaps = {"missing_requirements": missing, "untested_components": untested[:100],
            "security_sensitive_files": sec_files[:100],
            "unresolved_dependencies": sorted({d["name"] for d in deps if d["ecosystem"] == "python" and "." not in d["name"] and d["name"] not in ("os", "json", "re", "sys", "unittest", "hashlib", "base64", "secrets", "datetime", "html", "tempfile", "io", "ast", "math", "time", "contextlib", "pathlib", "zipfile", "tarfile", "urllib")})[:100]}
    return {"name": repo["name"], "provider": repo["provider"], "source_url": repo["source_url"],
            "branch": repo["default_branch"], "commit_sha": repo["commit_sha"], "licence": repo["licence"],
            "file_count": len(files), "languages": langs, "analysis_modes": {
                "syntax-aware": sorted({s["path"] for s in symbols if s["parser_mode"] == "syntax-aware-ast"}),
                "syntax_aware_file_count": len({s["path"] for s in symbols if s["parser_mode"] == "syntax-aware-ast"}),
                "text_pattern_file_count": len({f["path"] for f in files if any(s["path"] == f["path"] for s in symbols) and f["path"] not in {s["path"] for s in symbols if s["parser_mode"] == "syntax-aware-ast"}})},
            "symbol_counts": symbol_counts, "symbol_count": len(symbols), "dependency_count": len(deps),
            "dependencies": [{"name": d["name"], "ecosystem": d["ecosystem"], "kind": d["kind"], "path": d["path"]} for d in deps[:200]],
            "modules": modules, "module_dependencies": [{"from": a, "to": b} for a, b in sorted(module_edges)][:100],
            "tests": {"test_files": tests, "test_symbols": len([s for s in symbols if "test" in s["name"].lower()])},
            "endpoints": endpoints[:100], "database_tables": database_tables[:100],
            "security_sensitive_files": sec_files[:100], "licence_detected": _detect_licence({f["path"]: f["content"] or "" for f in files}),
            "requirement_mapping": req_map[:100], "gaps": gaps,
            "analysis_limitations": ["Python uses AST syntax-aware analysis; other languages currently use labelled text-pattern analyzers",
                                     "endpoint/SQL discovery is heuristic; call graph and full type resolution are not yet implemented",
                                     "binary files and files over 1 MiB are skipped"]}


def list_repositories(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id,name,provider,source_url,default_branch,commit_sha,licence,updated_at FROM repositories WHERE tenant_id=? ORDER BY updated_at DESC", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def get_repository(conn, tenant_id: str, repo_id: str, include_files: bool = False) -> dict:
    r = conn.execute("SELECT * FROM repositories WHERE id=? AND tenant_id=?", (repo_id, tenant_id)).fetchone()
    if r is None: raise RepoError("repository not found")
    out = dict(r); out["metadata"] = json.loads(out["metadata"] or "{}"); out["analysis"] = json.loads(out["analysis"] or "{}")
    out["symbols"] = [dict(x) for x in conn.execute("SELECT path,symbol_type,name,parent,line,signature,exported,parser_mode FROM repository_symbols WHERE repository_id=? ORDER BY path,line", (repo_id,)).fetchall()]
    out["dependencies"] = [dict(x) for x in conn.execute("SELECT path,ecosystem,name,spec,kind FROM repository_dependencies WHERE repository_id=? ORDER BY ecosystem,name", (repo_id,)).fetchall()]
    if include_files:
        out["files"] = [dict(x) for x in conn.execute("SELECT path,language,analysis_mode,sha256,size,kind,security_sensitive FROM repository_files WHERE repository_id=? ORDER BY path", (repo_id,)).fetchall()]
    return out


def sync_to_graph(conn, tenant_id: str, repo_id: str, project_id: str | None = None) -> dict:
    repo = get_repository(conn, tenant_id, repo_id, include_files=True)
    if project_id is None:
        p = creation.create_project(conn, tenant_id, "Repository Graph: " + repo["name"][:80],
                                    "Repository intelligence graph for " + repo["source_url"], kind="document",
                                    idempotency_key="repo:" + repo_id)
        project_id = p["project_id"]
    proj = conn.execute("SELECT id FROM creation_projects WHERE id=? AND tenant_id=?", (project_id, tenant_id)).fetchone()
    if proj is None: raise RepoError("project not found")
    now = _now(); rkey = "repo:" + repo["id"]; nodes = 0
    with conn:
        dev_graph._upsert_node(conn, tenant_id, project_id, rkey, "repository", repo["name"],
                               {"repository_id": repo["id"], "commit_sha": repo["commit_sha"], "licence": repo["licence"],
                                "languages": repo["analysis"].get("languages", {})}, now)
        conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id,tenant_id,project_id,src_key,dst_key,relation,attrs,created_at) VALUES (?,?,?,?,?,?,?,?)",
                     ("dge_" + secrets.token_hex(8), tenant_id, project_id, rkey, "project", "integrates_with", "{}", now))
        # Preserve the first repository's historic node keys. Subsequent
        # repositories may have identical relative paths and symbol names.
        first = conn.execute(
            "SELECT node_key FROM dev_graph_nodes WHERE tenant_id=? AND project_id=? "
            "AND kind='repository' AND node_key LIKE 'repo:%' ORDER BY rowid LIMIT 1",
            (tenant_id, project_id)).fetchone()
        prefix = "" if first["node_key"] == rkey else rkey + ":"
        for f in repo["files"]:
            fkey = prefix + "refile:" + f["path"]
            dev_graph._upsert_node(conn, tenant_id, project_id, fkey, "file", f["path"],
                                   {"repository_id": repo_id, "language": f["language"], "sha256": f["sha256"], "kind": f["kind"],
                                    "security_sensitive": bool(f["security_sensitive"]), "parser_mode": f["analysis_mode"]}, now)
            conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id,tenant_id,project_id,src_key,dst_key,relation,attrs,created_at) VALUES (?,?,?,?,?,?,?,?)",
                         ("dge_" + secrets.token_hex(8), tenant_id, project_id, rkey, fkey, "generates", "{}", now))
            nodes += 1
        for s in repo["symbols"]:
            skey = prefix + "symbol:%s:%s:%s:%s" % (s["path"], s["symbol_type"], s["name"], s["line"])
            dev_graph._upsert_node(conn, tenant_id, project_id, skey, s["symbol_type"], s["name"],
                                   {"repository_id": repo_id, "path": s["path"], "line": s["line"], "parent": s["parent"], "exported": bool(s["exported"]),
                                    "parser_mode": s["parser_mode"]}, now)
            conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id,tenant_id,project_id,src_key,dst_key,relation,attrs,created_at) VALUES (?,?,?,?,?,?,?,?)",
                         ("dge_" + secrets.token_hex(8), tenant_id, project_id, skey, prefix + "refile:" + s["path"], "derived_from", "{}", now))
            nodes += 1
        for d in repo["dependencies"]:
            dkey = "dependency:%s:%s" % (d["ecosystem"], d["name"])
            dev_graph._upsert_node(conn, tenant_id, project_id, dkey, "dependency", d["name"], {"ecosystem": d["ecosystem"]}, now)
            conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id,tenant_id,project_id,src_key,dst_key,relation,attrs,created_at) VALUES (?,?,?,?,?,?,?,?)",
                         ("dge_" + secrets.token_hex(8), tenant_id, project_id, prefix + "refile:" + d["path"], dkey, "depends_on", "{}", now))
        for tf in repo["analysis"].get("tests", {}).get("test_files", []):
            tkey = prefix + "retest:" + tf
            dev_graph._upsert_node(conn, tenant_id, project_id, tkey, "test", tf, {"repository_id": repo_id, "path": tf}, now)
            nodes += 1
        conn.execute("INSERT OR IGNORE INTO repository_project_links (id,tenant_id,repository_id,project_id,created_at) VALUES (?,?,?,?,?)",
                     ("rpl_" + secrets.token_hex(8), tenant_id, repo["id"], project_id, now))
        dev_graph._event(conn, tenant_id, project_id, "repository_synced", {"repository_id": repo["id"], "nodes": nodes, "commit_sha": repo["commit_sha"]})
    return {"repository_id": repo["id"], "project_id": project_id, "nodes_linked": nodes,
            "files": len(repo["files"]), "symbols": len(repo["symbols"]), "dependencies": len(repo["dependencies"])}


# ---------------- GitHub API import (token reference only) ----------------

def _gh_get(url: str, token: str, timeout: float = 30.0):
    headers = {"User-Agent": "Ergynth-RepoIntel", "Accept": "application/vnd.github+json"}
    if token: headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(url, headers=headers)
    if not url.startswith("https://api.github.com/"):
        raise RepoError("GitHub API host required")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(8 * 1024 * 1024).decode("utf-8", "replace"))


def import_github(conn, tenant_id: str, owner: str, repo: str, *, ref: str | None = None,
                  token_env: str = "GITHUB_TOKEN", max_files: int = 200, docs_ingest: bool = True) -> dict:
    if not re.match(r"^[A-Za-z0-9_.-]{1,100}$", str(owner)) or not re.match(r"^[A-Za-z0-9_.-]{1,100}$", str(repo)):
        raise RepoError("invalid GitHub owner or repository name")
    token = os.environ.get(str(token_env), "")
    base = "https://api.github.com/repos/%s/%s" % (owner, repo)
    try:
        meta = _gh_get(base, token)
        branch = ref or meta.get("default_branch") or "main"
        bref = _gh_get(base + "/git/ref/heads/" + urllib.parse.quote(branch, safe=""), token)
        commit_sha = (bref.get("object") or {}).get("sha")
        if not commit_sha: raise RepoError("could not resolve branch commit")
        tree = _gh_get(base + "/git/trees/" + commit_sha + "?recursive=1", token)
    except RepoError:
        raise
    except Exception as exc:
        raise RepoError("GitHub import failed: " + str(exc)[:200]) from exc
    blobs = []
    for item in tree.get("tree") or []:
        if item.get("type") != "blob": continue
        path = item.get("path", "")
        ext = os.path.splitext(path.lower())[1]
        if ext not in TEXT_EXT and os.path.basename(path).lower() not in ("license", "licence", "dockerfile", "makefile"):
            continue
        if int(item.get("size") or 0) > MAX_SINGLE_BYTES: continue
        # prioritize source/docs/config files deterministically
        score = 0 if path.startswith(("server/", "app/src/", "src/", "docs/", "requirements/")) else 1
        blobs.append((score, path, item.get("sha")))
    blobs.sort(key=lambda x: (x[0], x[1]))
    files = {}; skipped = []
    for _, path, blob_sha in blobs[:max_files]:
        try:
            blob = _gh_get(base + "/git/blobs/" + blob_sha, token)
            if blob.get("encoding") == "base64":
                raw = base64.b64decode(blob.get("content") or "")
            else:
                raw = str(blob.get("content") or "").encode("utf-8")
            if len(raw) > MAX_SINGLE_BYTES: skipped.append(path); continue
            files[path] = raw.decode("utf-8", "replace")
        except Exception:
            skipped.append(path)
    if not files: raise RepoError("no importable text files fetched")
    licence = (meta.get("license") or {}).get("spdx_id") or ""
    out = import_repository(conn, tenant_id, repo, files, provider="github",
                            source_url="https://github.com/%s/%s" % (owner, repo), branch=branch,
                            commit_sha=commit_sha, licence=licence, docs_ingest=docs_ingest)
    out["owner"] = owner; out["repo"] = repo; out["branch"] = branch; out["skipped"] = skipped[:50]
    out["metadata"] = {"stars": meta.get("stargazers_count"), "description": meta.get("description"),
                       "default_branch": meta.get("default_branch"), "license": licence,
                       "api_token_reference_used": bool(token), "max_files": max_files}
    return out
