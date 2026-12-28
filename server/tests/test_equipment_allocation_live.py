"""Behavioral specification for Equipment Allocation & Reservations (Pi-authored spec)."""
import os, sqlite3, tempfile, threading, unittest
from server import equipment_allocation as ea

SCHEMA = """
CREATE TABLE equipment_locations (tenant_id TEXT NOT NULL, equipment_id TEXT NOT NULL, name TEXT NOT NULL,
  location TEXT NOT NULL, latitude REAL, longitude REAL, updated_by TEXT DEFAULT '', updated_at TEXT NOT NULL,
  PRIMARY KEY (tenant_id, equipment_id));
CREATE TABLE business_projects (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, status TEXT NOT NULL);
CREATE TABLE equipment_states (tenant_id TEXT NOT NULL, equipment_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('available','maintenance','unavailable','damaged')),
  updated_at TEXT NOT NULL, PRIMARY KEY (tenant_id, equipment_id));
CREATE TABLE equipment_reservations (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, equipment_id TEXT NOT NULL,
  project_id TEXT NOT NULL, starts_at INTEGER NOT NULL, ends_at INTEGER NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('active','cancelled','released','expired')),
  idempotency_key TEXT NOT NULL, created_by TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL, UNIQUE (tenant_id, idempotency_key), CHECK (ends_at > starts_at));
CREATE TABLE equipment_allocation_events (id INTEGER PRIMARY KEY AUTOINCREMENT, tenant_id TEXT NOT NULL,
  equipment_id TEXT NOT NULL, reservation_id TEXT NOT NULL DEFAULT '', event TEXT NOT NULL,
  detail_json TEXT NOT NULL DEFAULT '{}', actor TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL);
"""


def make_db(path=":memory:"):
    c = sqlite3.connect(path, timeout=15.0); c.row_factory = sqlite3.Row
    c.executescript(SCHEMA)
    c.executemany("INSERT INTO equipment_locations (tenant_id,equipment_id,name,location,updated_at) VALUES (?,?,?,?,?)",
                  [("t1","E1","Drill","Yard","x"),("t1","E2","Crane","Yard","x"),("t2","E1","Other drill","Yard","x")])
    c.executemany("INSERT INTO business_projects (id,tenant_id,status) VALUES (?,?,?)",
                  [("P1","t1","active"),("P2","t1","active"),("P3","t2","active")])
    c.commit(); return c


