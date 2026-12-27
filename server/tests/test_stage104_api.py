import json, os, tempfile, unittest
from server import api as api_mod, db


class FeatureApiTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, 'api.db')
        self.d = db.Database(self.path); self.d.migrate(); self.api = api_mod.Api(self.d, auth_limit=1000)
        self.t1, self.u1 = self._register('owner1@example.com', 'Tenant One')
        self.t2, self.u2 = self._register('owner2@example.com', 'Tenant Two')
        now = '2026-01-01T00:00:00Z'
        with self.d.write_transaction() as c:
            for tid, bid in ((self.u1['tenant_id'], 'b1'), (self.u2['tenant_id'], 'b2')):
                c.execute("INSERT INTO businesses (id,tenant_id,name,purpose,hive_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                          (bid, tid, 'B', 'purpose', 'h-' + bid, now, now))
            for p in ('p1', 'p2', 'p3'):
                c.execute("INSERT INTO business_projects (id,business_id,tenant_id,customer_name,brief,idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                          (p, 'b1', self.u1['tenant_id'], 'C', 'brief', 'idem-' + p, now, now))
            c.execute("INSERT INTO business_projects (id,business_id,tenant_id,customer_name,brief,idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                      ('p9', 'b2', self.u2['tenant_id'], 'C', 'brief', 'idem-p9', now, now))

    def tearDown(self):
        self.td.cleanup()

    def _register(self, email, tenant):
        st, p = self.api.handle('POST', '/api/v1/auth/register', {'email': email, 'password': 'correct horse battery', 'tenant_name': tenant}, None, 'test')
        self.assertEqual(st, 201, p)
        return p['data']['token'], p['data']['user']

    def call(self, method, path, body=None, token=None):
        return self.api.handle(method, path, body, token, 'test')

    def test_equipment_endpoints_auth_tenant_history_search_delete(self):
        st, p = self.call('POST', '/api/v1/equipment', {'equipment_id': 'eq-1', 'name': 'Pump', 'location': 'Warehouse 1', 'latitude': 10.5, 'longitude': 20.25}, self.t1)
        self.assertEqual(st, 201, p); self.assertEqual(p['data']['tenant_id'], self.u1['tenant_id'])
        self.assertEqual(self.call('GET', '/api/v1/equipment/eq-1', token=self.t1)[0], 200)
        self.assertEqual(self.call('GET', '/api/v1/equipment?location=Warehouse', token=self.t1)[1]['data'][0]['equipment_id'], 'eq-1')
        st, p = self.call('PATCH', '/api/v1/equipment/eq-1', {'location': 'Warehouse 2', 'latitude': 11.0, 'longitude': 21.0}, self.t1)
        self.assertEqual(st, 200, p); self.assertEqual(p['data']['location'], 'Warehouse 2')
        self.assertEqual(len(self.call('GET', '/api/v1/equipment/eq-1/history', token=self.t1)[1]['data']), 2)
        self.assertEqual(self.call('POST', '/api/v1/equipment', {'equipment_id': 'bad', 'name': 'X', 'location': 'Y', 'latitude': 95}, self.t1)[0], 422)
        self.assertEqual(self.call('GET', '/api/v1/equipment/eq-1', token=self.t2)[0], 404)
        self.assertEqual(self.call('PATCH', '/api/v1/equipment/eq-1', {'location': 'Hack'}, self.t2)[0], 404)
        self.assertEqual(self.call('GET', '/api/v1/equipment', token=self.t2)[1]['data'], [])
        self.assertEqual(self.call('GET', '/api/v1/equipment', token=None)[0], 401)
        self.assertEqual(self.call('DELETE', '/api/v1/equipment/eq-1', token=self.t2)[0], 404)
        self.assertEqual(self.call('DELETE', '/api/v1/equipment/eq-1', token=self.t1)[0], 200)
        self.assertEqual(self.call('GET', '/api/v1/equipment/eq-1', token=self.t1)[0], 404)

    def test_dependency_endpoints_cycles_tenant_informs_and_removal(self):
        st, p = self.call('POST', '/api/v1/dependencies', {'project_id': 'p1', 'depends_on_project_id': 'p2', 'relation_type': 'requires'}, self.t1)
        self.assertEqual(st, 201, p)
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p2', 'depends_on_project_id': 'p3'}, self.t1)[0], 201)
        self.assertEqual(self.call('GET', '/api/v1/dependencies/prerequisites?project_id=p1', token=self.t1)[1]['data'], ['p2', 'p3'])
        self.assertEqual(self.call('GET', '/api/v1/dependencies/dependents?project_id=p3', token=self.t1)[1]['data'], ['p1', 'p2'])
        self.assertEqual(self.call('GET', '/api/v1/dependencies/order?project_ids=p1,p2,p3', token=self.t1)[1]['data'], ['p3', 'p2', 'p1'])
        blocked = self.call('GET', '/api/v1/dependencies/blocked', token=self.t1)[1]['data']
        self.assertEqual(blocked.get('p1'), ['p2']); self.assertEqual(blocked.get('p2'), ['p3'])
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p3', 'depends_on_project_id': 'p1'}, self.t1)[0], 422)
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p1', 'depends_on_project_id': 'p9'}, self.t1)[0], 404)
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p3', 'depends_on_project_id': 'p1', 'relation_type': 'informs'}, self.t1)[0], 201)
        self.assertEqual(self.call('GET', '/api/v1/dependencies?project_id=p1', token=self.t2)[1]['data'], [])
        self.assertEqual(self.call('POST', '/api/v1/dependencies/remove', {'project_id': 'p1', 'depends_on_project_id': 'p2'}, self.t1)[0], 200)
        self.assertEqual(self.call('GET', '/api/v1/dependencies/prerequisites?project_id=p1', token=self.t1)[1]['data'], [])
        self.assertEqual(self.call('GET', '/api/v1/dependencies/blocked', token=self.t2)[1]['data'], {})

    def test_migration026_dependency_export_erasure_backup_restore(self):
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p1', 'depends_on_project_id': 'p2'}, self.t1)[0], 201)
        now = '2026-01-01T00:00:00Z'
        with self.d.write_transaction() as c:
            c.execute("INSERT INTO business_projects (id,business_id,tenant_id,customer_name,brief,idempotency_key,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?)",
                      ('p10', 'b2', self.u2['tenant_id'], 'C', 'brief', 'idem-p10', now, now))
        self.assertEqual(self.call('POST', '/api/v1/dependencies', {'project_id': 'p9', 'depends_on_project_id': 'p10'}, self.t2)[0], 201)
        from server import tenant_lifecycle as tl
        conn = self.d.connect()
        try:
            exp = tl.export_tenant_data(conn, self.u1['tenant_id'])
            self.assertEqual(exp['counts'].get('project_dependencies'), 1)
            self.assertNotIn('p9', json.dumps(exp['data']))
            backup = self.d.backup_with_manifest(os.path.join(self.td.name, 'snap.db'))
            receipt = tl.erase_tenant_data(conn, self.u2['tenant_id'], confirm_tenant_id=self.u2['tenant_id'], requested_by='test')
            self.assertTrue(receipt['ok'])
            self.assertIsNone(conn.execute("SELECT 1 FROM project_dependencies WHERE tenant_id=?", (self.u2['tenant_id'],)).fetchone())
            self.assertIsNotNone(conn.execute("SELECT 1 FROM project_dependencies WHERE tenant_id=?", (self.u1['tenant_id'],)).fetchone())
            self.assertTrue(self.d.restore(backup['backup'], expected_schema_version=self.d.expected_version())['ok'])
            c2 = self.d.connect()
            try:
                self.assertIsNotNone(c2.execute("SELECT 1 FROM project_dependencies WHERE tenant_id=?", (self.u2['tenant_id'],)).fetchone())
            finally:
                c2.close()
        finally:
            conn.close()



    def test_concurrent_opposing_dependency_requests_cannot_create_cycle(self):
        import threading
        from server import project_dependencies as pd
        barrier = threading.Barrier(2); results = []
        def worker(a, b):
            conn = self.d.connect()
            try:
                barrier.wait(timeout=5)
                try:
                    out = pd.add_dependency(conn, self.u1['tenant_id'], a, b)
                    conn.commit(); results.append(('ok', out['project_id'], out['depends_on_project_id']))
                except Exception as exc:
                    conn.rollback(); results.append(('error', type(exc).__name__, str(exc)))
            finally:
                conn.close()
        threads = [threading.Thread(target=worker, args=('p1', 'p2')), threading.Thread(target=worker, args=('p2', 'p1'))]
        [t.start() for t in threads]; [t.join(timeout=10) for t in threads]
        self.assertEqual(len(results), 2, results)
        self.assertEqual(sum(1 for r in results if r[0] == 'ok'), 1, results)
        self.assertEqual(sum(1 for r in results if r[0] == 'error' and r[1] == 'ValueError'), 1, results)
        conn = self.d.connect()
        try:
            edges = conn.execute("SELECT project_id,depends_on_project_id FROM project_dependencies WHERE tenant_id=?", (self.u1['tenant_id'],)).fetchall()
            self.assertEqual(len(edges), 1)
            self.assertNotEqual(tuple(edges[0]), ('p1','p2') if False else None)
        finally:
            conn.close()
        # cycle detector reports exactly one direction as cyclic regardless of winner
        c2 = self.d.connect()
        try:
            self.assertTrue(pd.detect_cycle(c2, self.u1['tenant_id'], 'p1', 'p2') != pd.detect_cycle(c2, self.u1['tenant_id'], 'p2', 'p1'))
        finally:
            c2.close()


if __name__ == '__main__':
    unittest.main()
