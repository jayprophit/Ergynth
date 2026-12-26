"""Database layer for the Polsia backend (POL-WP-005, POL-F001/004/005).

Standard library only. SQLite is the default engine; heavy use goes through a
``Database`` object that opens **one connection per request/operation** (never a
shared connection across threads — POL-F001) with WAL, a busy timeout and
explicit transactions.

Migrations live in ``server/migrations/NNN_name.sql``, are applied inside a
transaction each, and their sha256 checksum is recorded so an edited migration
is detected. PostgreSQL: ``pg_connect`` is a scaffold only (POL-F004 open —
the adapter does not yet translate ``?`` placeholders / row factory).
"""
from __future__ import annotations

import hashlib
import os
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


class MigrationError(RuntimeError):
    pass


def connect(database: str | None = None) -> sqlite3.Connection:
    """Open a new SQLite connection (default: $POLSIA_DB or ./polsia.db)."""
    path = database or os.environ.get("POLSIA_DB") or "polsia.db"
    conn = sqlite3.connect(path, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    if path != ":memory:":
        conn.execute("PRAGMA busy_timeout = 5000")
        try:
            conn.execute("PRAGMA journal_mode = WAL")
        except sqlite3.Error:
            pass
    return conn


def pg_connect(url: str):
    """PostgreSQL scaffold — NOT usable as a drop-in yet (POL-F004, PARTIAL).

    Requires the optional psycopg package. The SQL in migrations/ is portable,
    but the API layer still uses ``?`` placeholders and sqlite3.Row access.
    """
    try:
        import psycopg  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("PostgreSQL support needs the optional 'psycopg' package") from exc
    return psycopg.connect(url)


def _migration_files() -> list[tuple[int, Path]]:
    out = []
    for p in sorted(MIGRATIONS_DIR.glob("*.sql")):
        try:
            num = int(p.name.split("_", 1)[0])
        except ValueError:
            continue
        out.append((num, p))
    return sorted(out)


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT,"
        " applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(schema_migrations)")}
    if "checksum" not in cols:  # upgrade a table created by the first version
        conn.execute("ALTER TABLE schema_migrations ADD COLUMN checksum TEXT")


class Database:
    """A database location; hands out a fresh connection per unit of work."""

    def __init__(self, path: str | None = None):
        self.path = path or os.environ.get("POLSIA_DB") or "polsia.db"

    def connect(self) -> sqlite3.Connection:
        return connect(self.path)

    # ---- migrations (POL-F005: atomic + checksummed) ----
    def migrate(self) -> list[int]:
        conn = self.connect()
        try:
            _ensure_migrations_table(conn)
            rows = conn.execute("SELECT version, name, checksum FROM schema_migrations").fetchall()
            done = {r["version"]: (r["name"], r["checksum"]) for r in rows}
            applied = []
            for num, path in _migration_files():
                sql = path.read_text(encoding="utf-8")
                checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
                if num in done:
                    old_name, old_sum = done[num]
                    if old_sum and old_sum != checksum:
                        raise MigrationError("migration %s was modified after it was applied" % old_name)
                    continue
                # each migration runs in its own transaction: all or nothing
                try:
                    conn.execute("BEGIN IMMEDIATE")
                    for stmt in [s.strip() for s in sql.split(";") if s.strip()]:
                        conn.execute(stmt)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                        (num, path.name, checksum),
                    )
                    conn.execute("COMMIT")
                except Exception:
                    conn.execute("ROLLBACK")
                    raise
                applied.append(num)
            return applied
        finally:
            conn.close()

    def schema_version(self) -> int:
        conn = self.connect()
        try:
            row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
            return int(row[0] or 0)
        except sqlite3.Error:
            return 0
        finally:
            conn.close()

    def health(self) -> dict:
        conn = self.connect()
        try:
            conn.execute("SELECT 1")
            return {"ok": True, "schema_version": self.schema_version(), "engine": "sqlite"}
        except sqlite3.Error as exc:
            return {"ok": False, "error": type(exc).__name__}
        finally:
            conn.close()

    def backup(self, target_path: str) -> str:
        """Consistent online backup of a SQLite database (POL-F: backup/restore)."""
        src = self.connect()
        dst = sqlite3.connect(target_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()
        return target_path
