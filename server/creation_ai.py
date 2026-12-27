"""Genuine provider-backed project generation helpers for the Creation Engine."""
from __future__ import annotations
import json
from . import ai_runtime


class GenerationError(ValueError):
    pass


def safe_ai_files(files: dict) -> dict:
    if not isinstance(files, dict) or not files:
        raise GenerationError("AI generation returned no files")
    if len(files) > 40:
        raise GenerationError("AI generation returned too many files")
    total = 0; clean = {}
    for path, content in files.items():
        if not isinstance(path, str) or not isinstance(content, str):
            raise GenerationError("AI files must map text paths to text content")
        p = path.replace("\\", "/").lstrip("./")
        if not p or p.startswith("/") or ".." in p.split("/") or p.startswith(".git"):
            raise GenerationError("unsafe generated path: " + str(path)[:80])
        if any(part in (".env", ".ssh", "node_modules") for part in p.split("/")):
            raise GenerationError("forbidden generated path: " + p[:80])
        if len(content) > 200_000 or len(p) > 160:
            raise GenerationError("generated file exceeds limits")
        total += len(content)
        clean[p] = content
    if total > 700_000:
        raise GenerationError("AI generated files exceed total size limit")
    return clean


def generate_files_with_ai(conn, tenant_id: str, name: str, idea: str, kind: str, *,
                           model: str | None = None, max_tokens: int = 6000) -> dict:
    if kind == "fullstack":
        wanted = ("Return a compact working full-stack application with files: index.html, styles.css, app.js, "
                  "backend/app.py (Python stdlib only, SQLite, auth, tenant isolation, project/task CRUD), "
                  "backend/test_app.py (unittest), requirements.txt, README.md. Keep code concise and functional.")
        required = ("backend/app.py", "index.html", "README.md")
    else:
        wanted = "Return index.html, styles.css, app.js, README.md and requirements.json for a polished responsive application."
        required = ("index.html", "README.md")
    system = ("You are Ergynth Creation Engine. Generate real, complete, editable project source files as strict JSON. "
              "Return ONLY a JSON object with keys files (object mapping relative path -> complete file text) and summary (string). "
              "Never include secrets, credentials, .env files or absolute paths. Keep files concise (target under 8KB total). " + wanted)
    schema = {"type": "object", "required": ["files", "summary"],
              "properties": {"files": {"type": "object", "additionalProperties": {"type": "string"}},
                             "summary": {"type": "string"}}, "additionalProperties": False}
    out = ai_runtime.chat(conn, tenant_id,
                          [{"role": "user", "content": "Project: %s\nKind: %s\nIdea: %s" % (name, kind, idea)}],
                          system=system, model=model, max_tokens=max_tokens, json_schema=schema, timeout=100)
    structured = out["structured"]
    files = safe_ai_files(structured["files"])
    missing = [r for r in required if r not in files]
    if missing:
        raise GenerationError("AI generation missing required files: " + ", ".join(missing))
    if "requirements.json" not in files:
        files["requirements.json"] = json.dumps({"name": name, "idea": idea, "kind": kind}, indent=2)
    return {"files": files, "summary": str(structured.get("summary") or "")[:500], "provenance": out}
