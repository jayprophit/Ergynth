import os
import tempfile
import unittest

from server import db
from server import equipment_location as svc


class EquipmentLocationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "test.db")
        self.d = db.Database(self.path)
        self.d.migrate()
        self.c = self.d.connect()
        with self.d.write_transaction() as c:
            c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", ("tenant-a", "A"))
            c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", ("tenant-b", "B"))

    def tearDown(self):
        self.c.close()
        self.d.close()
        self.tmp.cleanup()

    def _register(self, tenant="tenant-a", eid="eq-1", lat=None, lon=None):
        svc.register_equipment(self.c, tenant, eid, "Pump", "Warehouse 1", lat, lon)
        self.c.commit()

    def test_register_and_get(self):
        self._register(lat=10.5, lon=20.25)
        eq = svc.get_equipment(self.c, "tenant-a", "eq-1")
        self.assertEqual(eq["equipment_id"], "eq-1")
        self.assertEqual(eq["name"], "Pump")
        self.assertEqual(eq["location"], "Warehouse 1")
        self.assertEqual(eq["latitude"], 10.5)
        self.assertEqual(eq["longitude"], 20.25)

    def test_latitude_validation_error(self):
        with self.assertRaises(ValueError):
            svc.register_equipment(self.c, "tenant-a", "eq-bad", "X", "Y", latitude=95.0)
        with self.assertRaises(ValueError):
            svc.register_equipment(self.c, "tenant-a", "eq-bad2", "X", "Y", longitude=-200.0)
        with self.assertRaises(ValueError):
            svc.register_equipment(self.c, "tenant-a", "eq-bad3", "X", "Y", latitude=1.0)

    def test_update_records_history_entries(self):
        self._register()
        svc.update_location(self.c, "tenant-a", "eq-1", "Warehouse 2", actor="alice")
        self.c.commit()
        svc.update_location(self.c, "tenant-a", "eq-1", "Warehouse 3", actor="bob")
        self.c.commit()
        hist = svc.get_history(self.c, "tenant-a", "eq-1")
        self.assertEqual(len(hist), 3)
        self.assertEqual([h["location"] for h in hist], ["Warehouse 1", "Warehouse 2", "Warehouse 3"])
        self.assertEqual(svc.get_equipment(self.c, "tenant-a", "eq-1")["location"], "Warehouse 3")

    def test_location_query_filter(self):
        self._register(eid="eq-1")
        svc.register_equipment(self.c, "tenant-a", "eq-2", "Crane", "Yard North")
        self.c.commit()
        self.assertEqual(len(svc.list_equipment(self.c, "tenant-a")), 2)
        filtered = svc.list_equipment(self.c, "tenant-a", location_query="Yard")
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["equipment_id"], "eq-2")

    def test_cross_tenant_isolation(self):
        self._register()
        with self.assertRaises(LookupError):
            svc.get_equipment(self.c, "tenant-b", "eq-1")
        with self.assertRaises(LookupError):
            svc.update_location(self.c, "tenant-b", "eq-1", "Nowhere")
        with self.assertRaises(LookupError):
            svc.delete_equipment(self.c, "tenant-b", "eq-1")
        self.assertEqual(svc.list_equipment(self.c, "tenant-b"), [])
        self.assertEqual(svc.get_history(self.c, "tenant-b", "eq-1"), [])

    def test_delete_removes_equipment_and_history(self):
        self._register()
        svc.update_location(self.c, "tenant-a", "eq-1", "Warehouse 2")
        self.c.commit()
        self.assertTrue(svc.delete_equipment(self.c, "tenant-a", "eq-1"))
        self.c.commit()
        with self.assertRaises(LookupError):
            svc.get_equipment(self.c, "tenant-a", "eq-1")
        self.assertEqual(svc.get_history(self.c, "tenant-a", "eq-1"), [])
        with self.assertRaises(LookupError):
            svc.delete_equipment(self.c, "tenant-a", "eq-1")

    def test_persistence_across_reopen(self):
        self._register(lat=1.0, lon=2.0)
        svc.update_location(self.c, "tenant-a", "eq-1", "Warehouse 2")
        self.c.commit()
        self.c.close()
        self.d.close()
        self.d = db.Database(self.path)
        self.d.migrate()
        self.c = self.d.connect()
        self.assertEqual(svc.get_equipment(self.c, "tenant-a", "eq-1")["location"], "Warehouse 2")
        self.assertEqual(len(svc.get_history(self.c, "tenant-a", "eq-1")), 2)


if __name__ == "__main__":
    unittest.main()
