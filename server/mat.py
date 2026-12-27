"""Read-only adapter for the canonical MAT repository
(jayprophit/Materials-Atlas-Table-Codex---MAT, verified revision
9fe22a75b11ebf0a19560d42a3957661fd851d09).

A vendored snapshot of the canonical machine-readable MAT records
(record summary YAML, schema 1.0.0 and source registry) ships under
``server/mat_data/`` so the adapter works offline with no invented data.
Every returned record carries source provenance, file SHA-256, schema
validation and record/schema versions. Missing values stay missing; no
property is fabricated.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import urllib.request
from functools import lru_cache
from pathlib import Path

MAT_REPO = "jayprophit/Materials-Atlas-Table-Codex---MAT"
MAT_REVISION = "9fe22a75b11ebf0a19560d42a3957661fd851d09"
MAT_SCHEMA_VERSION = "1.0.0"
MAT_DATA_DIR = Path(os.environ.get("ERG_MAT_DATA_DIR", Path(__file__).resolve().parent / "mat_data"))
_MAT_ID = re.compile(r"^MAT:(00\d\d|010\d|011[0-8])$")
_SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
_RECORD_CLASSES = {"CHEMICAL_ELEMENT", "FOUNDATION_REFERENCE", "ISOTOPE", "ION", "MOLECULE",
                   "COMPOUND", "MATERIAL", "PHASE", "PROCESS", "ENVIRONMENT", "MODEL"}


class MatError(ValueError):
    pass


# ---------------------------------------------------------------------------
# Minimal safe YAML subset reader for the MAT record/source files
# (mappings, sequences, quoted/unquoted scalars, folded/literal blocks, lists).
# No arbitrary object construction, anchors or tags.
# ---------------------------------------------------------------------------
def _preprocess_yaml(text: str):
    lines = text.splitlines()
    tokens = []
    i = 0
    while i < len(lines):
        raw = lines[i]
        stripped = raw.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        content = raw.strip()
        # list-item block scalar (- > / - |)
        m_item = re.match(r"^-\s*([|>])([-+]?)\s*$", content)
        if m_item:
            j = i + 1
            block = []
            while j < len(lines):
                nxt = lines[j]
                ni = len(nxt) - len(nxt.lstrip(" "))
                if not nxt.strip() or ni > indent:
                    block.append(nxt); j += 1
                else:
                    break
            nonblank = [len(r) - len(r.lstrip(" ")) for r in block if r.strip()]
            base = min(nonblank) if nonblank else indent + 2
            cleaned = [r[base:] if r.strip() else "" for r in block]
            if m_item.group(1) == ">":
                val = " ".join(x.strip() for x in cleaned if x.strip())
            else:
                val = "\n".join(cleaned)
            if m_item.group(2) == "-":
                val = val.rstrip("\n")
            tokens.append((indent, "- " + json.dumps(val)))
            i = j
            continue
        # list-item plain multi-line scalar
        if content.startswith("- "):
            rest = content[2:].strip()
            if rest and _split_key(rest)[0] is None and rest[0] not in ('"', "'", "[", "{"):
                j = i + 1
                cont = []
                while j < len(lines):
                    nxt = lines[j]
                    ni = len(nxt) - len(nxt.lstrip(" "))
                    ns = nxt.strip()
                    if not ns or ni <= indent:
                        break
                    if ns.startswith("- "):
                        break
                    cont.append(ns); j += 1
                if cont:
                    tokens.append((indent, "- " + rest + " " + " ".join(cont)))
                    i = j
                    continue
        # block scalar
        m = re.match(r"^([^:#][^:]*):\s*([|>])([-+]?)\s*(?:#.*)?$", content)
        if m:
            j = i + 1
            block = []
            while j < len(lines):
                nxt = lines[j]
                ni = len(nxt) - len(nxt.lstrip(" "))
                if not nxt.strip() or ni > indent:
                    block.append(nxt)
                    j += 1
                else:
                    break
            nonblank = [len(r) - len(r.lstrip(" ")) for r in block if r.strip()]
            base = min(nonblank) if nonblank else indent + 2
            cleaned = [r[base:] if r.strip() else "" for r in block]
            if m.group(2) == ">":
                parts, buf = [], []
                for cl in cleaned:
                    if cl.strip():
                        buf.append(cl.strip())
                    else:
                        if buf:
                            parts.append(" ".join(buf)); buf = []
                        parts.append("")
                if buf:
                    parts.append(" ".join(buf))
                val = "\n".join(parts)
            else:
                val = "\n".join(cleaned)
            val = val.rstrip("\n") if m.group(3) == "-" else val
            tokens.append((indent, m.group(1).strip() + ": " + json.dumps(val)))
            i = j
            continue
        # strip trailing comments outside quotes (simple, conservative)
        if " #" in content and not (content.startswith('"') or content.startswith("'")):
            content = content.split(" #", 1)[0].rstrip()
        k, v = _split_key(content)
        if k is not None and v and not content.startswith("- "):
            # YAML plain multi-line scalar continuation (e.g. long scope notes)
            j = i + 1
            cont = []
            while j < len(lines):
                nxt = lines[j]
                ni = len(nxt) - len(nxt.lstrip(" "))
                ns = nxt.strip()
                if not ns or ni <= indent:
                    break
                if ns.startswith("- "):
                    break
                cont.append(ns)
                j += 1
            if cont:
                content = k + ": " + v + " " + " ".join(cont)
                i = j
                tokens.append((indent, content))
                continue
        tokens.append((indent, content))
        i += 1
    return tokens


def _split_key(content: str):
    quote = None
    for idx, ch in enumerate(content):
        if quote:
            if ch == "\\" and quote == '"':
                continue
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
        elif ch == ":" and (idx + 1 == len(content) or content[idx + 1] == " "):
            return content[:idx].strip().strip('"\''), content[idx + 1:].strip()
    return None, None


def _split_flow(inner: str):
    parts, buf, quote, depth = [], [], None, 0
    for ch in inner:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ('"', "'"):
            quote = ch; buf.append(ch)
        elif ch in "[{":
            depth += 1; buf.append(ch)
        elif ch in "]}":
            depth -= 1; buf.append(ch)
        elif ch == "," and depth == 0:
            parts.append("".join(buf).strip()); buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        parts.append("".join(buf).strip())
    return parts


def _scalar(text: str):
    s = text.strip()
    if s == "":
        return None
    if s.startswith('"') and s.endswith('"'):
        try:
            return json.loads(s)
        except ValueError as exc:
            raise MatError("invalid double-quoted YAML scalar") from exc
    if s.startswith("'") and s.endswith("'"):
        return s[1:-1].replace("''", "'")
    if s.startswith("[") and s.endswith("]"):
        return [_scalar(p) for p in _split_flow(s[1:-1])]
    if s.startswith("{") and s.endswith("}"):
        out = {}
        for p in _split_flow(s[1:-1]):
            k, v = _split_key(p)
            if k is None:
                raise MatError("invalid inline YAML map")
            out[k] = _scalar(v)
        return out
    low = s.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "~"):
        return None
    if re.fullmatch(r"[-+]?\d+", s):
        try:
            return int(s)
        except ValueError:
            pass
    if re.fullmatch(r"[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?", s):
        try:
            return float(s)
        except ValueError:
            pass
    return s


class _Parser:
    def __init__(self, tokens):
        self.t = tokens
        self.i = 0

    def parse(self):
        if not self.t:
            return {}
        val = self.node(self.t[0][0])
        if self.i != len(self.t):
            raise MatError("unexpected trailing YAML content at token %d: %r" % (self.i, self.t[self.i][1][:120]))
        return val

    def _is_list(self, content):
        return content == "-" or content.startswith("- ")

    def node(self, indent):
        if self.i >= len(self.t) or self.t[self.i][0] < indent:
            return None
        content = self.t[self.i][1]
        if self._is_list(content):
            return self.seq(indent)
        k, _ = _split_key(content)
        if k is None:
            val = _scalar(content); self.i += 1; return val
        return self.map(indent)

    def seq(self, indent):
        out = []
        while self.i < len(self.t) and self.t[self.i][0] == indent and self._is_list(self.t[self.i][1]):
            content = self.t[self.i][1]
            rest = content[1:].lstrip()
            self.i += 1
            if rest == "":
                if self.i < len(self.t) and self.t[self.i][0] > indent:
                    out.append(self.node(self.t[self.i][0]))
                else:
                    out.append(None)
                continue
            k, v = _split_key(rest)
            if k is not None:
                item = {}
                map_indent = indent + 2
                item[k] = self.value(v, map_indent)
                self.map_into(item, map_indent)
                out.append(item)
            else:
                out.append(_scalar(rest))
        return out

    def map(self, indent):
        out = {}
        self.map_into(out, indent)
        return out

    def map_into(self, out, indent):
        while self.i < len(self.t) and self.t[self.i][0] == indent:
            content = self.t[self.i][1]
            if self._is_list(content):
                break
            k, v = _split_key(content)
            if k is None:
                break
            self.i += 1
            out[k] = self.value(v, indent)

    def value(self, rest, key_indent):
        if rest == "":
            if self.i < len(self.t) and self.t[self.i][0] > key_indent:
                return self.node(self.t[self.i][0])
            return None
        return _scalar(rest)


def parse_yaml(text: str):
    return _Parser(_preprocess_yaml(text)).parse()


@lru_cache(maxsize=256)
def _load_yaml_file(path_str: str):
    path = Path(path_str)
    data = path.read_bytes()
    parsed = parse_yaml(data.decode("utf-8"))
    return parsed, hashlib.sha256(data).hexdigest()


def _normalise_record(data):
    """Unify the two canonical MAT record layouts (header-record and registry-record)
    without dropping or inventing scientific values."""
    if not isinstance(data, dict):
        return data
    out = dict(data)
    if "mat_id" not in out and isinstance(out.get("record_id"), str):
        out["mat_id"] = out["record_id"]
    ident = out.get("identity") if isinstance(out.get("identity"), dict) else {}
    if not out.get("record_name"):
        out["record_name"] = out.get("name") or ident.get("canonical_name") or ident.get("name")
    if out.get("symbol") in (None, "NOT-APPLICABLE", "NOT-AVAILABLE") and ident.get("symbol") not in (None, "NOT-APPLICABLE"):
        out["symbol"] = ident.get("symbol")
    if not isinstance(out.get("atomic_number"), int) and isinstance(ident.get("atomic_number"), int):
        out["atomic_number"] = ident.get("atomic_number")
    return out


class MatAdapter:
    """Offline-first read-only MAT adapter with schema validation + provenance."""

    def __init__(self, root: str | Path | None = None, revision: str = MAT_REVISION):
        self.root = Path(root) if root else MAT_DATA_DIR
        self.revision = revision
        self._index = None
        self._remote_cache: dict[str, dict] = {}
        self._sources = None
        if not (self.root / "records").is_dir():
            raise MatError("MAT data directory is missing: " + str(self.root))

    # ---- indexing ----
    def _build_index(self):
        index = {}
        rec_root = self.root / "records"
        for d in sorted(rec_root.iterdir()):
            if not d.is_dir():
                continue
            m = re.match(r"^(\d{4})-", d.name)
            if not m:
                continue
            mat_id = "MAT:" + m.group(1)
            ypath = d / "data" / "structured" / (d.name + ".yaml")
            if not ypath.is_file():
                continue
            raw_data, sha = _load_yaml_file(str(ypath))
            data = _normalise_record(raw_data)
            index[mat_id] = {"path": str(ypath.relative_to(self.root)), "sha256": sha, "data": data,
                             "layout": "registry-record" if "record_id" in raw_data else "header-record"}
        if not index:
            raise MatError("no MAT records found")
        return index

    @property
    def index(self):
        if self._index is None:
            self._index = self._build_index()
        return self._index

    def _validate(self, data: dict) -> dict:
        errors = []
        if not isinstance(data, dict):
            return {"valid": False, "errors": ["record is not a mapping"], "schema": "mat-record.schema.json",
                    "schema_version": MAT_SCHEMA_VERSION}
        for key in ("mat_id", "record_name", "record_class", "status"):
            if key not in data or data[key] in (None, ""):
                errors.append("missing required field: " + key)
        if not isinstance(data.get("mat_id"), str) or not _MAT_ID.match(str(data.get("mat_id"))):
            errors.append("invalid mat_id")
        if data.get("record_class") not in _RECORD_CLASSES:
            errors.append("invalid record_class")
        for key in ("schema_version", "record_version"):
            if key in data and not _SEMVER.match(str(data[key])):
                errors.append("invalid " + key)
        an = data.get("atomic_number")
        if data.get("record_class") == "CHEMICAL_ELEMENT":
            if not isinstance(an, int) or not (1 <= an <= 118):
                errors.append("element atomic_number must be 1..118")
        return {"valid": not errors, "errors": errors, "schema": "mat-record.schema.json",
                "schema_version": MAT_SCHEMA_VERSION}

    def _provenance(self, entry, *, via="vendored-snapshot"):
        data = entry["data"]
        return {"repository": MAT_REPO, "revision": self.revision,
                "source_path": "records/" + entry["path"].split("records/", 1)[-1],
                "record_layout": entry.get("layout", "header-record"),
                "file_sha256": "sha256:" + entry["sha256"],
                "schema": "mat-record.schema.json", "schema_version": data.get("schema_version"),
                "record_version": data.get("record_version"), "retrieved_via": via,
                "license_note": "Read-only scientific data; attribution/source IDs preserved from MAT."}

    def _decorate(self, entry, *, via="vendored-snapshot"):
        data = entry["data"]
        return {"mat_id": data.get("mat_id"), "record": data,
                "validation": self._validate(data), "provenance": self._provenance(entry, via=via)}

    # ---- record discovery / lookup ----
    def records(self) -> list[dict]:
        out = []
        for mat_id in sorted(self.index):
            d = self.index[mat_id]["data"]
            out.append({"mat_id": mat_id, "record_name": d.get("record_name"),
                        "record_class": d.get("record_class"), "symbol": d.get("symbol"),
                        "atomic_number": d.get("atomic_number"),
                        "record_version": d.get("record_version"),
                        "schema_version": d.get("schema_version"), "status": d.get("status")})
        return out

    def get(self, mat_id: str) -> dict:
        mat_id = str(mat_id or "").strip().upper()
        if not mat_id.startswith("MAT:"):
            m = re.match(r"^0*(\d{1,4})$", mat_id)
            if m:
                mat_id = "MAT:%04d" % int(m.group(1))
        entry = self.index.get(mat_id)
        if entry is None:
            raise MatError("unknown MAT record: " + mat_id)
        return self._decorate(entry)

    def element(self, identifier) -> dict:
        """Lookup element by atomic number, symbol, name or MAT id."""
        ident = str(identifier).strip()
        if isinstance(identifier, int) or re.fullmatch(r"\d{1,3}", ident):
            n = int(ident)
            mat_id = "MAT:%04d" % n
            rec = self.get(mat_id)
            if rec["record"].get("record_class") != "CHEMICAL_ELEMENT":
                raise MatError("MAT:%04d is not a chemical element record" % n)
            return rec
        low = ident.lower()
        for r in self.records():
            if r["record_class"] != "CHEMICAL_ELEMENT":
                continue
            if (str(r.get("symbol") or "").lower() == low or
                    str(r.get("record_name") or "").lower() == low or r["mat_id"] == ident.upper()):
                return self.get(r["mat_id"])
        raise MatError("unknown element: " + ident)

    def search(self, query: str, *, record_class: str | None = None, limit: int = 50) -> list[dict]:
        q = str(query or "").strip().lower()
        if not q:
            raise MatError("search query required")
        if record_class is not None and record_class not in _RECORD_CLASSES:
            raise MatError("invalid record_class filter")
        out = []
        for r in self.records():
            if record_class and r["record_class"] != record_class:
                continue
            hay = " ".join(str(r.get(k) or "") for k in ("mat_id", "record_name", "symbol", "atomic_number")).lower()
            if q in hay:
                out.append(r)
        return out[:max(1, min(int(limit), 200))]

    def properties(self, mat_id: str) -> dict:
        """Return measured/valued property blocks and flat scalar fields with source refs."""
        rec = self.get(mat_id)
        data = rec["record"]
        entries, fields = [], []

        def walk(obj, path):
            if isinstance(obj, dict):
                if "value" in obj and ("unit" in obj or len([k for k in obj if k != "value"]) >= 1):
                    entry = {"path": path, "value": obj.get("value"), "unit": obj.get("unit")}
                    for k in ("uncertainty", "evidence_type", "confidence", "source_id", "source_alias",
                              "source_locator", "value_status", "evidence_review"):
                        if k in obj:
                            entry[k] = obj[k]
                    entries.append(entry)
                for k, v in obj.items():
                    if isinstance(v, (dict, list)):
                        walk(v, path + "." + str(k) if path else str(k))
                    else:
                        fields.append({"path": path + "." + str(k) if path else str(k), "value": v})
            elif isinstance(obj, list):
                for i, v in enumerate(obj):
                    if isinstance(v, (dict, list)):
                        walk(v, "%s[%d]" % (path, i))
        walk(data, "")
        return {"mat_id": rec["mat_id"], "entries": entries, "fields": fields,
                "validation": rec["validation"], "provenance": rec["provenance"]}

    # ---- source registry ----
    def _load_sources(self):
        path = self.root / "data" / "registries" / "sources.yaml"
        if not path.is_file():
            raise MatError("MAT source registry missing")
        data, sha = _load_yaml_file(str(path))
        if not isinstance(data, dict) or not isinstance(data.get("sources"), list):
            raise MatError("invalid MAT source registry")
        idx = {}
        for s in data["sources"]:
            if not isinstance(s, dict) or not s.get("source_id"):
                continue
            for alias in s.get("source_aliases", []) or []:
                idx[str(alias)] = s["source_id"]
            idx[str(s["source_id"])] = s["source_id"]
        return data, sha, idx

    def source(self, source_id: str) -> dict:
        if self._sources is None:
            self._sources = self._load_sources()
        data, sha, idx = self._sources
        sid = idx.get(str(source_id))
        if sid is None:
            raise MatError("unknown MAT source: " + str(source_id))
        src = next((s for s in data["sources"] if s.get("source_id") == sid), None)
        return {"source": src, "provenance": {
            "repository": MAT_REPO, "revision": self.revision,
            "source_path": "data/registries/sources.yaml",
            "file_sha256": "sha256:" + sha, "registry_version": data.get("registry", {}).get("version")}}

    # ---- evidence + controlled remote sync ----
    def evidence_receipt(self, mat_id: str) -> dict:
        rec = self.get(mat_id)
        payload = {"mat_id": rec["mat_id"], "record": rec["record"], "validation": rec["validation"]}
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf8")
        return {"schema": "ergynth.mat.evidence/1", "mat_id": rec["mat_id"],
                "record_digest": "sha256:" + hashlib.sha256(blob).hexdigest(),
                "file_sha256": rec["provenance"]["file_sha256"],
                "repository": MAT_REPO, "revision": self.revision,
                "schema_version": rec["provenance"]["schema_version"],
                "record_version": rec["provenance"]["record_version"],
                "validation": rec["validation"]}

    def sync_record(self, mat_id: str, *, revision: str | None = None, opener=None) -> dict:
        """Fetch one canonical record YAML from the pinned remote revision.

        Read-only, bounded (1 MiB), schema-validated, cached in memory only.
        Network absence leaves the vendored offline snapshot usable.
        """
        rec = self.get(mat_id)
        rel = rec["provenance"]["source_path"]
        rev = self.revision if revision is None else revision
        if rev != MAT_REVISION or self.revision != MAT_REVISION:
            raise MatError("revision does not match the approved MAT snapshot")
        key = rev + ":" + rel
        if key in self._remote_cache:
            return copy.deepcopy(self._remote_cache[key])
        url = "https://raw.githubusercontent.com/%s/%s/%s" % (MAT_REPO, rev, rel)
        if opener is None:
            # Reject redirects before they can leave the approved origin.
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, *args, **kwargs):
                    return None

            with urllib.request.build_opener(NoRedirect()).open(url, timeout=15) as response:
                if response.status != 200 or response.geturl() != url:
                    raise MatError("unexpected MAT response")
                raw = response.read(1_048_577)
        else:
            raw = opener(url)
        if not isinstance(raw, (bytes, bytearray)) or len(raw) > 1_048_576:
            raise MatError("remote MAT record exceeds bound")
        raw = bytes(raw)
        digest = hashlib.sha256(raw).hexdigest()
        if "sha256:" + digest != rec["provenance"]["file_sha256"]:
            raise MatError("remote bytes differ from the pinned MAT snapshot")
        raw_data = parse_yaml(raw.decode("utf8"))
        data = _normalise_record(raw_data)
        if str(data.get("mat_id")) != str(mat_id):
            raise MatError("remote MAT record identity mismatch")
        validation = self._validate(data)
        if not validation["valid"]:
            raise MatError("remote MAT record failed validation: " + "; ".join(validation["errors"]))
        entry = {"path": rel, "sha256": digest, "data": data,
                 "layout": "registry-record" if "record_id" in raw_data else "header-record"}
        out = self._decorate(entry, via="github-raw-pinned")
        self._remote_cache[key] = copy.deepcopy(out)
        return out


_DEFAULT: MatAdapter | None = None


def default_adapter() -> MatAdapter:
    global _DEFAULT
    if _DEFAULT is None:
        _DEFAULT = MatAdapter()
    return _DEFAULT
