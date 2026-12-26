"""Backend tests (POL-WP-004/005/006). Offline, no sockets.

Drives Api.handle() directly against an in-memory SQLite database created by
the real migrations: migrations, registration/login, sessions, validation,
tenant isolation and error shapes.
"""
from __future__ import annotations

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import auth, db  # noqa: E402


class BackendCase(unittest.TestCase):
    def setUp(self):
        self.conn = db.connect(":memory:")
        db.migrate(self.conn)
        self.api = api_mod.Api(self.conn)

    def tearDown(self):
        self.conn.close()

    def call(self, method, path, body=None, token=None):
        return self.api.handle(method, path, body, token)

    def register(self, email="owner@example.com", password="correct horse battery", tenant="Acme"):
        status, payload = self.call("POST", "/api/v1/auth/register",
                                    {"email": email, "password": password, "tenant_name": tenant})
        self.assertEqual(status, 201, payload)
        return payload["data"]["token"], payload["data"]["user"]


class TestMigrations(BackendCase):
    def test_migrate_is_idempotent_and_records_version(self):
        self.assertEqual(db.schema_version(self.conn), 1)
        self.assertEqual(db.migrate(self.conn), [])  # nothing left to apply
        self.assertEqual(db.schema_version(self.conn), 1)

    def test_expected_tables_exist(self):
        names = {r[0] for r in self.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for t in ("tenants", "users", "sessions", "companies", "tasks", "schema_migrations"):
            self.assertIn(t, names)


class TestAuth(BackendCase):
    def test_health(self):
        status, payload = self.call("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["api"], "v1")
        self.assertEqual(payload["schema_version"], 1)

    def test_register_returns_token_and_never_the_password(self):
        status, payload = self.call("POST", "/api/v1/auth/register",
                                    {"email": "Owner@Example.com", "password": "correct horse battery", "tenant_name": "Acme"})
        self.assertEqual(status, 201)
        data = payload["data"]
        self.assertTrue(data["token"])
        self.assertEqual(data["user"]["email"], "owner@example.com")
        self.assertEqual(data["user"]["role"], "owner")
        self.assertNotIn("password", str(payload).lower())
        stored = self.conn.execute("SELECT password_hash FROM users").fetchone()[0]
        self.assertTrue(stored.startswith("pbkdf2_sha256$"))
        self.assertNotIn("correct horse", stored)

    def test_validation(self):
        bad_email, p = self.call("POST", "/api/v1/auth/register", {"email": "nope", "password": "correct horse battery"})
        self.assertEqual(bad_email, 422)
        self.assertEqual(p["error"]["code"], "invalid_email")
        weak, p = self.call("POST", "/api/v1/auth/register", {"email": "a@b.co", "password": "short"})
        self.assertEqual(weak, 422)
        self.assertEqual(p["error"]["code"], "weak_password")
        not_json, p = self.call("POST", "/api/v1/auth/register", b"[1,2]")
        self.assertEqual(not_json, 400)

    def test_duplicate_email_is_409(self):
        self.register()
        status, payload = self.call("POST", "/api/v1/auth/register",
                                    {"email": "owner@example.com", "password": "another long password"})
        self.assertEqual(status, 409)
        self.assertEqual(payload["error"]["code"], "email_taken")

    def test_login_and_wrong_password(self):
        token, user = self.register()
        ok, payload = self.call("POST", "/api/v1/auth/login", {"email": "owner@example.com", "password": "correct horse battery"})
        self.assertEqual(ok, 200)
        self.assertTrue(payload["data"]["token"])
        self.assertNotEqual(payload["data"]["token"], token)  # a new session each login
        bad, payload = self.call("POST", "/api/v1/auth/login", {"email": "owner@example.com", "password": "wrong password!"})
        self.assertEqual(bad, 401)
        self.assertEqual(payload["error"]["code"], "invalid_credentials")

    def test_me_requires_a_valid_token(self):
        self.assertEqual(self.call("GET", "/api/v1/me")[0], 401)
        self.assertEqual(self.call("GET", "/api/v1/me", token="made-up")[0], 401)
        token, user = self.register()
        status, payload = self.call("GET", "/api/v1/me", token=token)
        self.assertEqual(status, 200)
        self.assertEqual(payload["data"]["email"], "owner@example.com")

    def test_logout_revokes_the_session(self):
        token, _ = self.register()
        self.assertEqual(self.call("POST", "/api/v1/auth/logout", token=token)[0], 204)
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 401)

    def test_expired_session_is_refused(self):
        token, _ = self.register()
        self.conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00Z' WHERE token = ?", (token,))
        self.conn.commit()
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 401)
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)

    def test_password_hash_verify(self):
        h = auth.hash_password("correct horse battery")
        self.assertTrue(auth.verify_password("correct horse battery", h))
        self.assertFalse(auth.verify_password("Correct horse battery", h))
        self.assertFalse(auth.verify_password("correct horse battery", "garbage"))


