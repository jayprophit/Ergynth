"""Stage 106: migration 027 native-tool tables tenant lifecycle and isolation qualification."""
import json, os, tempfile, unittest
from server import db, tenant_lifecycle as tl


class NativeToolLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.path = os.path.join(self.td.name, 'native.db')
        self.d = db.Database(self.path); self.d.migrate(); self.c = self.d.connect()
        now = '2026-01-01T00:00:00Z'
        with self.d.write_transaction() as c:
            for tid in ('t1', 't2'):
                c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
                c.execute("INSERT INTO native_tool_runs (id,tenant_id,project_id,status,started_at,usage_json,metadata_json) VALUES (?,?,?,?,?,?,?)",
                          ('run-' + tid, tid, 'p1', 'completed', now, '{}', '{}'))
                c.execute("INSERT INTO native_tool_calls (id,run_id,tenant_id,step,permission_decision,created_at,arguments_digest,result_digest) VALUES (?,?,?,?,?,?,?,?)",
                          ('call-' + tid, 'run-' + tid, tid, 1, 'allowed', now, 'a'*64, 'b'*64))
                c.execute("INSERT INTO model_tool_capabilities (tenant_id,connection_id,provider_kind,model,state,updated_at) VALUES (?,?,?,?,?,?)",
                          (tid, 'conn-1', 'opencode_go', 'gpt-5.6-luna', 'qualified', now))

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def test_tenant_export_is_scoped_for_native_tool_tables(self):
        exp = tl.export_tenant_data(self.c, 't1')
        self.assertEqual(exp['counts'].get('native_tool_runs'), 1)
        self.assertEqual(exp['counts'].get('native_tool_calls'), 1)
        self.assertEqual(exp['counts'].get('model_tool_capabilities'), 1)
        raw = json.dumps(exp['data'])
        self.assertIn('run-t1', raw); self.assertIn('call-t1', raw)
        self.assertNotIn('run-t2', raw); self.assertNotIn('call-t2', raw)
        self.assertNotIn('t2', json.dumps(exp['data'].get('model_tool_capabilities', [])))

    def test_erasure_removes_only_target_native_tool_rows_and_receipt_is_safe(self):
        backup = self.d.backup_with_manifest(os.path.join(self.td.name, 'backup.db'))
        receipt = tl.erase_tenant_data(self.c, 't2', confirm_tenant_id='t2', requested_by='stage106-test')
        self.assertTrue(receipt['ok'])
        for table in ('native_tool_runs', 'native_tool_calls', 'model_tool_capabilities'):
            self.assertIsNone(self.c.execute(f"SELECT 1 FROM {table} WHERE tenant_id='t2'").fetchone(), table)
            self.assertIsNotNone(self.c.execute(f"SELECT 1 FROM {table} WHERE tenant_id='t1'").fetchone(), table)
        self.assertNotIn('gpt-5.6-luna', json.dumps(receipt))
        self.assertTrue(self.d.restore(backup['backup'], expected_schema_version=self.d.expected_version())['ok'])
        c2 = self.d.connect()
        try:
            self.assertIsNotNone(c2.execute("SELECT 1 FROM native_tool_runs WHERE tenant_id='t2'").fetchone())
            self.assertIsNotNone(c2.execute("SELECT 1 FROM model_tool_capabilities WHERE tenant_id='t2'").fetchone())
            self.assertTrue(tl.integrity_audit(c2)['ok'])
        finally:
            c2.close()

    def test_cascade_delete_run_removes_calls(self):
        with self.d.write_transaction() as c:
            c.execute("DELETE FROM native_tool_runs WHERE tenant_id='t1' AND id='run-t1'")
        self.assertIsNone(self.c.execute("SELECT 1 FROM native_tool_calls WHERE run_id='run-t1'").fetchone())
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM native_tool_runs WHERE tenant_id='t2'").fetchone())


if __name__ == '__main__':
    unittest.main()
