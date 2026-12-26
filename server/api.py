"""Versioned JSON API — transport-free core (POL-WP-004).

``Api.handle(method, path, body, token)`` returns ``(status, payload_dict)`` and
never touches a socket, so every rule (auth, validation, tenant isolation,
error shape) is unit-testable without binding a port. ``run.py`` puts it
behind a threaded HTTP server for self-hosting.

Routes (v1):
  GET  /api/v1/health
  POST /api/v1/auth/register   {email, password, tenant_name}
  POST /api/v1/auth/login      {email, password}
  POST /api/v1/auth/logout     (bearer)
  GET  /api/v1/me              (bearer)
  GET  /api/v1/companies       (bearer)        POST /api/v1/companies {name}
  GET  /api/v1/tasks           (bearer)        POST /api/v1/tasks {title, company_id?}

Every query is scoped to the tenant of the authenticated user; another
tenant's row is indistinguishable from a missing row (404).
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

from . import auth
from . import db

API_PREFIX = "/api/v1"


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def err(status: int, code: str, message: str):
    return status, {"error": {"code": code, "message": message}}


class Api:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ---------- helpers ----------
    def _authed(self, token):
        row = auth.resolve_session(self.conn, token)
        if row is None:
            return None
        return {"user_id": row["user_id"], "email": row["email"], "role": row["role"], "tenant_id": row["tenant_id"]}

    @staticmethod
    def _json_body(body):
        if body is None:
            return {}
        if isinstance(body, (bytes, bytearray)):
            try:
                body = json.loads(body.decode("utf-8") or "{}")
            except Exception:
                return None
        return body if isinstance(body, dict) else None

    # ---------- dispatch ----------
    def handle(self, method: str, path: str, body=None, token: str | None = None):
        method = (method or "GET").upper()
        path = (path or "/").split("?", 1)[0]
        if not path.startswith(API_PREFIX):
            return err(404, "not_found", "Unknown route")
        route = path[len(API_PREFIX):] or "/"
        data = self._json_body(body)
        if data is None:
            return err(400, "bad_request", "Body must be a JSON object")

        if route == "/health" and method == "GET":
            return 200, {"ok": True, "service": "polsia-backend", "api": "v1",
                         "schema_version": db.schema_version(self.conn), "time": _now()}

        if route == "/auth/register" and method == "POST":
            return self._register(data)
        if route == "/auth/login" and method == "POST":
            return self._login(data)
        if route == "/auth/logout" and method == "POST":
            if not token:
                return err(401, "unauthorized", "Bearer token required")
            auth.revoke_session(self.conn, token)
            return 204, None

        # ---- everything below needs a session ----
        if route in ("/me", "/companies", "/tasks", "/tasks/"):
            if not token:
                return err(401, "unauthorized", "Bearer token required")
            user = self._authed(token)
            if user is None:
                return err(401, "unauthorized", "Session expired or invalid")
        else:
            return err(404, "not_found", "Unknown route")

        if route == "/me" and method == "GET":
            return 200, {"data": {"id": user["user_id"], "email": user["email"], "role": user["role"],
                                   "tenant_id": user["tenant_id"]}}

        if route == "/companies":
            if method == "GET":
                rows = self.conn.execute(
                    "SELECT id, name, created_at FROM companies WHERE tenant_id = ? ORDER BY created_at, id",
                    (user["tenant_id"],)).fetchall()
                return 200, {"data": [dict(r) for r in rows]}
            if method == "POST":
                name = str(data.get("name", "")).strip()
                if not name or len(name) > 120:
                    return err(422, "invalid_name", "name is required (1-120 characters)")
                cid = auth.new_id("co")
                self.conn.execute("INSERT INTO companies (id, tenant_id, name, created_at) VALUES (?, ?, ?, ?)",
                                  (cid, user["tenant_id"], name, _now()))
                self.conn.commit()
                return 201, {"data": {"id": cid, "name": name}}
            return err(405, "method_not_allowed", "Use GET or POST")

        if route == "/tasks":
            if method == "GET":
                rows = self.conn.execute(
                    "SELECT id, company_id, title, status, created_at FROM tasks WHERE tenant_id = ? "
                    "ORDER BY created_at, id", (user["tenant_id"],)).fetchall()
                return 200, {"data": [dict(r) for r in rows]}
            if method == "POST":
                title = str(data.get("title", "")).strip()
                if not title or len(title) > 200:
                    return err(422, "invalid_title", "title is required (1-200 characters)")
                company_id = data.get("company_id")
                if company_id is not None:
                    owned = self.conn.execute(
                        "SELECT 1 FROM companies WHERE id = ? AND tenant_id = ?",
                        (str(company_id), user["tenant_id"])).fetchone()
                    if owned is None:
                        return err(422, "unknown_company", "company_id does not belong to this tenant")
                tid = auth.new_id("tk")
                self.conn.execute(
                    "INSERT INTO tasks (id, tenant_id, company_id, title, status, created_at) VALUES (?, ?, ?, ?, 'todo', ?)",
                    (tid, user["tenant_id"], company_id, title, _now()))
                self.conn.commit()
                return 201, {"data": {"id": tid, "title": title, "status": "todo", "company_id": company_id}}
            return err(405, "method_not_allowed", "Use GET or POST")

        return err(404, "not_found", "Unknown route")

    # ---------- auth ----------
    def _register(self, data):
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        tenant_name = str(data.get("tenant_name", "")).strip() or (email.split("@")[0] + "'s workspace")
        if not auth.valid_email(email):
            return err(422, "invalid_email", "A valid email address is required")
        if len(password) < auth.MIN_PASSWORD:
            return err(422, "weak_password", "Password must be at least %d characters" % auth.MIN_PASSWORD)
        if len(tenant_name) > 120:
            return err(422, "invalid_tenant", "tenant_name is too long")
        exists = self.conn.execute("SELECT 1 FROM users WHERE email = ?", (email,)).fetchone()
        if exists:
            return err(409, "email_taken", "An account with that email already exists")
        tenant_id = auth.new_id("tn")
        user_id = auth.new_id("us")
        now = _now()
        self.conn.execute("INSERT INTO tenants (id, name, created_at) VALUES (?, ?, ?)", (tenant_id, tenant_name, now))
        self.conn.execute(
            "INSERT INTO users (id, tenant_id, email, password_hash, role, created_at) VALUES (?, ?, ?, ?, 'owner', ?)",
            (user_id, tenant_id, email, auth.hash_password(password), now))
        self.conn.commit()
        token = auth.new_session(self.conn, user_id)
        return 201, {"data": {"token": token, "user": {"id": user_id, "email": email, "role": "owner", "tenant_id": tenant_id}}}

    def _login(self, data):
        email = str(data.get("email", "")).strip().lower()
        password = str(data.get("password", ""))
        row = self.conn.execute("SELECT id, tenant_id, password_hash, role FROM users WHERE email = ?", (email,)).fetchone()
        if row is None or not auth.verify_password(password, row["password_hash"]):
            return err(401, "invalid_credentials", "Email or password is incorrect")
        token = auth.new_session(self.conn, row["id"])
        return 200, {"data": {"token": token, "user": {"id": row["id"], "email": email, "role": row["role"], "tenant_id": row["tenant_id"]}}}
