"""Universal Creation Engine — first deterministic vertical slice.

Idea -> structured requirements -> editable plan -> specialist team roles ->
working self-contained application files -> live preview -> conversational/
manual edits -> deterministic tests -> checkpoint -> zip export.

The generator is deterministic and explicitly labelled as such; it is not
presented as genuine AI generation. Provider-backed creation can be layered on
the same persisted project model later.
"""
from __future__ import annotations

import base64
import hashlib
import html
import json
import re
import secrets
import zipfile
from contextlib import contextmanager
from datetime import datetime, timezone
from io import BytesIO

KINDS = ("website", "webapp", "api", "document", "fullstack")


class CreationError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _digest_files(files: dict) -> str:
    blob = json.dumps(files, sort_keys=True, separators=(",", ":")).encode("utf8")
    return "sha256:" + hashlib.sha256(blob).hexdigest()


@contextmanager
def _write(conn):
    if conn.in_transaction:
        raise CreationError("creation operation requires its own transaction")
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


def _event(conn, project_id, tenant_id, event, detail=None):
    conn.execute("INSERT INTO creation_events (project_id, tenant_id, at, event, detail) VALUES (?, ?, ?, ?, ?)",
                 (project_id, tenant_id, _now(), event, json.dumps(detail or {}, sort_keys=True)))


def _record_version_in_tx(conn, project_id, tenant_id, version, files, digest, summary, message_id=None):
    conn.execute("INSERT INTO creation_versions (id, project_id, tenant_id, version, files, digest, summary, message_id, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 ("cv_" + secrets.token_hex(8), project_id, tenant_id, int(version),
                  json.dumps(files, sort_keys=True), digest, str(summary)[:300], message_id, _now()))


def _record_message_in_tx(conn, project_id, tenant_id, role, content, engine="", meta=None):
    mid = "cm_" + secrets.token_hex(8)
    conn.execute("INSERT INTO creation_messages (id, project_id, tenant_id, role, content, engine, meta, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (mid, project_id, tenant_id, role, str(content)[:4000], engine,
                  json.dumps(meta or {}, sort_keys=True), _now()))
    return mid


def _seed_blocks_in_tx(conn, project_id, tenant_id, requirements, plan, team):
    now = _now()
    for r in requirements:
        impl = r.get("status") == "implemented"
        ev = {"implementation": impl, "connected": False, "tested": False, "verified": False, "accepted": False}
        conn.execute("INSERT INTO creation_blocks (id, project_id, tenant_id, block_key, name, kind, evidence, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, 'requirement', ?, ?, ?)",
                     ("cb_" + secrets.token_hex(8), project_id, tenant_id, r["id"], r["text"][:200],
                      json.dumps(ev, sort_keys=True), now, now))
    for p in plan:
        conn.execute("INSERT INTO creation_blocks (id, project_id, tenant_id, block_key, name, kind, evidence, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, 'phase', ?, ?, ?)",
                     ("cb_" + secrets.token_hex(8), project_id, tenant_id, "phase:" + p["phase"], p["phase"],
                      json.dumps({"implementation": p["status"] == "done", "connected": False,
                                  "tested": p["phase"] == "test" and p["status"] == "done",
                                  "verified": False, "accepted": False}, sort_keys=True), now, now))
    for t in team:
        conn.execute("INSERT INTO creation_blocks (id, project_id, tenant_id, block_key, name, kind, evidence, created_at, updated_at) "
                     "VALUES (?, ?, ?, ?, ?, 'role', ?, ?, ?)",
                     ("cb_" + secrets.token_hex(8), project_id, tenant_id, "role:" + t["role"], t["role"],
                      json.dumps({"implementation": False, "connected": False, "tested": False,
                                  "verified": False, "accepted": False}, sort_keys=True), now, now))


def _set_block_dimension_in_tx(conn, project_id, dim, value, kind=None):
    rows = conn.execute("SELECT id, evidence FROM creation_blocks WHERE project_id = ?" + (" AND kind = ?" if kind else ""),
                        (project_id, kind) if kind else (project_id,)).fetchall()
    for r in rows:
        try:
            ev = json.loads(r["evidence"])
        except ValueError:
            ev = {}
        ev[dim] = bool(value)
        conn.execute("UPDATE creation_blocks SET evidence = ?, updated_at = ? WHERE id = ?",
                     (json.dumps(ev, sort_keys=True), _now(), r["id"]))


