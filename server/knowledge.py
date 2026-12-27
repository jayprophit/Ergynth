"""Universal document ingestion and building-block knowledge engine (Wave 8 batch 8).

Treats imported content as untrusted data: never executes embedded scripts,
macros or instructions. Supported deterministic parsers: text/Markdown/source/
JSON/JSONL/YAML/TOML/XML/CSV/TSV/HTML, ZIP/TAR text archives, and limited
DOCX/ODT/EPUB/XLSX/PDF extraction with explicit limitations. Extracts durable
building blocks with permanent IDs, source locations, digests, confidence,
provenance, relationships, duplicate/conflict registration and development
graph linkage.
"""
from __future__ import annotations

import ast, csv, hashlib, html, io, json, os, re, secrets, tarfile, tomllib, zipfile
from html.parser import HTMLParser
from . import creation, dev_graph, graph_executor as gx

MAX_FILE_BYTES = 4 * 1024 * 1024
MAX_ARCHIVE_FILES = 200
MAX_ARCHIVE_BYTES = 10 * 1024 * 1024
MAX_TEXT_CHARS = 1_000_000
ENTITY_TYPES = {"goal", "requirement", "feature", "mechanism", "function", "class", "algorithm", "module",
                "plugin", "application", "service", "api", "protocol", "database", "setting", "dependency",
                "constraint", "acceptance_criteria", "test", "defect", "research", "decision", "section"}
TEXT_EXT = {".md", ".markdown", ".txt", ".rst", ".json", ".jsonl", ".yaml", ".yml", ".toml", ".xml", ".csv",
            ".tsv", ".html", ".htm", ".py", ".js", ".ts", ".tsx", ".jsx", ".css", ".sh", ".sql", ".java", ".c",
            ".cpp", ".h", ".go", ".rs", ".rb", ".php", ".ini", ".cfg", ".conf", ".env.example", ".gitignore"}
ARCHIVE_EXT = {".zip", ".tar", ".tgz", ".tar.gz"}
OFFICE_EXT = {".docx", ".odt", ".epub", ".xlsx", ".pdf"}


class KnowledgeError(ValueError):
    pass


def _now():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _sha(text: str) -> str:
    return "sha256:" + hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _safe_name(name: str) -> str:
    raw = str(name or "").replace("\\", "/")
    if "/" in raw or ".." in raw:
        raise KnowledgeError("unsafe document path")
    n = raw.strip()
    if not n or len(n) > 200 or n in (".", ".."):
        raise KnowledgeError("invalid document filename")
    return n


def _decode(raw: bytes) -> str:
    if isinstance(raw, str): raw = raw.encode("utf-8")
    try: text = raw.decode("utf-8-sig")
    except UnicodeDecodeError: text = raw.decode("latin-1", "replace")
    return text.replace("\x00", "")[:MAX_TEXT_CHARS]


