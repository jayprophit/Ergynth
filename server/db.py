"""Database layer for the Polsia backend (POL-WP-005).

Standard library only. SQLite is the default engine (file or ':memory:'); the
access goes through plain DB-API 2 (``?`` parameters on SQLite). PostgreSQL is
supported by the same schema through an optional psycopg adapter — see
``pg_connect`` — the migrations in ``server/migrations`` avoid SQLite-only
syntax so they can be replayed there.

Migrations are numbered SQL files applied in order and recorded in
``schema_migrations``; running ``migrate`` twice is a no-op.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def connect(database: str | None = None) -> sqlite3.Connection:
    """Open the SQLite database (default: $POLSIA_DB or ./polsia.db)."""
    path = database or os.environ.get("POLSIA_DB") or "polsia.db"
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def pg_connect(url: str):
    """Optional PostgreSQL adapter (POL-WP-005). Requires the psycopg package.

    Kept behind an import so the backend runs with the standard library only;
    the SQL in migrations/ uses portable types so the same files apply.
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


def migrate(conn: sqlite3.Connection) -> list[int]:
    """Apply every pending migration in order; returns the versions applied."""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    done = {r[0] for r in conn.execute("SELECT version FROM schema_migrations")}
    applied = []
    for num, path in _migration_files():
        if num in done:
            continue
        sql = path.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute(
            "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, datetime('now'))",
            (num, path.name),
        )
        conn.commit()
        applied.append(num)
    return applied


def schema_version(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    return int(row[0] or 0)
