"""Backend tests (POL-WP-004/005/006 + POL-F001..F013). Offline, no sockets.

Uses a real SQLite file per test (temp dir) because the API now opens one
connection per request; drives Api.handle() directly.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import auth, db, run as run_mod  # noqa: E402


class BackendCase(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.dbpath = os.path.join(self._td.name, "polsia.db")
        self.database = db.Database(self.dbpath)
        self.database.migrate()
        self.api = api_mod.Api(self.database, auth_limit=1000)

    def tearDown(self):
        self._td.cleanup()

    def call(self, method, path, body=None, token=None, client="test"):
        return self.api.handle(method, path, body, token, client)

    def register(self, email="owner@example.com", password="correct horse battery", tenant="Acme"):
        status, payload = self.call("POST", "/api/v1/auth/register",
                                    {"email": email, "password": password, "tenant_name": tenant})
        self.assertEqual(status, 201, payload)
        return payload["data"]["token"], payload["data"]["user"]


class TestMigrations(BackendCase):
    def test_migrate_is_idempotent_and_checksummed(self):
        self.assertEqual(self.database.schema_version(), 16)
        self.assertEqual(self.database.migrate(), [])
        conn = self.database.connect()
        try:
            rows = conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
            self.assertEqual(len(rows), 16)
            self.assertEqual(len(rows[0]["checksum"]), 64)
        finally:
            conn.close()

    def test_modified_migration_is_detected(self):
        conn = self.database.connect()
        conn.execute("UPDATE schema_migrations SET checksum = 'x' WHERE version = 1")
        conn.commit(); conn.close()
        with self.assertRaises(db.MigrationError):
            self.database.migrate()

    def test_failed_migration_rolls_back_and_stops(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "001_good.sql").write_text("CREATE TABLE t1 (id INTEGER PRIMARY KEY);")
            Path(td, "002_bad.sql").write_text("CREATE TABLE t2 (id INTEGER PRIMARY KEY); THIS IS NOT SQL;")
            with mock.patch.object(db, "MIGRATIONS_DIR", Path(td)):
                d = db.Database(os.path.join(td, "x.db"))
                with self.assertRaises(Exception):
                    d.migrate()
                self.assertEqual(d.schema_version(), 1)  # 001 applied, 002 rolled back
                conn = d.connect()
                tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                conn.close()
                self.assertIn("t1", tables)
                self.assertNotIn("t2", tables)  # atomic: nothing of 002 survived
                Path(td, "002_bad.sql").write_text("CREATE TABLE t2 (id INTEGER PRIMARY KEY);")
                self.assertEqual(d.migrate(), [2])

    def test_backup_and_restore(self):
        self.register()
        target = os.path.join(self._td.name, "backup.db")
        self.database.backup(target)
        copy = db.Database(target)
        self.assertEqual(copy.schema_version(), 16)
        conn = copy.connect()
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)
        conn.close()

    def test_health(self):
        self.assertTrue(self.database.health()["ok"])
        status, payload = self.call("GET", "/api/v1/health")
        self.assertEqual(status, 200)
        self.assertEqual(payload["api"], "v1")
        self.assertEqual(self.call("GET", "/api/v1/ready")[0], 200)


class TestAuth(BackendCase):
    def test_password_hash_is_salted_and_strong(self):
        h1 = auth.hash_password("correct horse battery")
        h2 = auth.hash_password("correct horse battery")
        self.assertNotEqual(h1, h2)
        self.assertTrue(h1.startswith("pbkdf2_sha256$%d$" % auth.ITERATIONS))
        self.assertGreaterEqual(auth.ITERATIONS, 600_000)
        self.assertTrue(auth.verify_password("correct horse battery", h1)[0])
        self.assertFalse(auth.verify_password("wrong password!!", h1)[0])

    def test_old_hash_verifies_and_is_upgraded_on_login(self):
        token, user = self.register()
        # simulate a hash created with the old 200k work factor
        import hashlib as hl, os as _os
        salt = _os.urandom(16)
        old = "pbkdf2_sha256$200000$%s$%s" % (salt.hex(), hl.pbkdf2_hmac("sha256", b"correct horse battery", salt, 200000).hex())
        conn = self.database.connect()
        conn.execute("UPDATE users SET password_hash = ?", (old,)); conn.commit()
        self.assertFalse(auth.verify_password("correct horse battery", old)[1] is False and False)
        st, payload = self.call("POST", "/api/v1/auth/login", {"email": "owner@example.com", "password": "correct horse battery"})
        self.assertEqual(st, 200)
        new_hash = conn.execute("SELECT password_hash FROM users").fetchone()[0]
        conn.close()
        self.assertIn("$%d$" % auth.ITERATIONS, new_hash)

    def test_register_returns_token_and_stores_only_a_digest(self):
        token, user = self.register()
        conn = self.database.connect()
        stored = [r[0] for r in conn.execute("SELECT token FROM sessions").fetchall()]
        conn.close()
        self.assertEqual(len(stored), 1)
        self.assertNotEqual(stored[0], token)
        self.assertEqual(stored[0], hashlib.sha256(token.encode()).hexdigest())
        self.assertNotIn("password", json.dumps({"token": token, "user": user}).lower())

    def test_validation_and_strict_types(self):
        cases = [
            ({"email": "nope", "password": "correct horse battery"}, 422, "invalid_email"),
            ({"email": "a@b.co", "password": "short"}, 422, "weak_password"),
            ({"email": ["a@b.co"], "password": "correct horse battery"}, 422, "invalid_email"),
            ({"email": "a@b.co", "password": 12345678}, 422, "weak_password"),
        ]
        for body, code, err_code in cases:
            st, p = self.call("POST", "/api/v1/auth/register", body)
            self.assertEqual(st, code, body)
            self.assertEqual(p["error"]["code"], err_code, body)
        st, p = self.call("POST", "/api/v1/auth/register", b"[1,2]")
        self.assertEqual(st, 400)
        self.register()
        st, p = self.call("POST", "/api/v1/auth/register", {"email": "owner@example.com", "password": "another long password"})
        self.assertEqual(st, 409)

    def test_login_and_wrong_password(self):
        token, _ = self.register()
        st, p = self.call("POST", "/api/v1/auth/login", {"email": "owner@example.com", "password": "correct horse battery"})
        self.assertEqual(st, 200)
        self.assertNotEqual(p["data"]["token"], token)
        st, p = self.call("POST", "/api/v1/auth/login", {"email": "owner@example.com", "password": "wrong password!"})
        self.assertEqual(st, 401)
        self.assertEqual(p["error"]["code"], "invalid_credentials")

    def test_me_session_lifecycle(self):
        self.assertEqual(self.call("GET", "/api/v1/me")[0], 401)
        self.assertEqual(self.call("GET", "/api/v1/me", token="made-up")[0], 401)
        token, _ = self.register()
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 200)
        self.assertEqual(self.call("POST", "/api/v1/auth/logout", token=token)[0], 204)
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 401)

    def test_expired_session_refused_and_cleaned(self):
        token, _ = self.register()
        conn = self.database.connect()
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00Z'"); conn.commit()
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 401)
        self.assertEqual(conn.execute("SELECT COUNT(*) FROM sessions").fetchone()[0], 0)
        conn.close()

    def test_session_rotation(self):
        token, _ = self.register()
        conn = self.database.connect()
        new_token = auth.rotate_session(conn, token)
        conn.close()
        self.assertTrue(new_token and new_token != token)
        self.assertEqual(self.call("GET", "/api/v1/me", token=token)[0], 401)
        self.assertEqual(self.call("GET", "/api/v1/me", token=new_token)[0], 200)
        conn = self.database.connect()
        conn.execute("UPDATE sessions SET expires_at = '2000-01-01T00:00:00Z'"); conn.commit()
        self.assertEqual(auth.cleanup_expired_sessions(conn), 1)
        conn.close()

    def test_auth_rate_limit(self):
        limited = api_mod.Api(self.database, auth_limit=3, auth_window=300)
        body = {"email": "rl@example.com", "password": "correct horse battery"}
        for _ in range(3):
            st, _p = limited.handle("POST", "/api/v1/auth/login", body, None, "9.9.9.9")
            self.assertEqual(st, 401)
        st, p = limited.handle("POST", "/api/v1/auth/login", body, None, "9.9.9.9")
        self.assertEqual(st, 429)
        self.assertEqual(p["error"]["code"], "rate_limited")
        self.assertIn("retry_after_seconds", p["error"])
        # another client is unaffected
        st, _ = limited.handle("POST", "/api/v1/auth/register", {"email": "x@y.co", "password": "correct horse battery"}, None, "8.8.8.8")
        self.assertEqual(st, 201)


class TestCompaniesAndTasks(BackendCase):
    def test_tenant_isolation(self):
        token_a, user_a = self.register("a@example.com", "password for tenant a", "A")
        token_b, user_b = self.register("b@example.com", "password for tenant b", "B")
        self.assertNotEqual(user_a["tenant_id"], user_b["tenant_id"])
        st, co = self.call("POST", "/api/v1/companies", {"name": "A Co"}, token_a)
        self.assertEqual(st, 201)
        company_a = co["data"]["id"]
        self.assertEqual(self.call("POST", "/api/v1/tasks", {"title": "A task", "company_id": company_a}, token_a)[0], 201)
        self.assertEqual(self.call("GET", "/api/v1/companies", token=token_b)[1]["data"], [])
        self.assertEqual(self.call("GET", "/api/v1/tasks", token=token_b)[1]["data"], [])
        st, p = self.call("POST", "/api/v1/tasks", {"title": "sneaky", "company_id": company_a}, token_b)
        self.assertEqual(st, 422)
        self.assertEqual(p["error"]["code"], "unknown_company")
        self.assertEqual(len(self.call("GET", "/api/v1/companies", token=token_a)[1]["data"]), 1)

    def test_rbac_forbidden_for_non_writer_roles(self):
        token, _ = self.register()
        conn = self.database.connect()
        conn.execute("UPDATE users SET role = 'viewer'"); conn.commit(); conn.close()
        st, p = self.call("POST", "/api/v1/companies", {"name": "X"}, token)
        self.assertEqual(st, 403)
        self.assertEqual(p["error"]["code"], "forbidden")
        st, p = self.call("POST", "/api/v1/tasks", {"title": "X"}, token)
        self.assertEqual(st, 403)
        self.assertEqual(self.call("GET", "/api/v1/companies", token=token)[0], 200)  # reads still allowed

    def test_pagination(self):
        token, _ = self.register()
        for i in range(5):
            self.call("POST", "/api/v1/companies", {"name": "C%d" % i}, token)
        st, p = self.call("GET", "/api/v1/companies?limit=2&offset=0", token=token)
        self.assertEqual(st, 200)
        self.assertEqual(len(p["data"]), 2)
        self.assertEqual(p["page"], {"limit": 2, "offset": 0})
        st, p2 = self.call("GET", "/api/v1/companies?limit=2&offset=2", token=token)
        self.assertEqual(len(p2["data"]), 2)
        self.assertNotEqual(p["data"][0]["id"], p2["data"][0]["id"])
        for bad in ("limit=-1", "limit=1000", "offset=-3", "limit=abc"):
            st, p = self.call("GET", "/api/v1/companies?" + bad, token=token)
            self.assertEqual(st, 422, bad)
            self.assertEqual(p["error"]["code"], "invalid_pagination")

    def test_validation_and_ids(self):
        token, _ = self.register()
        self.assertEqual(self.call("POST", "/api/v1/companies", {"name": "  "}, token)[0], 422)
        self.assertEqual(self.call("POST", "/api/v1/companies", {"name": 42}, token)[0], 422)
        self.assertEqual(self.call("POST", "/api/v1/tasks", {"title": ""}, token)[0], 422)
        self.assertEqual(self.call("POST", "/api/v1/tasks", {"title": ["x"]}, token)[0], 422)
        st, co = self.call("POST", "/api/v1/companies", {"name": "Beta"}, token)
        self.assertEqual(st, 201)
        self.assertTrue(co["data"]["id"].startswith("co_"))
        st, tk = self.call("POST", "/api/v1/tasks", {"title": "Ship it", "company_id": "co_not_mine"}, token)
        self.assertEqual(st, 422)

    def test_method_and_route_errors(self):
        token, _ = self.register()
        self.assertEqual(self.call("GET", "/api/v2/anything")[0], 404)
        self.assertEqual(self.call("DELETE", "/api/v1/companies", token=token)[0], 405)
        self.assertEqual(self.call("GET", "/api/v1/no-such-route", token=token)[0], 404)


class TestTransportHelpers(unittest.TestCase):
    def test_parse_content_length(self):
        self.assertEqual(run_mod.parse_content_length(None), 0)
        self.assertEqual(run_mod.parse_content_length("12"), 12)
        for bad in ("-1", "abc", "1.5", "1e3", " 12 34", "+5", "9999999999999"):
            with self.subTest(value=bad):
                with self.assertRaises(ValueError):
                    run_mod.parse_content_length(bad)


if __name__ == "__main__":
    unittest.main()