class _HTMLText(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.skip = 0
        self.void = {"meta", "link", "br", "hr", "img", "input"}

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript"): self.skip += 1
        if tag in ("p", "div", "h1", "h2", "h3", "h4", "li", "tr", "br"): self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript") and self.skip: self.skip -= 1
        if tag in ("p", "div", "h1", "h2", "h3", "h4", "li", "tr"): self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


def _zip_text(raw: bytes, mode: str) -> tuple[str, dict, list]:
    limitations = []; meta = {}
    if len(raw) > MAX_ARCHIVE_BYTES: raise KnowledgeError("archive exceeds size limit")
    out = []; count = 0; total = 0
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_ARCHIVE_FILES: raise KnowledgeError("archive has too many entries")
        if mode == "docx":
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
            text = re.sub(r"</w:p>", "\n", xml); text = re.sub(r"<[^>]+>", "", text)
            return html.unescape(text)[:MAX_TEXT_CHARS], {"format": "docx"}, ["limited DOCX text extraction (no layout/tables formatting)"]
        if mode == "odt":
            xml = zf.read("content.xml").decode("utf-8", "replace")
            text = re.sub(r"</text:p>", "\n", xml); text = re.sub(r"<[^>]+>", "", text)
            return html.unescape(text)[:MAX_TEXT_CHARS], {"format": "odt"}, ["limited ODT text extraction"]
        if mode == "epub":
            for info in infos:
                if info.filename.lower().endswith((".xhtml", ".html", ".htm")):
                    p = _HTMLText(); p.feed(zf.read(info).decode("utf-8", "replace")); out.append("".join(p.parts))
            return "\n".join(out)[:MAX_TEXT_CHARS], {"format": "epub"}, ["EPUB text extraction excludes images/styles"]
        if mode == "xlsx":
            parts = []
            if "xl/sharedStrings.xml" in zf.namelist():
                xml = zf.read("xl/sharedStrings.xml").decode("utf-8", "replace")
                parts.extend(html.unescape(re.sub(r"<[^>]+>", "", x)) for x in re.findall(r"<si[^>]*>(.*?)</si>", xml, re.S))
            for n in zf.namelist():
                if n.startswith("xl/worksheets/") and n.endswith(".xml"):
                    xml = zf.read(n).decode("utf-8", "replace")
                    parts.append(html.unescape(re.sub(r"<[^>]+>", " ", xml)))
            return "\n".join(parts)[:MAX_TEXT_CHARS], {"format": "xlsx", "sheets_scanned": True}, ["limited XLSX cell-text extraction (no formulas/formatting)"]
        if mode == "archive":
            for info in infos:
                if info.is_dir(): continue
                p = info.filename.replace("\\", "/")
                if p.startswith("/") or ".." in p.split("/"): raise KnowledgeError("unsafe archive member path")
                if info.file_size > MAX_FILE_BYTES: raise KnowledgeError("archive member exceeds size limit")
                if os.path.splitext(p.lower())[1] not in TEXT_EXT: continue
                total += info.file_size
                if total > MAX_ARCHIVE_BYTES: raise KnowledgeError("archive expanded content exceeds limit")
                count += 1
                if count > MAX_ARCHIVE_FILES: raise KnowledgeError("too many text members in archive")
                out.append("\n\n===== FILE: %s =====\n" % p + _decode(zf.read(info)))
            meta = {"format": "archive", "members": count}
            limitations = ["archive extraction includes text-like members only; binaries skipped"]
            return "".join(out)[:MAX_TEXT_CHARS], meta, limitations
    raise KnowledgeError("unsupported archive")


def extract_text(filename: str, raw: bytes) -> tuple[str, str, dict, list]:
    name = _safe_name(filename)
    if len(raw) > MAX_FILE_BYTES: raise KnowledgeError("file exceeds size limit")
    low = name.lower(); ext = os.path.splitext(low)[1]
    if low.endswith(".tar.gz"): ext = ".tar.gz"
    if ext in (".docx", ".odt", ".epub", ".xlsx"):
        try:
            t, m, l = _zip_text(raw, ext[1:])
            return t, "zip-xml-office", m, l
        except zipfile.BadZipFile as exc:
            raise KnowledgeError("malformed Office/EPUB zip archive") from exc
    if ext == ".zip":
        try:
            zf = zipfile.ZipFile(io.BytesIO(raw)); names = set(zf.namelist()); zf.close()
            if "word/document.xml" in names: t, m, l = _zip_text(raw, "docx"); return t, "zip-xml-office", m, l
            if "content.xml" in names: t, m, l = _zip_text(raw, "odt"); return t, "zip-xml-office", m, l
            if "META-INF/container.xml" in names: t, m, l = _zip_text(raw, "epub"); return t, "zip-xml-office", m, l
            if "xl/workbook.xml" in names: t, m, l = _zip_text(raw, "xlsx"); return t, "zip-xml-office", m, l
        except zipfile.BadZipFile:
            raise KnowledgeError("malformed ZIP archive")
        t, m, l = _zip_text(raw, "archive"); return t, "zip-text-archive", m, l
    if ext in (".tar", ".tgz", ".tar.gz"):
        try:
            tf = tarfile.open(fileobj=io.BytesIO(raw), mode="r:*")
            members = tf.getmembers(); out = []; total = 0; count = 0
            if len(members) > MAX_ARCHIVE_FILES: raise KnowledgeError("archive has too many entries")
            for m in members:
                if not m.isfile(): continue
                p = m.name.replace("\\", "/")
                if p.startswith("/") or ".." in p.split("/"): raise KnowledgeError("unsafe archive member path")
                if m.size > MAX_FILE_BYTES: raise KnowledgeError("archive member exceeds size limit")
                if os.path.splitext(p.lower())[1] not in TEXT_EXT: continue
                total += m.size; count += 1
                if total > MAX_ARCHIVE_BYTES or count > MAX_ARCHIVE_FILES: raise KnowledgeError("archive expansion limit exceeded")
                f = tf.extractfile(m); out.append("\n\n===== FILE: %s =====\n" % p + _decode(f.read() if f else b""))
            return "".join(out)[:MAX_TEXT_CHARS], "tar-text-archive", {"format": "tar", "members": count}, ["text-like members only"]
        except (tarfile.TarError, OSError) as exc:
            raise KnowledgeError("malformed TAR archive") from exc
    if ext == ".pdf":
        text = _decode(raw); out = []
        for m in re.finditer(rb"\((?:\\.|[^()])*\)\s*Tj", raw):
            out.append(m.group(0).decode("latin-1", "replace"))
        plain = " ".join(out)
        if not plain:
            limitations = ["PDF text extraction limited/unavailable; original source preserved"]
        else:
            limitations = ["PDF extraction is heuristic (plain text operators only; no OCR/layout)"]
        return plain[:MAX_TEXT_CHARS], "pdf-heuristic", {"format": "pdf", "pages_unknown": True}, limitations
    if ext in (".html", ".htm"):
        p = _HTMLText(); p.feed(_decode(raw)); meta = {"format": "html"}
        return "\n".join(x.strip() for x in "".join(p.parts).splitlines() if x.strip()), "html-parser", meta, ["scripts/styles excluded; untrusted HTML not rendered"]
    if ext in (".json", ".jsonl"):
        text = _decode(raw)
        try:
            if ext == ".jsonl":
                rows = [json.loads(line) for line in text.splitlines() if line.strip()]
                pretty = "\n".join(json.dumps(r, sort_keys=True) for r in rows)
            else:
                pretty = json.dumps(json.loads(text), indent=2, sort_keys=True)
            return pretty, "json-parser", {"format": "json"}, []
        except ValueError as exc:
            return text, "text-fallback", {"format": ext[1:]}, ["malformed JSON preserved as text: " + str(exc)[:120]]
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        try:
            rows = list(csv.reader(io.StringIO(_decode(raw)), delimiter=delim))
            return "\n".join(" | ".join(r) for r in rows[:5000]), "csv-parser", {"format": ext[1:], "rows": len(rows)}, ["CSV cells are data, not instructions"]
        except csv.Error as exc:
            return _decode(raw), "text-fallback", {"format": ext[1:]}, ["malformed CSV: " + str(exc)[:120]]
    if ext == ".toml":
        text = _decode(raw)
        try:
            obj = tomllib.loads(text); return json.dumps(obj, indent=2, sort_keys=True, default=str), "toml-parser", {"format": "toml"}, []
        except Exception as exc:
            return text, "text-fallback", {"format": "toml"}, ["malformed TOML: " + str(exc)[:120]]
    if ext in (".xml",):
        return _decode(raw), "xml-text", {"format": "xml"}, ["XML preserved as text; DTD/external entities never expanded"]
    if ext in (".yaml", ".yml"):
        return _decode(raw), "yaml-text", {"format": "yaml"}, ["YAML preserved as text; parsed by deterministic line extraction (no unsafe load)"]
    if ext in TEXT_EXT or ext == "":
        return _decode(raw), "text-decoder", {"format": ext.lstrip(".") or "txt"}, []
    raise KnowledgeError("unsupported document format: " + ext)


def chunk_text(text: str, size: int = 1200, overlap: int = 100) -> list[dict]:
    text = str(text or "")
    if not text.strip(): return []
    chunks = []; idx = 0; start = 0
    while start < len(text) and idx < 500:
        end = min(len(text), start + size)
        part = text[start:end]
        chunks.append({"idx": idx, "text": part, "location": "chars %d-%d" % (start, end), "sha256": _sha(part)})
        if end >= len(text): break
        start = max(start + 1, end - overlap); idx += 1
    return chunks


def _entity_for(line: str, is_heading: bool, level: int = 1) -> str | None:
    low = line.lower()
    keyword_types = (("acceptance", "acceptance_criteria"), ("constraint", "constraint"), ("defect", "defect"),
                     ("bug", "defect"), ("test", "test"), ("feature", "feature"), ("api", "api"),
                     ("algorithm", "algorithm"), ("function", "function"), ("class", "class"),
                     ("module", "module"), ("plugin", "plugin"), ("service", "service"), ("protocol", "protocol"),
                     ("database", "database"), ("schema", "database"), ("dependency", "dependency"),
                     ("research", "research"), ("decision", "decision"), ("setting", "setting"),
                     ("configuration", "setting"), ("mechanism", "mechanism"))
    if is_heading:
        if level <= 1: return "goal"
        for kw, typ in keyword_types:
            if re.search(r"\b" + re.escape(kw) + r"\b", low): return typ
        return "section"
    if re.search(r"\b(acceptance)\b", low):
        return "acceptance_criteria"
    if re.search(r"\b(must not|shall not|should not|must never)\b", low):
        return "constraint"
    if re.search(r"\b(shall|must|required|requirement|needs? to)\b", low) or re.match(r"^(req[- ]?\d+|r\d+)[:.)\s]", low):
        return "requirement"
    for kw, typ in keyword_types:
        if re.search(r"\b" + re.escape(kw) + r"\b", low): return typ
    if re.match(r"^[-*+]\s+", line.strip()) or re.match(r"^\d+[.)]\s+", line.strip()):
        return "feature"
    return None


def _extract_blocks(text: str, filename: str) -> list[dict]:
    blocks = []; ext = os.path.splitext(filename.lower())[1]
    if ext == ".py":
        try:
            tree = ast.parse(text)
            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                    typ = "function" if not isinstance(node, ast.ClassDef) else "class"
                    desc = ast.get_docstring(node) or ast.unparse(node)[:500]
                    blocks.append({"entity_type": typ, "name": node.name, "description": desc[:2000],
                                   "source_location": "line %d" % getattr(node, "lineno", 0)})
                elif isinstance(node, ast.Import):
                    for a in node.names:
                        blocks.append({"entity_type": "dependency", "name": a.name, "description": "import " + a.name,
                                       "source_location": "line %d" % getattr(node, "lineno", 0)})
                elif isinstance(node, ast.ImportFrom) and node.module:
                    blocks.append({"entity_type": "dependency", "name": node.module, "description": "from %s import ..." % node.module,
                                   "source_location": "line %d" % getattr(node, "lineno", 0)})
            return blocks
        except SyntaxError:
            pass
    if ext in (".js", ".ts", ".jsx", ".tsx"):
        for i, line in enumerate(text.splitlines(), 1):
            m = re.search(r"\b(?:function|class)\s+([A-Za-z_$][\w$]*)", line)
            if m:
                blocks.append({"entity_type": "class" if "class" in line else "function", "name": m.group(1),
                               "description": line.strip()[:500], "source_location": "line %d" % i})
            m = re.search(r"(?:import|require).*?['\"]([^'\"]+)['\"]", line)
            if m:
                blocks.append({"entity_type": "dependency", "name": m.group(1), "description": line.strip()[:300],
                               "source_location": "line %d" % i})
        return blocks
    if ext in (".csv", ".tsv"):
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        for i, ln in enumerate(lines[:200], 1):
            blocks.append({"entity_type": "feature", "name": ("Row: " + ln)[:140],
                           "description": (lines[0] + " :: " + ln)[:2000] if len(lines) > 1 else ln[:2000],
                           "source_location": "line %d" % i})
        return blocks
    heading_stack = []
    for i, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line: continue
        hm = re.match(r"^(#{1,6})\s+(.+)$", line)
        is_heading = bool(hm); level = len(hm.group(1)) if hm else 0
        candidate = hm.group(2).strip() if hm else line
        typ = _entity_for(candidate, is_heading, level)
        if not typ: continue
        clean = re.sub(r"^[-*+]\s+|^\d+[.)]\s+", "", candidate).strip()
        if len(clean) < 3: continue
        name = clean[:140]
        blk = {"entity_type": typ, "name": name, "description": clean[:2000],
               "source_location": "line %d" % i}
        if is_heading:
            blk["parent_level"] = level
        blocks.append(blk)
    return blocks[:500]


def _document_row(doc_id, tenant_id, title, source_name, source_type, version, sha, size, method, limitations, metadata, content, now):
    return {"id": doc_id, "tenant_id": tenant_id, "title": title, "source_name": source_name, "source_type": source_type,
            "version": version, "sha256": sha, "size_bytes": size, "extraction_method": method,
            "limitations": json.loads(limitations) if isinstance(limitations, str) else limitations,
            "metadata": json.loads(metadata) if isinstance(metadata, str) else metadata, "content": content,
            "created_at": now, "updated_at": now}


def ingest_document(conn, tenant_id: str, filename: str, raw, *, title: str | None = None,
                    version: str | None = None, licence: str = "", author: str = "",
                    metadata: dict | None = None) -> dict:
    if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
        raise KnowledgeError("unknown tenant")
    name = _safe_name(filename)
    if isinstance(raw, str): blob = raw.encode("utf-8")
    else: blob = bytes(raw)
    if not blob: raise KnowledgeError("empty document")
    if len(blob) > MAX_FILE_BYTES: raise KnowledgeError("document exceeds 4 MiB limit")
    sha = "sha256:" + hashlib.sha256(blob).hexdigest()
    existing = conn.execute("SELECT * FROM knowledge_documents WHERE tenant_id = ? AND source_name = ? AND sha256 = ?",
                            (tenant_id, name, sha)).fetchone()
    if existing is not None:
        d = _document_row(existing["id"], tenant_id, existing["title"], existing["source_name"], existing["source_type"],
                          existing["version"], existing["sha256"], existing["size_bytes"], existing["extraction_method"],
                          existing["limitations"], existing["metadata"], existing["content"], existing["created_at"])
        return {"document": d, "duplicate": True, "new_blocks": 0, "new_chunks": 0}
    text, method, ext_meta, limitations = extract_text(name, blob)
    prior = conn.execute("SELECT COUNT(*) c FROM knowledge_documents WHERE tenant_id = ? AND source_name = ?",
                         (tenant_id, name)).fetchone()["c"]
    ver = str(version or (prior + 1))
    source_type = os.path.splitext(name.lower())[1].lstrip(".") or "txt"
    meta = {"extension": source_type, "author": str(author)[:120], "licence": str(licence)[:200],
            "original_sha256": sha, **(metadata or {}), **(ext_meta or {})}
    blocks = _extract_blocks(text, name)
    for b in blocks:
        b["content_sha256"] = _sha(b["description"])
    chunks = chunk_text(text)
    doc_id = "kd_" + secrets.token_hex(8); now = _now()
    with conn:
        conn.execute("INSERT INTO knowledge_documents (id, tenant_id, title, source_name, source_type, version, sha256, size_bytes, extraction_method, limitations, metadata, content, created_at, updated_at) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (doc_id, tenant_id, str(title or name)[:300], name, source_type, ver, sha, len(blob), method,
                      json.dumps(limitations), json.dumps(meta, sort_keys=True), text, now, now))
        for c in chunks:
            conn.execute("INSERT INTO knowledge_chunks (id, tenant_id, document_id, idx, text, location, sha256) VALUES (?,?,?,?,?,?,?)",
                         ("kc_" + secrets.token_hex(8), tenant_id, doc_id, c["idx"], c["text"], c["location"], c["sha256"]))
        heading_stack = []; created_blocks = []
        for bi, b in enumerate(blocks):
            bid = "kb_" + secrets.token_hex(8)
            attrs = {"parent_level": b.get("parent_level")}
            conn.execute("INSERT INTO knowledge_blocks (id, tenant_id, document_id, entity_type, name, description, source_location, source_version, content_sha256, provenance, confidence, licence, verification_state, implementation_state, attrs, created_at, updated_at) "
                         "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                         (bid, tenant_id, doc_id, b["entity_type"], b["name"], b["description"], b["source_location"], ver,
                          b["content_sha256"], "explicit-source", 0.9 if b["entity_type"] != "section" else 0.75,
                          str(licence)[:200], "unverified", "not-implemented", json.dumps(attrs, sort_keys=True), now, now))
            created_blocks.append({"id": bid, **b})
            if b.get("parent_level") is not None:
                while heading_stack and heading_stack[-1][0] >= b["parent_level"]: heading_stack.pop()
                if heading_stack:
                    conn.execute("INSERT OR IGNORE INTO knowledge_relationships (id, tenant_id, src_block, dst_block, relation, confidence, attrs, created_at) "
                                 "VALUES (?,?,?,?,?,?,?,?)",
                                 ("kr_" + secrets.token_hex(8), tenant_id, bid, heading_stack[-1][1], "part_of", 0.9, "{}", now))
                heading_stack.append((b["parent_level"], bid))
            # duplicate/conflict detection against prior blocks
            for other in conn.execute("SELECT id, description FROM knowledge_blocks WHERE tenant_id = ? AND document_id != ? AND entity_type = ? AND name = ?",
                                       (tenant_id, doc_id, b["entity_type"], b["name"])).fetchall():
                if other["description"].strip().lower() != b["description"].strip().lower():
                    key = tuple(sorted((bid, other["id"])))
                    conn.execute("INSERT OR IGNORE INTO knowledge_conflicts (id, tenant_id, block_a, block_b, kind, detail, status, created_at) "
                                 "VALUES (?,?,?,?,?,?,?,?)",
                                 ("kcf_" + secrets.token_hex(8), tenant_id, key[0], key[1], "conflicting-description",
                                  "same %s name with differing descriptions" % b["entity_type"], "open", now))
    doc = _document_row(doc_id, tenant_id, title or name, name, source_type, ver, sha, len(blob), method, limitations, meta, text, now)
    return {"document": doc, "duplicate": False, "new_chunks": len(chunks), "new_blocks": len(created_blocks),
            "blocks": list_blocks(conn, tenant_id, document_id=doc_id)}


