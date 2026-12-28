import os, shutil, sqlite3, tempfile, unittest
from pathlib import Path
from server import db


class MigrationV44Tests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.tmp = Path(self.td.name)
        self.orig_dir = db.MIGRATIONS_DIR

    def tearDown(self):
        db.MIGRATIONS_DIR = self.orig_dir; self.td.cleanup()

    def build_upto(self, version, filename):
        mdir = self.tmp / ("m%d" % version); mdir.mkdir()
        for p in sorted(self.orig_dir.glob("*.sql")):
            if int(p.name.split("_", 1)[0]) <= version:
                shutil.copyfile(p, mdir / p.name)
        db.MIGRATIONS_DIR = mdir
        path = str(self.tmp / filename)
        d = db.Database(path); d.migrate()
        return path

    def upgrade(self, path):
        db.MIGRATIONS_DIR = self.orig_dir
        d = db.Database(path); applied = d.migrate()
        return d, applied

    def test_fresh_v44_and_repeat_migration_and_both_tables(self):
        path = str(self.tmp / "fresh.db"); d = db.Database(path); d.migrate()
        self.assertEqual(d.schema_version(), 44)
        c = d.connect()
        tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"collaboration_independent_executions", "collaboration_verification_requests"} <= tables)
        # uniqueness: independent execution id per cycle
        c.execute("INSERT INTO tenants (id,name) VALUES ('t1','T1')")
        now = "2026-12-28T00:00:00Z"
        c.execute("INSERT INTO collaboration_independent_executions (id,tenant_id,cycle_id,work_item_id,repository,candidate_commit,git_tree,original_execution_id,independent_execution_id,workflow_id,workflow_ref,workflow_sha,run_id,run_attempt,run_invocation_uri,policy_revision,evidence_digest,status,created_at,updated_at) VALUES ('i1','t1','c1','w1','r/x','a'*40,'b'*40,'o1','e1','wf','main','f'*40,'1','1','uri','p','sha256:'||'c'*64,'registered',?,?)", (now, now))
        c.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO collaboration_independent_executions (id,tenant_id,cycle_id,work_item_id,repository,candidate_commit,git_tree,original_execution_id,independent_execution_id,workflow_id,workflow_ref,workflow_sha,run_id,run_attempt,run_invocation_uri,policy_revision,evidence_digest,status,created_at,updated_at) VALUES ('i2','t1','c1','w1','r/x','a'*40,'b'*40,'o2','e1','wf','main','f'*40,'1','1','uri','p','sha256:'||'c'*64,'registered',?,?)", (now, now))
        # compatibility request uniqueness
        c.execute("INSERT INTO collaboration_verification_requests (id,tenant_id,cycle_id,binding_id,expected_independent_execution_id,expected_run_invocation_uri,status,created_at,created_by) VALUES ('r1','t1','c1','b1','e1','uri','pending',?,'owner')", (now,))
        c.commit()
        with self.assertRaises(sqlite3.IntegrityError):
            c.execute("INSERT INTO collaboration_verification_requests (id,tenant_id,cycle_id,binding_id,expected_independent_execution_id,expected_run_invocation_uri,status,created_at,created_by) VALUES ('r2','t1','c1','b1','e1','uri','pending',?,'owner')", (now,))
        c.close()
        self.assertEqual(d.migrate(), [])

    def test_upgrade_from_v42_preserves_data_and_applies_43_44(self):
        path = self.build_upto(42, "v42.db")
        c = sqlite3.connect(path); c.execute("INSERT INTO tenants (id,name) VALUES ('keep','Keep')"); c.commit(); c.close()
        d, applied = self.upgrade(path)
        self.assertEqual(d.schema_version(), 44); self.assertIn(43, applied); self.assertIn(44, applied)
        c = d.connect()
        self.assertEqual(c.execute("SELECT name FROM tenants WHERE id='keep'").fetchone()[0], "Keep")
        names = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertIn("collaboration_independent_executions", names); self.assertIn("collaboration_verification_requests", names)
        c.close()

    def test_upgrade_from_v43_preserves_execution_rows_and_adds_44(self):
        path = self.build_upto(43, "v43.db")
        c = sqlite3.connect(path); c.execute("INSERT INTO tenants (id,name) VALUES ('keep','Keep')")
        c.execute("INSERT INTO collaboration_independent_executions (id,tenant_id,cycle_id,work_item_id,repository,candidate_commit,git_tree,original_execution_id,independent_execution_id,workflow_id,workflow_ref,workflow_sha,run_id,run_attempt,run_invocation_uri,policy_revision,evidence_digest,status,created_at,updated_at) VALUES ('i1','t1','c1','w1','r/x','a'*40,'b'*40,'o1','e1','wf','main','f'*40,'1','1','uri','p','sha256:'||'c'*64,'registered','now','now')")
        c.commit(); c.close()
        d, applied = self.upgrade(path)
        self.assertEqual(d.schema_version(), 44); self.assertIn(44, applied); self.assertNotIn(43, applied)
        c = d.connect()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM collaboration_independent_executions WHERE id='i1'").fetchone()[0], 1)
        self.assertEqual(c.execute("SELECT name FROM tenants WHERE id='keep'").fetchone()[0], "Keep")
        c.close()

    def test_cross_tenant_unique_constraints_allow_same_id_in_different_tenant(self):
        path = str(self.tmp / "tenant.db"); d = db.Database(path); d.migrate(); c = d.connect()
        now = "now"
        sql = "INSERT INTO collaboration_verification_requests (id,tenant_id,cycle_id,binding_id,expected_independent_execution_id,expected_run_invocation_uri,status,created_at,created_by) VALUES (?,?,?,?,?,?,?,?,?)"
        c.execute(sql, ("r1","t1","c1","b1","e1","uri","pending",now,"o")); c.execute(sql, ("r2","t2","c1","b1","e1","uri","pending",now,"o")); c.commit()
        self.assertEqual(c.execute("SELECT COUNT(*) FROM collaboration_verification_requests").fetchone()[0], 2); c.close()


if __name__ == "__main__": unittest.main()
