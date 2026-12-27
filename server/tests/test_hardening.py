"""Regression tests for review findings POL-F016…POL-F024. Offline."""
from __future__ import annotations

import email.message
import os
import socket
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod  # noqa: E402
from server import db, run as run_mod  # noqa: E402


class TestMigrationParsingAndLegacy(unittest.TestCase):
    def test_split_statements_handles_triggers_and_strings(self):
        sql = """
        CREATE TABLE a (id INTEGER PRIMARY KEY, note TEXT);
        -- a comment with ; inside
        INSERT INTO a (id, note) VALUES (1, 'semi;colon inside string');
        CREATE TRIGGER trg AFTER INSERT ON a BEGIN
          UPDATE a SET note = note || ';ok' WHERE id = NEW.id;
        END;
        """
        stmts = db.split_statements(sql)
        self.assertEqual(len(stmts), 3, stmts)
        conn = db.connect(":memory:")
        for s in stmts:
            conn.execute(s)
        conn.execute("INSERT INTO a (id, note) VALUES (2, 'x')")
        self.assertEqual(conn.execute("SELECT note FROM a WHERE id = 2").fetchone()[0], "x;ok")
        conn.close()

    def test_migration_with_trigger_applies(self):
        with tempfile.TemporaryDirectory() as td:
            Path(td, "001_trigger.sql").write_text(
                "CREATE TABLE t (id INTEGER PRIMARY KEY, v TEXT);\n"
                "CREATE TRIGGER t_ai AFTER INSERT ON t BEGIN UPDATE t SET v = 'set' WHERE id = NEW.id; END;\n")
            with mock.patch.object(db, "MIGRATIONS_DIR", Path(td)):
                d = db.Database(os.path.join(td, "x.db"))
                self.assertEqual(d.migrate(), [1])
                conn = d.connect()
                conn.execute("INSERT INTO t (id, v) VALUES (1, NULL)")
                self.assertEqual(conn.execute("SELECT v FROM t").fetchone()[0], "set")
                conn.close()

    def test_legacy_row_without_checksum_is_backfilled(self):
        with tempfile.TemporaryDirectory() as td:
            d = db.Database(os.path.join(td, "x.db"))
            d.migrate()
            conn = d.connect()
            conn.execute("UPDATE schema_migrations SET checksum = NULL"); conn.commit(); conn.close()
            self.assertEqual(d.migrate(), [])  # nothing re-applied
            conn = d.connect()
            checksum = conn.execute("SELECT checksum FROM schema_migrations WHERE version = 1").fetchone()[0]
            conn.close()
            self.assertEqual(len(checksum), 64)


class TestConcurrentMigration(unittest.TestCase):
    def test_two_processes_do_not_apply_the_same_migration(self):
        with tempfile.TemporaryDirectory() as td:
            path = os.path.join(td, "x.db")
            results, errors = [], []
            barrier = threading.Barrier(2)

            def worker():
                try:
                    barrier.wait()
                    results.append(db.Database(path).migrate())
                except Exception as exc:  # pragma: no cover
                    errors.append(exc)

            threads = [threading.Thread(target=worker) for _ in range(2)]
            [t.start() for t in threads]
            [t.join() for t in threads]
            self.assertEqual(errors, [])
            self.assertEqual(sorted(sum(results, [])), [1, 2, 3, 4, 5, 6, 7, 8, 9])  # every migration applied exactly once


class TestMemoryDatabase(unittest.TestCase):
    def test_memory_database_persists_between_requests(self):
        database = db.Database(":memory:")
        database.migrate()
        api = api_mod.Api(database, auth_limit=100)
        st, p = api.handle("POST", "/api/v1/auth/register",
                           {"email": "m@example.com", "password": "correct horse battery"})
        self.assertEqual(st, 201, p)
        token = p["data"]["token"]
        st, p = api.handle("GET", "/api/v1/me", token=token)
        self.assertEqual(st, 200)
        self.assertEqual(p["data"]["email"], "m@example.com")


