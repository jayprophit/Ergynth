"""Database layer for the Polsia backend (POL-WP-005; POL-F001/004/005/016–018/021–024).

Standard library only. ``Database`` hands out one connection per request
(never shared across threads); SQLite uses WAL + busy timeout for file
databases. ``Database(":memory:")`` keeps one anchor connection open to a
private shared-memory database so it persists across the per-request
connections (POL-F021).

Migrations: ``server/migrations/NNN_name.sql`` are split with SQLite's own
``complete_statement`` (not naive ``;`` splitting — POL-F016), applied one
migration per transaction with rollback that never masks the original error
(POL-F024), serialised by an advisory file lock (POL-F018), and recorded with
their sha256 checksum. Legacy rows without a checksum are verified and
backfilled (POL-F017).

PostgreSQL stays a scaffold (POL-F004 open).
"""
from __future__ import annotations

import contextlib
import hashlib
import os
import sqlite3
import tempfile
import time
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_LOCK_TIMEOUT = float(os.environ.get("POLSIA_MIGRATION_LOCK_TIMEOUT", "30"))

try:  # POSIX advisory locking; absent on some platforms
    import fcntl  # type: ignore
except Exception:  # pragma: no cover
    fcntl = None


class MigrationError(RuntimeError):
    pass


class DatabaseError(RuntimeError):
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
            conn.execute("PRAGMA synchronous = FULL")
            conn.execute("PRAGMA temp_store = MEMORY")
        except sqlite3.Error:
            pass
    return conn


def pg_connect(url: str):
    """PostgreSQL scaffold — NOT usable as a drop-in yet (POL-F004, PARTIAL)."""
    try:
        import psycopg  # type: ignore
    except Exception as exc:  # pragma: no cover - optional dependency
        raise RuntimeError("PostgreSQL support needs the optional 'psycopg' package") from exc
    return psycopg.connect(url)


def split_statements(sql: str) -> list[str]:
    """Split SQL into complete statements using SQLite's own parser (POL-F016).

    Handles strings, comments and BEGIN … END blocks (triggers) correctly,
    unlike ``sql.split(';')``.
    """
    stmts, buf = [], ""
    for ch in sql:
        buf += ch
        if ch == ";" and sqlite3.complete_statement(buf):
            stripped = buf.strip()
            if stripped and stripped != ";":
                stmts.append(buf)
            buf = ""
    tail = buf.strip()
    if tail and sqlite3.complete_statement(tail + ";"):
        stmts.append(tail + ";")
    elif tail and not tail.startswith("--"):
        stmts.append(tail)   # let SQLite report the syntax error
    return stmts


def _migration_files() -> list[tuple[int, Path]]:
    out = []
    for p in sorted(MIGRATIONS_DIR.glob("*.sql")):
        try:
            num = int(p.name.split("_", 1)[0])
        except ValueError:
            continue
        out.append((num, p))
    out.sort()
    seen = {}
    for num, path in out:
        if num in seen:
            raise MigrationError(
                "duplicate migration version %04d: %s and %s" % (num, seen[num].name, path.name))
        seen[num] = path
    return out


def _ensure_migrations_table(conn: sqlite3.Connection) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY, name TEXT NOT NULL, checksum TEXT,"
        " applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)"
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(schema_migrations)")}
    if "checksum" not in cols:
        conn.execute("ALTER TABLE schema_migrations ADD COLUMN checksum TEXT")


