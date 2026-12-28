"""Stage 109A.2: migration coordination invariant (permanent collision guard)."""
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server import db, migration_guard as mg


def _write(directory, name, text="-- test\nCREATE TABLE IF NOT EXISTS t_%s (id INTEGER);\n"):
    Path(directory, name).write_text(text % name.replace(".", "_"), encoding="utf-8")


class MigrationGuardTests(unittest.TestCase):
    def test_repository_migrations_satisfy_invariant(self):
        report = mg.scan(db.MIGRATIONS_DIR)
        self.assertTrue(report["ok"], report["issues"])
        self.assertEqual(report["duplicates"], [])
        self.assertEqual(report["missing_versions"], [])
        self.assertFalse(report["out_of_order"])
        self.assertEqual(report["unique_versions"], report["count"])
        self.assertEqual(report["max_version"], report["count"])  # contiguous 1..N
        self.assertGreaterEqual(report["max_version"], 34)

    def test_duplicate_version_detected(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "001_init.sql")
            _write(td, "001_capital.sql")
            report = mg.scan(td)
            self.assertFalse(report["ok"])
            self.assertEqual(len(report["duplicates"]), 1)
            self.assertEqual(report["duplicates"][0]["files"], ["001_capital.sql", "001_init.sql"])
            with self.assertRaises(mg.MigrationGuardError):
                mg.assert_valid(td)

    def test_missing_version_gap_detected(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "001_a.sql")
            _write(td, "003_c.sql")
            report = mg.scan(td)
            self.assertFalse(report["ok"])
            self.assertEqual(report["missing_versions"], [2])

    def test_invalid_filename_flagged(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "001_a.sql")
            Path(td, "misc.sql").write_text("select 1;", encoding="utf-8")
            report = mg.scan(td)
            self.assertFalse(report["ok"])
            self.assertTrue(any(i["code"] == "invalid_filename" for i in report["issues"]))

    def test_checksum_manifest_detects_post_publication_edit(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "001_a.sql")
            _write(td, "002_b.sql")
            manifest = mg.checksum_manifest(td)
            self.assertTrue(mg.compare_checksums(manifest, td)["ok"])
            Path(td, "001_a.sql").write_text("-- edited\n", encoding="utf-8")
            diff = mg.compare_checksums(manifest, td)
            self.assertFalse(diff["ok"])
            self.assertEqual(diff["changed"][0]["file"], "001_a.sql")

    def test_database_migrate_refuses_duplicate_version_before_applying(self):
        with tempfile.TemporaryDirectory() as td:
            _write(td, "001_a.sql")
            _write(td, "001_b.sql")
            database = db.Database(os.path.join(td, "dup.db"))
            with mock.patch.object(db, "MIGRATIONS_DIR", Path(td)):
                with self.assertRaises(db.MigrationError):
                    database.migrate()
            conn = sqlite3.connect(os.path.join(td, "dup.db"))
            try:
                applied = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='schema_migrations'").fetchone()[0]
                # no migration body may have been applied when the invariant fails
                table_count = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name LIKE 't_%'").fetchone()[0]
                self.assertEqual(table_count, 0)
                _ = applied
            finally:
                conn.close()
            database.close()


if __name__ == "__main__":
    unittest.main()