_COLOR_MAP = {"blue": "#2563eb", "green": "#16a34a", "red": "#dc2626", "purple": "#7c3aed",
              "orange": "#ea580c", "teal": "#0d9488", "pink": "#db2777", "black": "#111827"}


def _apply_change(files: dict, message: str, project_name: str):
    """Deterministic conversational change engine (offline fallback).

    Returns (new_files, changed_paths, summary, applied, reason). Deterministic
    changes are clearly labelled and never claim AI inference.
    """
    import html as _html
    text = str(message or "").strip()
    low = text.lower()
    new = dict(files)
    changed = []
    notes = []
    # title / heading rename
    m = re.search(r"(?:change|rename|set|update)\s+(?:the\s+)?(?:page\s+)?(?:title|name|heading)\s+to\s+(.+)$", text, re.I)
    if not m:
        m = re.search(r"(?:call it|rename it to)\s+(.+)$", text, re.I)
    if m:
        new_title = m.group(1).strip().strip('".')[:100]
        if new_title:
            esc = _html.escape(new_title)
            idx = new.get("index.html", "")
            idx = re.sub(r"<title>.*?</title>", "<title>%s</title>" % esc, idx, flags=re.S)
            idx = re.sub(r"<h1>.*?</h1>", "<h1>%s</h1>" % esc, idx, count=1, flags=re.S)
            if idx != new.get("index.html", ""):
                new["index.html"] = idx; changed.append("index.html")
                notes.append("renamed heading/title to %s" % new_title)
    # dark mode / colours
    if "dark mode" in low or "dark theme" in low:
        css = new.get("styles.css", "")
        css += "\n/* ergynth conversation patch: dark theme */\nbody{background:#0f172a !important;color:#f8fafc !important}.card{background:#1e293b !important;border-color:#334155 !important}input{background:#0f172a !important;color:#f8fafc !important}"
        new["styles.css"] = css; changed.append("styles.css"); notes.append("applied dark theme")
    for color_name, hexval in _COLOR_MAP.items():
        if re.search(r"\b(?:primary|accent|button|colour|color).*\b" + color_name + r"\b|\b" + color_name + r"\b.*\b(?:primary|accent|button|colour|color)\b|make it " + color_name + r"\b", low):
            css = new.get("styles.css", "")
            css += "\n/* ergynth conversation patch: %s accent */\nbutton,.card h2{background:%s !important;border-color:%s !important}h1{color:%s !important}" % (color_name, hexval, hexval, hexval)
            new["styles.css"] = css; changed.append("styles.css"); notes.append("applied %s accent" % color_name)
            break
    # additions
    idx = new.get("index.html", "")
    def add_snippet(snippet, desc):
        nonlocal idx
        marker_text = "</main>"
        if marker_text in idx:
            idx = idx.replace(marker_text, snippet + "\n</main>", 1)
        else:
            idx += snippet
        notes.append(desc)
    if re.search(r"\badd\b.*\bfooter\b", low):
        add_snippet('<footer class="muted">Built with Ergynth</footer>', "added footer")
    if re.search(r"\badd\b.*\b(?:button|cta)\b", low):
        add_snippet('<section class="card"><h2>New action</h2><button type="button" id="extra-button">Action</button></section>', "added button section")
    if re.search(r"\badd\b.*\bcard\b", low):
        add_snippet('<section class="card"><h2>New section</h2><p>Added by an authorised project change.</p></section>', "added card section")
    if re.search(r"\badd\b.*\bform\b", low):
        add_snippet('<section class="card"><h2>New form</h2><form id="extra-form"><input placeholder="Enter value" required><button type="submit">Submit</button></form></section>', "added form section")
    if idx != new.get("index.html", ""):
        new["index.html"] = idx
        if "index.html" not in changed:
            changed.append("index.html")
    if changed:
        return new, sorted(set(changed)), "; ".join(notes), True, ""
    supported = ("Supported deterministic directives: change/rename title to X; make it dark mode; "
                 "make accent/button blue|green|red|purple|orange|teal|pink; add footer/button/card/form.")
    return files, [], "", False, "No deterministic rule matched this request. " + supported