class Database:
    """A database location; hands out a fresh connection per unit of work."""

    def __init__(self, path: str | None = None):
        self.path = path or os.environ.get("POLSIA_DB") or "polsia.db"
        self._anchor = None
        self._memory_uri = None
        if self.path == ":memory:":
            # POL-F021: per-request connections need a shared in-memory database
            self._memory_uri = "file:polsia-%s?mode=memory&cache=shared" % os.urandom(8).hex()
            self._anchor = sqlite3.connect(self._memory_uri, uri=True, check_same_thread=False)
            self._anchor.row_factory = sqlite3.Row
            self._anchor.execute("PRAGMA foreign_keys = ON")

    def close(self) -> None:
        """Close the shared-memory anchor (POL-F028). Safe to call twice."""
        if self._anchor is not None:
            try:
                self._anchor.close()
            finally:
                self._anchor = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False

    def connect(self) -> sqlite3.Connection:
        if self._memory_uri:
            conn = sqlite3.connect(self._memory_uri, uri=True, timeout=15.0)
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            return conn
        return connect(self.path)

    # ---- advisory lock so two processes never migrate at once (POL-F018) ----
    @contextlib.contextmanager
    def _migration_lock(self):
        if self._memory_uri or fcntl is None:
            yield
            return
        lock_path = self.path + ".migrate.lock"
        fh = open(lock_path, "w+")
        deadline = time.monotonic() + MIGRATION_LOCK_TIMEOUT
        try:
            while True:
                try:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise MigrationError("another process is migrating this database (lock timeout)")
                    time.sleep(0.05)
            yield
        finally:
            try:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            except Exception:
                pass
            fh.close()

    # ---- migrations (POL-F005: atomic, checksummed, backfilled) ----
    def migrate(self) -> list[int]:
        with self._migration_lock():
            conn = self.connect()
            try:
                _ensure_migrations_table(conn)
                conn.commit()
                rows = conn.execute("SELECT version, name, checksum FROM schema_migrations").fetchall()
                done = {r["version"]: (r["name"], r["checksum"]) for r in rows}
                applied = []
                for num, path in _migration_files():
                    sql = path.read_text(encoding="utf-8")
                    checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
                    if num in done:
                        old_name, old_sum = done[num]
                        if not old_sum:
                            # POL-F017: legacy row recorded before checksums existed —
                            # adopt the checksum of the file it was applied from
                            conn.execute("UPDATE schema_migrations SET checksum = ? WHERE version = ?", (checksum, num))
                            conn.commit()
                            continue
                        if old_sum != checksum:
                            raise MigrationError("migration %s was modified after it was applied" % old_name)
                        continue
                    try:
                        conn.execute("BEGIN IMMEDIATE")
                        for stmt in split_statements(sql):
                            if stmt.strip():
                                conn.execute(stmt)
                        conn.execute(
                            "INSERT INTO schema_migrations (version, name, checksum, applied_at) VALUES (?, ?, ?, CURRENT_TIMESTAMP)",
                            (num, path.name, checksum),
                        )
                        conn.execute("COMMIT")
                    except Exception:
                        try:
                            conn.rollback()  # never mask the original error (POL-F024)
                        except Exception:
                            pass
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

    def expected_version(self) -> int:
        files = _migration_files()
        return files[-1][0] if files else 0

    def health(self) -> dict:
        """Liveness: can we run a trivial query at all?"""
        conn = self.connect()
        try:
            conn.execute("SELECT 1")
            return {"ok": True, "engine": "sqlite"}
        except sqlite3.Error as exc:
            return {"ok": False, "error": type(exc).__name__}
        finally:
            conn.close()

    def readiness(self) -> dict:
        """Readiness (POL-F023): reachable AND schema at the expected version."""
        conn = self.connect()
        try:
            conn.execute("SELECT 1")
            have = self.schema_version()
            want = self.expected_version()
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            required = {"tenants", "users", "sessions", "companies", "tasks", "schema_migrations"}
            missing = sorted(required - tables)
            checksum_errors = []
            try:
                rows = conn.execute("SELECT version, checksum FROM schema_migrations").fetchall()
                files = {num: path for num, path in _migration_files()}
                for r in rows:
                    path = files.get(r["version"])
                    if path is None:
                        checksum_errors.append("applied migration %s has no file" % r["version"]); continue
                    current = hashlib.sha256(path.read_text(encoding="utf-8").encode("utf-8")).hexdigest()
                    if r["checksum"] and r["checksum"] != current:
                        checksum_errors.append("migration %s checksum mismatch" % r["version"])
                recorded = {r["version"] for r in rows}
                for num in files:
                    if num not in recorded:
                        checksum_errors.append("migration %s not applied" % num)
            except sqlite3.Error as exc:
                checksum_errors.append(type(exc).__name__)
            quick = "ok"
            try:
                quick = conn.execute("PRAGMA quick_check").fetchone()[0]
            except sqlite3.Error:
                quick = "error"
            ok = (have == want) and not missing and not checksum_errors and quick == "ok"
            return {"ok": ok, "schema_version": have, "expected_schema_version": want,
                    "missing_tables": missing, "migration_errors": checksum_errors,
                    "integrity": quick, "engine": "sqlite"}
        except sqlite3.Error as exc:
            return {"ok": False, "error": type(exc).__name__}
        finally:
            conn.close()

    # ---- backup / restore (POL-F022: validated destination + integrity + atomic publish) ----
    def backup(self, target_path: str) -> str:
        """Consistent online backup; writes to a temp file, integrity-checks it,
        then atomically replaces the destination. Refuses the source itself."""
        src_abs = os.path.abspath(self.path) if not self._memory_uri else None
        dst_abs = os.path.abspath(target_path)
        if src_abs and os.path.exists(dst_abs) and os.path.samefile(src_abs, dst_abs):
            raise DatabaseError("backup destination is the live database file")
        parent = os.path.dirname(dst_abs) or "."
        if not os.path.isdir(parent) or not os.access(parent, os.W_OK):
            raise DatabaseError("backup directory is not writable: " + parent)
        fd, tmp = tempfile.mkstemp(prefix=".backup-", suffix=".db", dir=parent)
        os.close(fd)
        src = self.connect()
        dst = sqlite3.connect(tmp)
        try:
            try:
                src.backup(dst)
                result = dst.execute("PRAGMA integrity_check").fetchone()[0]
                if result != "ok":
                    raise DatabaseError("backup integrity check failed: " + str(result))
                try:
                    dst.execute("PRAGMA journal_mode = DELETE")  # self-contained file
                except sqlite3.Error:
                    pass
            finally:
                dst.close()
                src.close()
            for suffix in ("-wal", "-shm", "-journal"):
                try:
                    os.remove(tmp + suffix)
                except OSError:
                    pass
            with open(tmp, "rb") as fh:            # F030: flush file data
                os.fsync(fh.fileno())
            os.replace(tmp, dst_abs)               # atomic publish
            # F034: sidecars of the *previous* destination would corrupt the new file
            for suffix in ("-wal", "-shm", "-journal"):
                try:
                    os.remove(dst_abs + suffix)
                except OSError:
                    pass
            try:                                   # F030: persist the directory entry
                dfd = os.open(parent, os.O_RDONLY)
                try:
                    os.fsync(dfd)
                finally:
                    os.close(dfd)
            except OSError:
                pass
            return dst_abs
        except Exception:
            for leftover in [tmp] + [tmp + s for s in ("-wal", "-shm", "-journal")]:
                try:
                    os.remove(leftover)
                except OSError:
                    pass
            raise

    def backup_with_manifest(self, target_path: str) -> dict:
        """Create a consistent backup plus a sidecar SHA-256 manifest."""
        out = self.backup(target_path)
        h = hashlib.sha256()
        with open(out, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        info = self.verify_backup(out)
        manifest = {"schema": "ergynth.backup-manifest/v1", "backup_name": os.path.basename(out),
                    "sha256": "sha256:" + h.hexdigest(), "bytes": os.path.getsize(out),
                    "schema_version": info["schema_version"], "integrity": info["integrity"],
                    "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
        manifest_path = out + ".manifest.json"
        tmp = manifest_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            import json
            json.dump(manifest, fh, sort_keys=True)
            fh.flush(); os.fsync(fh.fileno())
        os.replace(tmp, manifest_path)
        return {"backup": out, "manifest": manifest_path, **manifest}

    @staticmethod
    def verify_backup_manifest(path: str, expected_schema_version: int | None = None) -> dict:
        """Verify backup bytes against sidecar manifest and SQLite integrity."""
        import json
        mp = path + ".manifest.json"
        if os.path.islink(path) or not os.path.isfile(path):
            raise DatabaseError("backup must be a regular non-symlink file")
        try:
            with open(mp, "r", encoding="utf-8") as fh:
                manifest = json.load(fh)
        except Exception as exc:
            raise DatabaseError("backup manifest missing or invalid") from exc
        if manifest.get("schema") != "ergynth.backup-manifest/v1":
            raise DatabaseError("unsupported backup manifest schema")
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        actual = "sha256:" + h.hexdigest()
        if actual != manifest.get("sha256"):
            raise DatabaseError("backup digest does not match manifest")
        info = Database.verify_backup(path)
        if not info.get("ok"):
            raise DatabaseError("backup integrity check failed: " + str(info.get("integrity")))
        if manifest.get("schema_version") != info.get("schema_version"):
            raise DatabaseError("backup schema version does not match manifest")
        if expected_schema_version is not None and info["schema_version"] != int(expected_schema_version):
            raise DatabaseError("backup schema version %s does not match expected %s" %
                                (info["schema_version"], expected_schema_version))
        return {"ok": True, "manifest": manifest, "integrity": info}

    def restore(self, backup_path: str, *, expected_schema_version: int | None = None,
                pre_restore_backup: str | None = None) -> dict:
        """Restore a verified backup atomically, taking a safety backup first.

        The live database is replaced only after the candidate backup is verified.
        If post-restore readiness fails, the safety backup is restored and the
        original error is raised.
        """
        live = os.path.abspath(self.path)
        backup_abs = os.path.abspath(backup_path)
        if os.path.islink(backup_abs) or not os.path.isfile(backup_abs):
            raise DatabaseError("restore source must be a regular file")
        if os.path.exists(live) and os.path.samefile(live, backup_abs):
            raise DatabaseError("cannot restore the live database onto itself")
        checks = self.verify_backup_manifest(backup_abs, expected_schema_version=expected_schema_version)
        parent = os.path.dirname(live) or "."
        if not os.path.isdir(parent) or not os.access(parent, os.W_OK):
            raise DatabaseError("live database directory is not writable")
        safety = None
        if os.path.exists(live) and os.path.getsize(live) > 0:
            safety = pre_restore_backup or (live + ".pre-restore-" + time.strftime("%Y%m%d%H%M%S", time.gmtime()) + ".db")
            if os.path.abspath(safety) == backup_abs:
                raise DatabaseError("pre-restore backup path conflicts with restore source")
            self.backup_with_manifest(safety)
        fd, tmp = tempfile.mkstemp(prefix=".restore-", suffix=".db", dir=parent)
        os.close(fd)
        try:
            with open(backup_abs, "rb") as src, open(tmp, "wb") as dst:
                for chunk in iter(lambda: src.read(1 << 20), b""):
                    dst.write(chunk)
                dst.flush(); os.fsync(dst.fileno())
            candidate = Database.verify_backup(tmp)
            if not candidate.get("ok") or (expected_schema_version is not None and
                                           candidate.get("schema_version") != int(expected_schema_version)):
                raise DatabaseError("restore candidate failed verification")
            os.replace(tmp, live)
            for suffix in ("-wal", "-shm", "-journal"):
                try: os.remove(live + suffix)
                except OSError: pass
            try:
                dfd = os.open(parent, os.O_RDONLY)
                try: os.fsync(dfd)
                finally: os.close(dfd)
            except OSError:
                pass
            readiness = self.readiness()
            if not readiness.get("ok"):
                if safety:
                    with open(safety, "rb") as src, open(tmp, "wb") as dst:
                        for chunk in iter(lambda: src.read(1 << 20), b""):
                            dst.write(chunk)
                        dst.flush(); os.fsync(dst.fileno())
                    os.replace(tmp, live)
                    for suffix in ("-wal", "-shm", "-journal"):
                        try: os.remove(live + suffix)
                        except OSError: pass
                raise DatabaseError("restored database failed readiness: " + str(readiness))
            return {"ok": True, "restored_schema_version": readiness["schema_version"],
                    "backup_sha256": checks["manifest"]["sha256"],
                    "pre_restore_backup": safety,
                    "safety_backup_created": bool(safety)}
        finally:
            for leftover in (tmp, tmp + "-wal", tmp + "-shm", tmp + "-journal"):
                try:
                    if os.path.exists(leftover):
                        os.remove(leftover)
                except OSError:
                    pass

    @contextlib.contextmanager
    def write_transaction(self, conn=None):
        """Serialised BEGIN IMMEDIATE transaction with rollback on failure."""
        own = conn is None
        c = self.connect() if own else conn
        try:
            c.execute("BEGIN IMMEDIATE")
            yield c
            c.execute("COMMIT")
        except Exception:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            if own:
                c.close()

    @staticmethod
    def verify_backup(path: str) -> dict:
        """Open a backup read-only and report its integrity and schema version."""
        conn = sqlite3.connect("file:%s?mode=ro" % os.path.abspath(path), uri=True)
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            try:
                version = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0] or 0
            except sqlite3.Error:
                version = 0
            return {"ok": integrity == "ok", "integrity": integrity, "schema_version": int(version)}
        finally:
            conn.close()