class TestBackup(unittest.TestCase):
    def _db(self, td):
        d = db.Database(os.path.join(td, "live.db"))
        d.migrate()
        return d

    def test_backup_refuses_live_file_and_bad_dir(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._db(td)
            with self.assertRaises(db.DatabaseError):
                d.backup(os.path.join(td, "live.db"))
            with self.assertRaises(db.DatabaseError):
                d.backup(os.path.join(td, "no-such-dir", "b.db"))

    def test_backup_is_atomic_verified_and_restorable(self):
        with tempfile.TemporaryDirectory() as td:
            d = self._db(td)
            dest = os.path.join(td, "backups", "b.db")
            os.makedirs(os.path.dirname(dest))
            # an existing destination is replaced atomically, no temp files left
            open(dest, "wb").write(b"old junk")
            out = d.backup(dest)
            self.assertEqual(out, os.path.abspath(dest))
            self.assertEqual(sorted(os.listdir(os.path.dirname(dest))), ["b.db"])
            info = db.Database.verify_backup(dest)
            self.assertTrue(info["ok"])
            self.assertEqual(info["schema_version"], 9)
            # restore = open the backup as a database and use it
            restored = api_mod.Api(db.Database(dest), auth_limit=10)
            st, _ = restored.handle("POST", "/api/v1/auth/register",
                                    {"email": "r@example.com", "password": "correct horse battery"})
            self.assertEqual(st, 201)


class TestHealthAndReadiness(unittest.TestCase):
    def test_liveness_vs_readiness(self):
        d = db.Database(":memory:")
        d.migrate()
        api = api_mod.Api(d, auth_limit=10)
        st, p = api.handle("GET", "/api/v1/health")
        self.assertEqual(st, 200)
        self.assertNotIn("schema_version", p)  # liveness makes no schema claim
        st, p = api.handle("GET", "/api/v1/ready")
        self.assertEqual(st, 200)
        self.assertTrue(p["ok"])
        self.assertEqual(p["readiness"]["schema_version"], 9)

        # break the schema: readiness must fail, liveness still passes
        conn = d.connect(); conn.execute("DROP TABLE companies"); conn.commit(); conn.close()
        st, p = api.handle("GET", "/api/v1/ready")
        self.assertEqual(st, 503)
        self.assertIn("companies", p["readiness"]["missing_tables"])
        st, _p = api.handle("GET", "/api/v1/health")
        self.assertEqual(st, 200)

    def test_readiness_fails_when_schema_is_behind(self):
        with tempfile.TemporaryDirectory() as td:
            d = db.Database(os.path.join(td, "x.db"))
            # no migration applied yet → expected 1, have 0
            r = d.readiness()
            self.assertFalse(r["ok"])
            self.assertLess(r["schema_version"], r["expected_schema_version"])


class TestHttpFraming(unittest.TestCase):
    def _headers(self, **kv):
        m = email.message.Message()
        for k, v in kv.items():
            m[k.replace("_", "-")] = v
        return m

    def test_transfer_encoding_is_rejected(self):
        st, msg, _ = run_mod.validate_framing(self._headers(Transfer_Encoding="chunked"))
        self.assertEqual(st, 400)
        self.assertIn("Transfer-Encoding", msg)

    def test_duplicate_content_length_is_rejected(self):
        m = email.message.Message()
        m["Content-Length"] = "5"
        m["Content-Length"] = "7"
        st, msg, _ = run_mod.validate_framing(m)
        self.assertEqual(st, 400)
        self.assertIn("Duplicate", msg)

    def test_malformed_and_oversized_lengths(self):
        st, _, _ = run_mod.validate_framing(self._headers(Content_Length="-5"))
        self.assertEqual(st, 400)
        st, _, _ = run_mod.validate_framing(self._headers(Content_Length=str(run_mod.MAX_BODY + 1)))
        self.assertEqual(st, 413)
        st, _, length = run_mod.validate_framing(self._headers(Content_Length="12"))
        self.assertIsNone(st)
        self.assertEqual(length, 12)


class TestBoundedServer(unittest.TestCase):
    def test_request_is_refused_before_a_thread_is_started_when_full(self):
        srv = run_mod.BoundedThreadingHTTPServer(("127.0.0.1", 0), run_mod.Handler, max_threads=1)
        try:
            a, b = socket.socketpair()
            a.settimeout(2); b.settimeout(2)
            self.assertTrue(srv._slots.acquire(blocking=False))  # simulate one busy slot
            try:
                srv.process_request(a, ("127.0.0.1", 0))            # no thread must be created
                data = b.recv(4096)
                self.assertTrue(data.startswith(b"HTTP/1.1 503"), data[:40])
                self.assertIn(b'"busy"', data)
            finally:
                srv._slots.release()
            a.close(); b.close()
            self.assertEqual(srv.max_threads, 1)
        finally:
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