class TestCompaniesAndTasks(BackendCase):
    def test_tenant_isolation(self):
        token_a, user_a = self.register("a@example.com", "password for tenant a", "A")
        token_b, user_b = self.register("b@example.com", "password for tenant b", "B")
        self.assertNotEqual(user_a["tenant_id"], user_b["tenant_id"])

        st, co = self.call("POST", "/api/v1/companies", {"name": "A Co"}, token_a)
        self.assertEqual(st, 201)
        company_a = co["data"]["id"]
        st, task = self.call("POST", "/api/v1/tasks", {"title": "A task", "company_id": company_a}, token_a)
        self.assertEqual(st, 201)

        # tenant B sees nothing of tenant A
        st, listing = self.call("GET", "/api/v1/companies", token=token_b)
        self.assertEqual(st, 200)
        self.assertEqual(listing["data"], [])
        st, listing = self.call("GET", "/api/v1/tasks", token=token_b)
        self.assertEqual(listing["data"], [])
        # tenant B cannot attach a task to tenant A's company
        st, p = self.call("POST", "/api/v1/tasks", {"title": "sneaky", "company_id": company_a}, token_b)
        self.assertEqual(st, 422)
        self.assertEqual(p["error"]["code"], "unknown_company")
        # tenant A still sees its own rows
        self.assertEqual(len(self.call("GET", "/api/v1/companies", token=token_a)[1]["data"]), 1)
        self.assertEqual(len(self.call("GET", "/api/v1/tasks", token=token_a)[1]["data"]), 1)

    def test_validation_and_ids(self):
        token, _ = self.register()
        self.assertEqual(self.call("POST", "/api/v1/companies", {"name": "  "}, token)[0], 422)
        self.assertEqual(self.call("POST", "/api/v1/tasks", {"title": ""}, token)[0], 422)
        st, co = self.call("POST", "/api/v1/companies", {"name": "Beta"}, token)
        self.assertEqual(st, 201)
        self.assertTrue(co["data"]["id"].startswith("co_"))
        st, tk = self.call("POST", "/api/v1/tasks", {"title": "Ship it"}, token)
        self.assertEqual(st, 201)
        self.assertEqual(tk["data"]["status"], "todo")
        self.assertTrue(tk["data"]["id"].startswith("tk_"))

    def test_method_and_route_errors(self):
        token, _ = self.register()
        self.assertEqual(self.call("GET", "/api/v2/anything")[0], 404)
        self.assertEqual(self.call("DELETE", "/api/v1/companies", token=token)[0], 405)
        self.assertEqual(self.call("GET", "/api/v1/no-such-route", token=token)[0], 404)
        body = self.call("GET", "/api/v1/companies?x=1", token=token)
        self.assertEqual(body[0], 200)


if __name__ == "__main__":
    unittest.main()
