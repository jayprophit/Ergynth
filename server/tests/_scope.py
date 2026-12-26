"""Test helper: a reservation scope verified against a real in-memory reservation row."""
import sqlite3
from server import providers


def _db():
    c = sqlite3.connect(":memory:")
    c.row_factory = sqlite3.Row
    c.execute("CREATE TABLE budget_reservations (id TEXT PRIMARY KEY, tenant_id TEXT, tokens INT, usd REAL, "
              "created_at TEXT, settled_at TEXT, tokens_used INT, usd_used REAL)")
    c.execute("INSERT INTO budget_reservations (id, tenant_id, tokens, usd, created_at) "
              "VALUES ('br_00000000000000aa', 'tn_test', 100, 0.01, '2026-01-01T00:00:00Z')")
    c.commit()
    return c


def active_scope():
    return providers.reservation_scope(conn=_db(), reservation="br_00000000000000aa")