def _apply_ai_changes(conn, tenant_id: str, project_id: str, r, files: dict, message: str,
                      model: str | None = None):
    from . import ai_runtime, creation_ai
    context = messages(conn, tenant_id, project_id, limit=12)
    convo = [{"role": m["role"], "content": m["content"][:2000]} for m in context if m["role"] in ("user", "assistant")][-8:]
    file_excerpt = {k: v[:4000] for k, v in list(files.items())[:8]}
    system = ("You are Ergynth Creation Engine editing an existing project. Return ONLY strict JSON with keys "
              "changes (array of objects with path and complete new file content) and summary (string). "
              "Only include paths you change; paths must be relative and safe. Never include secrets, credentials or .env files.")
    user = ("Project: %s\nKind: %s\nRequested change: %s\nCurrent files (excerpt):\n%s" %
            (r["name"], r["kind"], message, json.dumps(file_excerpt, sort_keys=True)))
    schema = {"type": "object", "required": ["changes", "summary"],
              "properties": {"changes": {"type": "array", "minItems": 1, "maxItems": 12,
                                          "items": {"type": "object", "required": ["path", "content"],
                                                    "properties": {"path": {"type": "string"},
                                                                   "content": {"type": "string"}},
                                                    "additionalProperties": False}},
                             "summary": {"type": "string"}},
              "additionalProperties": False}
    out = ai_runtime.chat(conn, tenant_id, convo + [{"role": "user", "content": user}],
                          system=system, model=model, max_tokens=4000, json_schema=schema, timeout=120)
    structured = out["structured"]
    change_map = {c["path"]: c["content"] for c in structured["changes"]}
    safe = creation_ai.safe_ai_files(change_map)
    new_files = dict(files); changed = []
    for path, content in safe.items():
        if new_files.get(path) != content:
            new_files[path] = content; changed.append(path)
    if not changed:
        raise CreationError("AI response did not change any file content")
    return new_files, sorted(changed), str(structured.get("summary") or "")[:500], out


def converse(conn, tenant_id: str, project_id: str, message: str, *, use_ai: bool = False,
             model: str | None = None) -> dict:
    if not isinstance(message, str) or not message.strip() or len(message) > 4000:
        raise CreationError("message must be 1-4000 characters")
    r = _row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    with _write(conn):
        mid_user = _record_message_in_tx(conn, project_id, tenant_id, "user", message.strip())
    ai_out = None; ai_error = ""
    if use_ai:
        try:
            new_files, changed, summary, ai_out = _apply_ai_changes(conn, tenant_id, project_id, r, files, message, model=model)
            engine = "ai-provider"; ai_executed = bool(ai_out.get("ai_executed"))
        except Exception as exc:  # noqa: BLE001 - fallback handled explicitly
            ai_error = str(exc)[:300]
            new_files, changed, summary, applied, reason = _apply_change(files, message, r["name"])
            if not applied:
                with _write(conn):
                    mid = _record_message_in_tx(conn, project_id, tenant_id, "assistant",
                                                "Live AI change failed: " + ai_error + " " + reason,
                                                "deterministic-fallback",
                                                {"applied": False, "ai_executed": False, "ai_error": ai_error})
                    _event(conn, project_id, tenant_id, "conversation_no_change", {"message_id": mid})
                return {"applied": False, "reason": "Live AI change failed: " + ai_error + " " + reason,
                        "changed_paths": [], "version": r["checkpoint"], "engine": "deterministic-fallback",
                        "ai_executed": False, "fallback": True}
            engine = "deterministic-fallback"; ai_executed = False
    else:
        new_files, changed, summary, applied, reason = _apply_change(files, message, r["name"])
        if not applied:
            with _write(conn):
                mid = _record_message_in_tx(conn, project_id, tenant_id, "assistant", reason,
                                            "deterministic-fallback", {"applied": False, "ai_executed": False})
                _event(conn, project_id, tenant_id, "conversation_no_change", {"message_id": mid})
            return {"applied": False, "reason": reason, "changed_paths": [], "version": r["checkpoint"],
                    "engine": "deterministic-fallback", "ai_executed": False}
        engine = "deterministic-change-engine"; ai_executed = False
    digest = _digest_files(new_files)
    version = int(r["checkpoint"]) + 1
    with _write(conn):
        meta = {"applied": True, "changed_paths": changed, "version": version, "ai_executed": ai_executed,
                "engine": engine, "fallback_reason": ai_error}
        if ai_out:
            meta["provider"] = ai_out.get("provider"); meta["model"] = ai_out.get("model")
            meta["usage"] = ai_out.get("usage") or {}
        mid = _record_message_in_tx(conn, project_id, tenant_id, "assistant",
                                    "Applied: " + summary + ". Candidate version %d created; run tests before accepting." % version,
                                    engine, meta)
        conn.execute("UPDATE creation_projects SET files = ?, digest = ?, checkpoint = ?, status = 'edited', updated_at = ? "
                     "WHERE id = ? AND tenant_id = ?",
                     (json.dumps(new_files, sort_keys=True), digest, version, _now(), project_id, tenant_id))
        _record_version_in_tx(conn, project_id, tenant_id, version, new_files, digest, summary, mid)
        _set_block_dimension_in_tx(conn, project_id, "tested", False)
        _set_block_dimension_in_tx(conn, project_id, "verified", False)
        _event(conn, project_id, tenant_id, "conversation_change",
               {"version": version, "changed_paths": changed, "summary": summary, "message_id": mid,
                "engine": engine, "ai_executed": ai_executed})
        _sync_graph(conn, tenant_id, project_id, files=new_files, reason="conversation_change", changed_paths=changed)
    return {"applied": True, "changed_paths": changed, "summary": summary, "version": version,
            "digest": digest, "engine": engine, "ai_executed": ai_executed,
            "fallback": bool(ai_error), "fallback_reason": ai_error,
            "provider": (ai_out or {}).get("provider"), "model": (ai_out or {}).get("model"),
            "assistant": {"message_id": mid, "role": "assistant", "content": "Applied: " + summary}}

