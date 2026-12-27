import os, tempfile, unittest
from server import db, project_dependencies as pd, equipment_location as el, tenant_lifecycle as tl


class ProjectDependencyAndLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, 'deps.db')
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        now = '2026-01-01T00:00:00Z'
        with self.d.write_transaction() as c:
            for tid in ('t1', 't2'):
                c.execute('INSERT INTO tenants (id,name) VALUES (?,?)', (tid, tid.upper()))
                c.execute('INSERT INTO businesses (id,tenant_id,name,purpose,hive_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?)',
                          ('b-' + tid, tid, 'B', 'purpose', 'h-' + tid, now, now))
                for p in ('p1', 'p2', 'p3') if tid == 't1' else ('p4',):
                    c.execute('INSERT INTO business_projects (id,business_id,tenant_id,customer_name,brief,idempotency_key,created_at,updated_at,status) VALUES (?,?,?,?,?,?,?,?,?)',
                              (p, 'b-' + tid, tid, 'C', 'brief', 'idem-' + p, now, now, 'brief_received'))

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def test_graph_prerequisites_dependents_topo_cycle_and_blocking(self):
        pd.add_dependency(self.c, 't1', 'p1', 'p2'); pd.add_dependency(self.c, 't1', 'p2', 'p3'); self.c.commit()
        self.assertEqual(pd.prerequisites(self.c, 't1', 'p1'), ['p2', 'p3'])
        self.assertEqual(pd.dependents(self.c, 't1', 'p3'), ['p1', 'p2'])
        self.assertEqual(pd.topo_order(self.c, 't1', ['p1', 'p2', 'p3']), ['p3', 'p2', 'p1'])
        self.assertEqual(pd.blocked_status(self.c, 't1'), {'p1': ['p2'], 'p2': ['p3']})
        with self.assertRaises(ValueError): pd.add_dependency(self.c, 't1', 'p3', 'p1')
        with self.assertRaises(ValueError): pd.add_dependency(self.c, 't1', 'p1', 'p1')
        with self.assertRaises(ValueError): pd.add_dependency(self.c, 't1', 'p1', 'p2')
        with self.assertRaises(LookupError): pd.add_dependency(self.c, 't1', 'p1', 'p4')
        with self.assertRaises(LookupError): pd.add_dependency(self.c, 't2', 'p1', 'p2')
        with self.d.write_transaction() as c:
            c.execute("UPDATE business_projects SET status='delivered' WHERE id='p3'")
            c.execute("UPDATE business_projects SET status='delivered' WHERE id='p2'")
        self.assertEqual(pd.blocked_status(self.c, 't1'), {})
        self.assertTrue(pd.remove_dependency(self.c, 't1', 'p1', 'p2')); self.c.commit()
        self.assertEqual(pd.prerequisites(self.c, 't1', 'p1'), ['p3'])
        with self.assertRaises(LookupError): pd.remove_dependency(self.c, 't1', 'p1', 'p2')

    def test_deterministic_cycle_detection_and_persistence(self):
        pd.add_dependency(self.c, 't1', 'p1', 'p2'); self.c.commit()
        self.assertFalse(pd.detect_cycle(self.c, 't1', 'p1', 'p2'))
        self.assertTrue(pd.detect_cycle(self.c, 't1', 'p2', 'p1'))
        self.c.close(); self.d.close()
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        deps = pd.list_dependencies(self.c, 't1', 'p1')
        self.assertEqual(len(deps), 1); self.assertEqual(deps[0]['depends_on_project_id'], 'p2')

    def test_equipment_tables_included_in_export_erasure_backup_restore(self):
        backup = self.d.backup_with_manifest(os.path.join(self.td.name, 'backup.db'))
        self.assertTrue(db.Database.verify_backup_manifest(backup['backup'], expected_schema_version=self.d.expected_version())['ok'])
        el.register_equipment(self.c, 't1', 'eq-1', 'Pump', 'Yard A', 1.0, 2.0, 'alice')
        el.register_equipment(self.c, 't2', 'eq-2', 'Crane', 'Yard B', 3.0, 4.0, 'bob')
        self.c.commit()
        exp = tl.export_tenant_data(self.c, 't1')
        self.assertEqual(exp['counts'].get('equipment_locations'), 1)
        self.assertEqual(exp['counts'].get('equipment_location_history'), 1)
        self.assertIn('eq-1', json.dumps(exp['data'])); self.assertNotIn('eq-2', json.dumps(exp['data']))
        receipt = tl.erase_tenant_data(self.c, 't2', confirm_tenant_id='t2', requested_by='test')
        self.assertTrue(receipt['ok'])
        self.assertIsNone(self.c.execute("SELECT 1 FROM equipment_locations WHERE equipment_id='eq-2'").fetchone())
        self.assertIsNone(self.c.execute("SELECT 1 FROM equipment_location_history WHERE tenant_id='t2'").fetchone())
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM equipment_locations WHERE equipment_id='eq-1'").fetchone())
        self.assertNotIn('Yard B', json.dumps(receipt))
        restored = self.d.restore(backup['backup'], expected_schema_version=self.d.expected_version())
        self.assertTrue(restored['ok']); self.c.close(); self.c = self.d.connect()
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM equipment_locations").fetchone()[0], 2)


import json

if __name__ == '__main__':
    unittest.main()