class EquipmentAllocationTests(unittest.TestCase):
    def setUp(self): self.c = make_db()

    def test_reserve_and_overlap_conflict_and_adjacent_window(self):
        r1 = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "k1")
        self.assertTrue(r1["reserved"]); self.assertFalse(r1["duplicate"]); self.assertEqual(r1["status"], "active")
        c = ea.reserve_equipment(self.c, "t1", "E1", "P2", 150, 250, "k2")
        self.assertFalse(c["reserved"]); self.assertEqual(c["reason"], "conflict")
        self.assertEqual(c["conflicts"], [r1["id"]])
        adj = ea.reserve_equipment(self.c, "t1", "E1", "P2", 200, 300, "k3")
        self.assertTrue(adj["reserved"])

    def test_idempotent_duplicate_returns_same_reservation(self):
        r1 = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "same")
        r2 = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "same")
        self.assertTrue(r2["duplicate"]); self.assertEqual(r1["id"], r2["id"])
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM equipment_reservations").fetchone()[0], 1)

    def test_equipment_status_blocks_and_releases(self):
        s = ea.set_equipment_status(self.c, "t1", "E1", "maintenance", actor="ops")
        self.assertEqual(s["status"], "maintenance")
        for status in ("maintenance", "unavailable", "damaged"):
            ea.set_equipment_status(self.c, "t1", "E1", status)
            r = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "k-" + status)
            self.assertFalse(r["reserved"]); self.assertEqual(r["reason"], "equipment_not_available")
        ea.set_equipment_status(self.c, "t1", "E1", "available")
        self.assertTrue(ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "k-ok")["reserved"])

    def test_cancel_release_and_availability(self):
        r = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "r1")
        a = ea.availability(self.c, "t1", "E1", 120, 180)
        self.assertFalse(a["available"]); self.assertEqual(a["conflicts"], [r["id"]])
        cx = ea.cancel_reservation(self.c, "t1", r["id"], actor="ops")
        self.assertTrue(cx["cancelled"]); self.assertEqual(cx["status"], "cancelled")
        self.assertFalse(ea.cancel_reservation(self.c, "t1", r["id"])["cancelled"])
        self.assertTrue(ea.availability(self.c, "t1", "E1", 120, 180)["available"])
        r2 = ea.reserve_equipment(self.c, "t1", "E1", "P2", 100, 200, "r2")
        rel = ea.release_reservation(self.c, "t1", r2["id"], actor="ops")
        self.assertTrue(rel["released"]); self.assertEqual(rel["status"], "released")
        self.assertFalse(ea.release_reservation(self.c, "t1", r2["id"])["released"])
        self.assertTrue(ea.availability(self.c, "t1", "E1", 100, 200)["available"])

    def test_expiry_releases_conflicts_and_history_records_events(self):
        r = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "exp1")
        self.assertEqual(ea.expire_reservations(self.c, "t1", 150)["expired"], 0)
        ex = ea.expire_reservations(self.c, "t1", 200)
        self.assertEqual(ex["expired"], 1); self.assertEqual(ex["ids"], [r["id"]])
        self.assertTrue(ea.availability(self.c, "t1", "E1", 100, 200)["available"])
        events = ea.history(self.c, "t1", "E1")
        names = [e["event"] for e in events]
        self.assertIn("reserved", names); self.assertIn("expired", names)
        self.assertNotIn("E2", {e["equipment_id"] for e in ea.history(self.c, "t1", "E2")})

    def test_listing_and_tenant_isolation(self):
        r1 = ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "r1")
        self.assertEqual(ea.list_reservations(self.c, "t1", "E1")[0]["id"], r1["id"])
        self.assertEqual(ea.list_reservations(self.c, "t2", "E1"), [])
        self.assertTrue(ea.availability(self.c, "t2", "E1", 100, 200)["available"])
        with self.assertRaises(LookupError):
            ea.reserve_equipment(self.c, "t2", "E1", "P1", 100, 200, "cross")  # P1 is t1 only
        with self.assertRaises(LookupError):
            ea.set_equipment_status(self.c, "t2", "NOPE", "available")

    def test_validation_errors(self):
        with self.assertRaises(ValueError): ea.reserve_equipment(self.c, "t1", "E1", "P1", 200, 200, "bad1")
        with self.assertRaises(ValueError): ea.reserve_equipment(self.c, "t1", "E1", "P1", 300, 200, "bad2")
        with self.assertRaises(ValueError): ea.reserve_equipment(self.c, "t1", "E1", "P1", True, 200, "bad3")
        with self.assertRaises(ValueError): ea.reserve_equipment(self.c, "t1", "E1", "P1", 100, 200, "")
        with self.assertRaises(LookupError): ea.reserve_equipment(self.c, "t1", "MISSING", "P1", 100, 200, "bad4")
        with self.assertRaises(ValueError): ea.set_equipment_status(self.c, "t1", "E1", "bogus")
        with self.assertRaises(ValueError): ea.availability(self.c, "t1", "E1", 200, 100)

    def test_concurrent_overlapping_reservations_only_one_wins(self):
        td = tempfile.TemporaryDirectory(); path = os.path.join(td.name, "alloc.db")
        setup = make_db(path); setup.close()
        results = []; errors = []
        def worker(key):
            try:
                c = sqlite3.connect(path, timeout=15.0); c.row_factory = sqlite3.Row
                results.append(ea.reserve_equipment(c, "t1", "E1", "P1", 100, 200, key)); c.close()
            except Exception as exc:
                errors.append(type(exc).__name__ + ": " + str(exc)[:120])
        threads = [threading.Thread(target=worker, args=("c%d" % i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(errors, [])
        self.assertEqual(sum(1 for r in results if r["reserved"]), 1)
        self.assertEqual(sum(1 for r in results if r.get("reason") == "conflict"), 3)
        td.cleanup()


if __name__ == "__main__": unittest.main()