def messages(conn, tenant_id: str, project_id: str, limit: int = 100) -> list[dict]:
    _row(conn, tenant_id, project_id)
    rows = conn.execute("SELECT id, role, content, engine, meta, created_at FROM creation_messages "
                        "WHERE project_id = ? AND tenant_id = ? ORDER BY rowid LIMIT ?",
                        (project_id, tenant_id, max(1, min(int(limit), 300)))).fetchall()
    out = []
    for x in rows:
        d = dict(x)
        try:
            d["meta"] = json.loads(d["meta"])
        except ValueError:
            pass
        out.append(d)
    return out


def list_versions(conn, tenant_id: str, project_id: str) -> list[dict]:
    _row(conn, tenant_id, project_id)
    rows = conn.execute("SELECT version, digest, summary, message_id, created_at FROM creation_versions "
                        "WHERE project_id = ? AND tenant_id = ? ORDER BY version", (project_id, tenant_id)).fetchall()
    return [dict(x) for x in rows]


def restore_version(conn, tenant_id: str, project_id: str, version: int) -> dict:
    r = _row(conn, tenant_id, project_id)
    v = conn.execute("SELECT * FROM creation_versions WHERE project_id = ? AND tenant_id = ? AND version = ?",
                     (project_id, tenant_id, int(version))).fetchone()
    if v is None:
        raise CreationError("creation version not found")
    if int(version) == int(r["checkpoint"]):
        return {"project_id": project_id, "duplicate": True, "version": r["checkpoint"], "digest": r["digest"]}
    files = json.loads(v["files"])
    new_version = int(r["checkpoint"]) + 1
    digest = _digest_files(files)
    with _write(conn):
        conn.execute("UPDATE creation_projects SET files = ?, digest = ?, checkpoint = ?, status = 'restored', "
                     "updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (json.dumps(files, sort_keys=True), digest, new_version, _now(), project_id, tenant_id))
        mid = _record_message_in_tx(conn, project_id, tenant_id, "assistant",
                                    "Restored files from version %d as new version %d." % (int(version), new_version),
                                    "checkpoint-restore", {"restored_from": int(version), "version": new_version})
        _record_version_in_tx(conn, project_id, tenant_id, new_version, files, digest,
                              "Restored from version %d" % int(version), mid)
        _set_block_dimension_in_tx(conn, project_id, "tested", False)
        _set_block_dimension_in_tx(conn, project_id, "verified", False)
        _event(conn, project_id, tenant_id, "checkpoint_restored", {"from": int(version), "new_version": new_version})
        _sync_graph(conn, tenant_id, project_id, files=files, reason="checkpoint_restored")
    return {"project_id": project_id, "duplicate": False, "restored_from": int(version),
            "version": new_version, "digest": digest, "files": files}


def progress(conn, tenant_id: str, project_id: str) -> dict:
    _row(conn, tenant_id, project_id)
    rows = conn.execute("SELECT block_key, name, kind, evidence FROM creation_blocks WHERE project_id = ? AND tenant_id = ? "
                        "ORDER BY kind, block_key", (project_id, tenant_id)).fetchall()
    dims = ("implementation", "connected", "tested", "verified", "accepted")
    blocks, totals = [], {d: 0 for d in dims}
    for r in rows:
        try:
            ev = json.loads(r["evidence"])
        except ValueError:
            ev = {}
        b = {"key": r["block_key"], "name": r["name"], "kind": r["kind"]}
        for d in dims:
            val = bool(ev.get(d)); b[d] = val; totals[d] += int(val)
        blocks.append(b)
    denom = len(blocks)
    pct = {d: (round(100.0 * totals[d] / denom, 1) if denom else 0.0) for d in dims}
    return {"project_id": project_id, "blocks": blocks, "denominator": denom,
            "numerators": totals, "percentages": pct,
            "calculation": "verified applied block weight / total applicable blocks * 100 (equal weights)",
            "note": "Independent verification and acceptance are tracked separately from implementation."}


def _keywords(idea: str) -> list[str]:
    words = re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", idea.lower())
    stop = {"this", "that", "with", "from", "into", "have", "want", "need", "make", "build", "create",
            "application", "website", "should", "would", "which", "their", "there", "about", "using"}
    return list(dict.fromkeys(w for w in words if w not in stop))[:8]


def _generate_files(name: str, idea: str, kind: str) -> dict:
    title = html.escape(name)
    idea_text = html.escape(idea)
    index = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title><link rel="stylesheet" href="styles.css"></head>
<body><main>
<h1>__TITLE__</h1>
<p class="idea">__IDEA__</p>
<section class="card">
  <h2>Quick capture</h2>
  <form id="item-form"><input id="item-input" required maxlength="120" placeholder="Add a note or task"><button type="submit">Add</button></form>
  <ul id="items" aria-live="polite"></ul>
  <button id="clear" type="button">Clear all</button>
</section>
<p class="muted">Generated deterministically by Ergynth Creation Engine. Edit these files freely.</p>
</main><script src="app.js"></script></body></html>""".replace("__TITLE__", title).replace("__IDEA__", idea_text)
    styles = """*{box-sizing:border-box}body{margin:0;font-family:-apple-system,system-ui,sans-serif;background:#f8fafc;color:#0f172a;padding:24px}main{max-width:680px;margin:0 auto}h1{margin:0 0 8px}.idea{opacity:.8;line-height:1.5}.card{background:#fff;border:1px solid #dbe2ea;border-radius:14px;padding:16px;margin-top:16px}form{display:flex;gap:8px;flex-wrap:wrap}input{flex:1;min-width:180px;padding:10px;border:1px solid #cbd5e1;border-radius:8px;font:inherit}button{padding:10px 14px;border-radius:8px;border:1px solid #2563eb;background:#2563eb;color:#fff;font:inherit;cursor:pointer}#clear{background:#fff;color:#0f172a;border-color:#cbd5e1;margin-top:10px}#items{padding-left:20px;line-height:1.8}.muted{opacity:.65;font-size:.85rem}@media(max-width:480px){body{padding:14px}}"""
    app_js = """const KEY = 'ergynth-creation-items';
const list = document.getElementById('items');
const input = document.getElementById('item-input');
const form = document.getElementById('item-form');
const clear = document.getElementById('clear');
let items = [];
try { items = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { items = []; }
function save(){ try { localStorage.setItem(KEY, JSON.stringify(items)); } catch (e) {} }
function render(){
  list.innerHTML = '';
  items.forEach((text, i) => {
    const li = document.createElement('li');
    li.textContent = text;
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = 'Done'; b.setAttribute('aria-label', 'Remove ' + text);
    b.addEventListener('click', () => { items.splice(i, 1); save(); render(); });
    li.appendChild(document.createTextNode(' ')); li.appendChild(b); list.appendChild(li);
  });
}
form.addEventListener('submit', e => {
  e.preventDefault();
  const value = input.value.trim();
  if (!value) return;
  items.push(value); input.value = ''; save(); render();
});
clear.addEventListener('click', () => { items = []; save(); render(); });
render();
"""
    readme = "# %s\n\nIdea: %s\n\nGenerated by Ergynth Creation Engine (%s).\n\nFiles:\n- index.html\n- styles.css\n- app.js\n- requirements.json\n" % (name, idea, kind)
    requirements = json.dumps({"name": name, "idea": idea, "kind": kind}, indent=2, sort_keys=True)
    return {"index.html": index, "styles.css": styles, "app.js": app_js,
            "README.md": readme, "requirements.json": requirements}


def _sync_graph(conn, tenant_id: str, project_id: str, *, files=None, requirements=None, plan=None,
                team=None, provenance=None, reason="sync", changed_paths=None):
    from . import dev_graph
    return dev_graph.sync_project(conn, tenant_id, project_id, files=files or {}, requirements=requirements,
                                  plan=plan, team=team, provenance=provenance, reason=reason,
                                  changed_paths=changed_paths)


def create_project(conn, tenant_id: str, name: str, idea: str, *, kind: str = "website", autonomy: int = 3,
                   idempotency_key: str, use_ai: bool = False, allow_fallback: bool = True,
                   model: str | None = None) -> dict:
    name = str(name or "").strip()
    idea = str(idea or "").strip()
    if not name or len(name) > 120:
        raise CreationError("project name required (max 120 chars)")
    if len(idea) < 10 or len(idea) > 4000:
        raise CreationError("idea must be 10-4000 characters")
    if kind not in KINDS:
        raise CreationError("kind must be one of: " + ", ".join(KINDS))
    if isinstance(autonomy, bool) or not isinstance(autonomy, int) or not (0 <= autonomy <= 5):
        raise CreationError("autonomy must be 0..5")
    if not isinstance(idempotency_key, str) or not idempotency_key or len(idempotency_key) > 200:
        raise CreationError("idempotency_key required")
    existing = conn.execute("SELECT * FROM creation_projects WHERE tenant_id = ? AND idempotency_key = ?",
                            (tenant_id, idempotency_key)).fetchone()
    if existing is not None:
        if existing["idea"] != idea or existing["name"] != name:
            raise CreationError("idempotency key already bound to a different creation")
        return {"project_id": existing["id"], "duplicate": True, "status": existing["status"]}
    if conn.execute("SELECT 1 FROM tenants WHERE id = ?", (tenant_id,)).fetchone() is None:
        raise CreationError("unknown tenant")
    keywords = _keywords(idea)
    requirements = [
        {"id": "R1", "text": "Working %s generated from the supplied idea" % kind, "status": "implemented"},
        {"id": "R2", "text": "Responsive layout for phone, tablet and desktop", "status": "implemented"},
        {"id": "R3", "text": "Accessible semantics and keyboard-operable controls", "status": "implemented"},
        {"id": "R4", "text": "Editable, exportable self-contained source files", "status": "implemented"},
    ]
    for i, kw in enumerate(keywords[:4], start=5):
        requirements.append({"id": "R%d" % i, "text": "Address idea keyword: %s" % kw, "status": "planned"})
    plan = [
        {"phase": "requirements", "status": "done"},
        {"phase": "design", "status": "done"},
        {"phase": "build", "status": "done"},
        {"phase": "test", "status": "pending"},
        {"phase": "export", "status": "ready"},
    ]
    team = [
        {"role": "product-manager", "mode": "conceptual-role", "ai_executed": False},
        {"role": "designer", "mode": "conceptual-role", "ai_executed": False},
        {"role": "frontend-engineer", "mode": "deterministic-generator", "ai_executed": False},
        {"role": "qa-engineer", "mode": "deterministic-tests", "ai_executed": False},
    ]
    ai_provenance = None; fallback_reason = ""; generator_label = "deterministic"; ai_executed = False
    if use_ai:
        try:
            if kind == "fullstack":
                from . import fullstack_ai
                gen = fullstack_ai.generate_fullstack_ai(conn, tenant_id, name, idea, model=model)
                for i, txt in enumerate(gen.get("architecture", {}).get("requirements", [])[:8], start=1):
                    requirements.append({"id": "AIR%d" % i, "text": str(txt)[:200], "status": "implemented"})
            else:
                from . import creation_ai
                gen = creation_ai.generate_files_with_ai(conn, tenant_id, name, idea, kind, model=model)
            files = gen["files"]; ai_provenance = dict(gen["provenance"])
            if kind == "fullstack":
                ai_provenance["execution"] = gen.get("execution")
                ai_provenance["architecture"] = gen.get("architecture")
            generator_label = "ai-provider"; ai_executed = bool(ai_provenance.get("ai_executed"))
            team = [
                {"role": "product-manager", "mode": "provider-backed-ai" if ai_executed else "simulated", "ai_executed": ai_executed},
                {"role": "architect", "mode": "provider-backed-ai" if ai_executed else "simulated", "ai_executed": ai_executed},
                {"role": "frontend-engineer", "mode": "provider-backed-ai" if ai_executed else "simulated", "ai_executed": ai_executed},
                {"role": "qa-engineer", "mode": "deterministic-tests", "ai_executed": False},
            ]
        except Exception as exc:  # noqa: BLE001 - honest fallback only when allowed
            if not allow_fallback:
                raise CreationError("live AI generation failed: " + str(exc)[:250]) from exc
            fallback_reason = str(exc)[:300]
            if kind == "fullstack":
                from . import fullstack_templates
                files = fullstack_templates.generate_fullstack_files(name, idea)
            else:
                files = _generate_files(name, idea, kind)
            generator_label = "deterministic-fallback"; ai_executed = False
    else:
        if kind == "fullstack":
            from . import fullstack_templates
            files = fullstack_templates.generate_fullstack_files(name, idea)
        else:
            files = _generate_files(name, idea, kind)
    digest = _digest_files(files)
    pid = "cp_" + secrets.token_hex(8)
    now = _now()
    with _write(conn):
        conn.execute(
            "INSERT INTO creation_projects (id, tenant_id, name, idea, kind, autonomy, status, requirements, plan, team, "
            "files, checkpoint, digest, idempotency_key, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'built', ?, ?, ?, ?, 1, ?, ?, ?, ?)",
            (pid, tenant_id, name, idea, kind, autonomy, json.dumps(requirements), json.dumps(plan),
             json.dumps(team), json.dumps(files, sort_keys=True), digest, idempotency_key, now, now))
        event_meta = {"kind": kind, "autonomy": autonomy, "generator": generator_label, "ai_executed": ai_executed}
        if ai_provenance:
            event_meta["provider"] = ai_provenance.get("provider"); event_meta["model"] = ai_provenance.get("model")
            event_meta["usage"] = ai_provenance.get("usage") or {}
        if fallback_reason:
            event_meta["fallback_reason"] = fallback_reason
        _event(conn, pid, tenant_id, "created", event_meta)
        _record_version_in_tx(conn, pid, tenant_id, 1, files, digest, "Initial %s generation" % generator_label)
        msg_text = ("Generated initial working application files for '%s' using %s/%s." %
                    (name, ai_provenance.get("provider"), ai_provenance.get("model"))
                    if ai_executed and ai_provenance else
                    "Generated initial working application files for '%s' (deterministic%s). Ask for changes or edit files." %
                    (name, " fallback: " + fallback_reason if fallback_reason else ""))
        _record_message_in_tx(conn, pid, tenant_id, "assistant", msg_text,
                              "ai-provider" if ai_executed else "deterministic-generator",
                              {"version": 1, "ai_executed": ai_executed, "generator": generator_label,
                               "provider": (ai_provenance or {}).get("provider"),
                               "model": (ai_provenance or {}).get("model")})
        _seed_blocks_in_tx(conn, pid, tenant_id, requirements, plan, team)
        _sync_graph(conn, tenant_id, pid, files=files, requirements=requirements, plan=plan, team=team,
                    provenance={"provider": (ai_provenance or {}).get("provider"), "model": (ai_provenance or {}).get("model"),
                                "ai_executed": ai_executed, "simulated": False}, reason="created")
    return {"project_id": pid, "duplicate": False, "status": "built", "name": name, "idea": idea,
            "kind": kind, "requirements": requirements, "plan": plan, "team": team,
            "files": files, "checkpoint": 1, "digest": digest,
            "preview": {"entry": "index.html", "self_contained": True},
            "provenance": {"generator": ("ergynth.creation.provider/1" if ai_executed else "ergynth.creation.deterministic/1"),
                           "engine": generator_label, "ai_executed": ai_executed, "simulated": False,
                           "provider": (ai_provenance or {}).get("provider"),
                           "model": (ai_provenance or {}).get("model"),
                           "usage": (ai_provenance or {}).get("usage") or {},
                           "usage_total": (ai_provenance or {}).get("usage_total") or {},
                           "pipeline": (ai_provenance or {}).get("pipeline"),
                           "calls": (ai_provenance or {}).get("calls") or [],
                           "repair_attempts": (ai_provenance or {}).get("repair_attempts", 0),
                           "repair_history": (ai_provenance or {}).get("repair_history") or [],
                           "architecture": (ai_provenance or {}).get("architecture"),
                           "execution": (ai_provenance or {}).get("execution"),
                           "fallback_reason": fallback_reason}}


def list_projects(conn, tenant_id: str) -> list[dict]:
    rows = conn.execute("SELECT id, name, idea, kind, status, checkpoint, digest, created_at, updated_at "
                        "FROM creation_projects WHERE tenant_id = ? ORDER BY created_at DESC", (tenant_id,)).fetchall()
    return [dict(r) for r in rows]


def _row(conn, tenant_id, project_id):
    row = conn.execute("SELECT * FROM creation_projects WHERE id = ? AND tenant_id = ?",
                       (project_id, tenant_id)).fetchone()
    if row is None:
        raise CreationError("creation project not found")
    return row


def get_project(conn, tenant_id: str, project_id: str) -> dict:
    r = _row(conn, tenant_id, project_id)
    out = dict(r)
    for key in ("requirements", "plan", "team", "files"):
        out[key] = json.loads(out[key])
    out["preview"] = {"entry": "index.html", "self_contained": True}
    out["events"] = [dict(e) for e in conn.execute(
        "SELECT at, event, detail FROM creation_events WHERE project_id = ? AND tenant_id = ? ORDER BY id",
        (project_id, tenant_id)).fetchall()]
    return out


def update_file(conn, tenant_id: str, project_id: str, path: str, content: str) -> dict:
    r = _row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    if not isinstance(path, str) or path not in files:
        raise CreationError("unknown project file: " + str(path))
    if not isinstance(content, str) or len(content) > 200_000:
        raise CreationError("file content must be text up to 200000 chars")
    files[path] = content
    digest = _digest_files(files)
    checkpoint = int(r["checkpoint"]) + 1
    now = _now()
    with _write(conn):
        conn.execute("UPDATE creation_projects SET files = ?, digest = ?, checkpoint = ?, status = 'edited', "
                     "updated_at = ? WHERE id = ? AND tenant_id = ?",
                     (json.dumps(files, sort_keys=True), digest, checkpoint, now, project_id, tenant_id))
        _event(conn, project_id, tenant_id, "file_updated", {"path": path, "digest": digest,
                                                           "checkpoint": checkpoint})
        _record_version_in_tx(conn, project_id, tenant_id, checkpoint, files, digest, "Edited " + path)
        _set_block_dimension_in_tx(conn, project_id, "tested", False)
        _set_block_dimension_in_tx(conn, project_id, "verified", False)
        _sync_graph(conn, tenant_id, project_id, files=files, reason="file_updated", changed_paths=[path])
    return {"project_id": project_id, "path": path, "checkpoint": checkpoint, "digest": digest,
            "status": "edited"}


def test_project(conn, tenant_id: str, project_id: str) -> dict:
    r = _row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    checks = [
        {"name": "index_present", "passed": "index.html" in files},
        {"name": "styles_linked", "passed": 'href="styles.css"' in files.get("index.html", "")},
        {"name": "script_linked", "passed": 'src="app.js"' in files.get("index.html", "")},
        {"name": "responsive_viewport", "passed": "viewport" in files.get("index.html", "")},
        {"name": "readme_present", "passed": "README.md" in files},
    ]
    passed = all(c["passed"] for c in checks)
    report = {"passed": passed, "checks": checks, "digest": r["digest"],
              "kind": "deterministic-static-checks", "browser_executed": False,
              "limitations": "Static integrity checks only; live browser qualification is reported separately."}
    if passed:
        plan = json.loads(r["plan"])
        for phase in plan:
            if phase["phase"] in ("test", "export"):
                phase["status"] = "done"
        with _write(conn):
            conn.execute("UPDATE creation_projects SET status = 'tested', plan = ?, updated_at = ? "
                         "WHERE id = ? AND tenant_id = ?",
                         (json.dumps(plan), _now(), project_id, tenant_id))
            _event(conn, project_id, tenant_id, "tested", {"checks": len(checks), "passed": True})
            _set_block_dimension_in_tx(conn, project_id, "tested", True, kind="requirement")
            _sync_graph(conn, tenant_id, project_id, files=files, reason="test_passed")
    if not passed:
        from . import dev_graph
        with _write(conn):
            failed = [c["name"] for c in checks if not c["passed"]]
            dev_graph.record_defect(conn, tenant_id, project_id, "static:" + ",".join(failed),
                                    "deterministic static checks failed: " + ", ".join(failed),
                                    files=[p for p in files], severity="error")
            _event(conn, project_id, tenant_id, "test_failed", {"checks": len(checks), "failed": failed})
    return {"project_id": project_id, **report, "status": "tested" if passed else r["status"]}


def export_archive(conn, tenant_id: str, project_id: str) -> dict:
    r = _row(conn, tenant_id, project_id)
    files = json.loads(r["files"])
    buf = BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(files):
            zf.writestr(path, files[path])
    raw = buf.getvalue()
    return {"project_id": project_id, "filename": (r["name"].lower().replace(" ", "-")[:40] or "project") + ".zip",
            "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
            "archive_base64": base64.b64encode(raw).decode("ascii"),
            "files": sorted(files), "digest": r["digest"]}