def get_document(conn, tenant_id: str, doc_id: str) -> dict:
    r = conn.execute("SELECT * FROM knowledge_documents WHERE id = ? AND tenant_id = ?", (doc_id, tenant_id)).fetchone()
    if r is None: raise KnowledgeError("document not found")
    d = _document_row(r["id"], tenant_id, r["title"], r["source_name"], r["source_type"], r["version"], r["sha256"],
                      r["size_bytes"], r["extraction_method"], r["limitations"], r["metadata"], r["content"], r["created_at"])
    d["chunks"] = [dict(x) for x in conn.execute("SELECT idx, location, sha256, substr(text,1,300) AS preview FROM knowledge_chunks WHERE document_id = ? ORDER BY idx", (doc_id,)).fetchall()]
    d["blocks"] = [dict(x) for x in conn.execute("SELECT * FROM knowledge_blocks WHERE document_id = ? ORDER BY rowid", (doc_id,)).fetchall()]
    for b in d["blocks"]:
        try: b["attrs"] = json.loads(b["attrs"] or "{}")
        except ValueError: b["attrs"] = {}
    return d


def list_documents(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id,title,source_name,source_type,version,sha256,size_bytes,extraction_method,created_at FROM knowledge_documents WHERE tenant_id = ? ORDER BY rowid DESC", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def list_blocks(conn, tenant_id: str, *, entity_type: str | None = None, document_id: str | None = None) -> list[dict]:
    q = "SELECT * FROM knowledge_blocks WHERE tenant_id = ?"; args = [tenant_id]
    if entity_type: q += " AND entity_type = ?"; args.append(entity_type)
    if document_id: q += " AND document_id = ?"; args.append(document_id)
    out = []
    for r in conn.execute(q + " ORDER BY rowid DESC", args).fetchall():
        d = dict(r)
        try: d["attrs"] = json.loads(d["attrs"] or "{}")
        except ValueError: d["attrs"] = {}
        out.append(d)
    return out


def search(conn, tenant_id: str, query: str, *, entity_type: str | None = None, limit: int = 20) -> dict:
    q = str(query or "").strip()
    if len(q) < 2: raise KnowledgeError("query must be at least 2 characters")
    pat = "%" + q[:200] + "%"; lim = max(1, min(int(limit), 100))
    args = [tenant_id, pat, pat, pat]
    sql = "SELECT b.*, d.title AS document_title FROM knowledge_blocks b JOIN knowledge_documents d ON d.id=b.document_id WHERE b.tenant_id = ? AND (b.name LIKE ? OR b.description LIKE ? OR b.entity_type LIKE ?)"
    if entity_type: sql += " AND b.entity_type = ?"; args.append(entity_type)
    sql += " ORDER BY b.rowid DESC LIMIT ?"; args.append(lim)
    blocks = [dict(x) for x in conn.execute(sql, args).fetchall()]
    chunks = [dict(x) for x in conn.execute("SELECT c.id,c.document_id,c.idx,c.location,substr(c.text,1,400) AS preview,d.title FROM knowledge_chunks c JOIN knowledge_documents d ON d.id=c.document_id WHERE c.tenant_id = ? AND c.text LIKE ? ORDER BY c.rowid DESC LIMIT ?",
                                             (tenant_id, "%" + q[:200] + "%", lim)).fetchall()]
    return {"query": q, "blocks": blocks, "chunks": chunks, "total_blocks": len(blocks), "total_chunks": len(chunks)}


def conflicts(conn, tenant_id: str) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM knowledge_conflicts WHERE tenant_id = ? ORDER BY rowid DESC", (tenant_id,)).fetchall()]


def sync_to_graph(conn, tenant_id: str, project_id: str, *, document_id: str | None = None,
                  create_tasks: bool = False) -> dict:
    proj = conn.execute("SELECT id FROM creation_projects WHERE id = ? AND tenant_id = ?", (project_id, tenant_id)).fetchone()
    if proj is None: raise KnowledgeError("creation project not found")
    q = "SELECT * FROM knowledge_blocks WHERE tenant_id = ?"; args = [tenant_id]
    if document_id: q += " AND document_id = ?"; args.append(document_id)
    blocks = conn.execute(q + " ORDER BY rowid", args).fetchall()
    now = _now(); linked = 0; tasks_added = 0; task_specs = []
    for b in blocks:
        node_key = "kb:" + b["id"]
        existing_link = conn.execute("SELECT 1 FROM knowledge_graph_links WHERE project_id = ? AND block_id = ?", (project_id, b["id"])).fetchone()
        attrs = {"block_id": b["id"], "entity_type": b["entity_type"], "document_id": b["document_id"],
                 "source_location": b["source_location"], "source_version": b["source_version"],
                 "content_sha256": b["content_sha256"], "confidence": b["confidence"], "provenance": b["provenance"],
                 "verification_state": b["verification_state"]}
        kind = "requirement" if b["entity_type"] == "requirement" else "building_block"
        with conn:
            dev_graph._upsert_node(conn, tenant_id, project_id, node_key, kind, b["name"], attrs, now)
            conn.execute("INSERT OR IGNORE INTO dev_graph_edges (id, tenant_id, project_id, src_key, dst_key, relation, attrs, created_at) VALUES (?,?,?,?,?,?,?,?)",
                         ("dge_" + secrets.token_hex(8), tenant_id, project_id, node_key, "project", "integrates_with",
                          json.dumps({"block_id": b["id"]}), now))
            conn.execute("INSERT OR IGNORE INTO knowledge_graph_links (id, tenant_id, project_id, block_id, node_key, created_at) VALUES (?,?,?,?,?,?)",
                         ("kgl_" + secrets.token_hex(8), tenant_id, project_id, b["id"], node_key, now))
            dev_graph._event(conn, tenant_id, project_id, "knowledge_block_linked",
                             {"block_id": b["id"], "entity_type": b["entity_type"], "document_id": b["document_id"]})
            linked += 1
        if create_tasks and b["entity_type"] == "requirement":
            task_specs.append({"task_key": "requirement:" + b["id"], "kind": "implement_requirement", "target": b["id"],
                               "priority": 30, "payload": {"block_id": b["id"], "name": b["name"], "description": b["description"]},
                               "max_attempts": 2})
    if create_tasks and task_specs:
        out = gx.enqueue_tasks(conn, tenant_id, project_id, task_specs)
        tasks_added = out.get("added", 0)
    return {"project_id": project_id, "blocks_linked": linked, "tasks_added": tasks_added}


def stats(conn, tenant_id: str) -> dict:
    docs = conn.execute("SELECT COUNT(*) c FROM knowledge_documents WHERE tenant_id = ?", (tenant_id,)).fetchone()["c"]
    blocks = conn.execute("SELECT COUNT(*) c FROM knowledge_blocks WHERE tenant_id = ?", (tenant_id,)).fetchone()["c"]
    chunks = conn.execute("SELECT COUNT(*) c FROM knowledge_chunks WHERE tenant_id = ?", (tenant_id,)).fetchone()["c"]
    by_type = {r["entity_type"]: r["c"] for r in conn.execute("SELECT entity_type, COUNT(*) c FROM knowledge_blocks WHERE tenant_id = ? GROUP BY entity_type", (tenant_id,)).fetchall()}
    return {"documents": docs, "blocks": blocks, "chunks": chunks, "by_type": by_type,
            "conflicts": conn.execute("SELECT COUNT(*) c FROM knowledge_conflicts WHERE tenant_id = ?", (tenant_id,)).fetchone()["c"]}
