"""Stage 100: production database lifecycle, tenant export/erasure and integrity."""
from __future__ import annotations
import os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, tenant_lifecycle as tl


class TestDatabaseLifecycle(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.dir = self._td.name
        self.path = os.path.join(self.dir, "prod.db")
        self.d = db.Database(self.path); self.d.migrate()
        with self.d.write_transaction() as c:
            c.execute("INSERT INTO tenants (id,name) VALUES ('ta','A')")

    def tearDown(self):
        self.d.close(); self._td.cleanup()

    def test_backup_manifest_restore_and_safety_backup(self):
        b = self.d.backup_with_manifest(os.path.join(self.dir, "snap.db"))
        self.assertEqual(b["schema_version"], self.d.expected_version())
        self.assertTrue(os.path.exists(b["manifest"]))
        self.assertTrue(db.Database.verify_backup_manifest(b["backup"], expected_schema_version=self.d.expected_version())["ok"])
        with self.d.write_transaction() as c:
            c.execute("INSERT INTO tenants (id,name) VALUES ('tb','B')")
        res = self.d.restore(b["backup"], expected_schema_version=self.d.expected_version())
        self.assertTrue(res["ok"]); self.assertTrue(res["safety_backup_created"])
        c = self.d.connect()
        self.assertEqual([r[0] for r in c.execute("SELECT id FROM tenants ORDER BY id")], ["ta"])
        c.close()
        safety = res["pre_restore_backup"]
        self.assertTrue(os.path.exists(safety))
        self.d.restore(safety, pre_restore_backup=os.path.join(self.dir, "another.db"))
        c = self.d.connect()
        self.assertEqual([r[0] for r in c.execute("SELECT id FROM tenants ORDER BY id")], ["ta", "tb"])
        c.close()

    def test_tampered_and_symlink_backup_rejected_without_touching_live(self):
        b = self.d.backup_with_manifest(os.path.join(self.dir, "snap.db"))
        with open(b["backup"], "ab") as fh: fh.write(b"x")
        with self.assertRaises(db.DatabaseError):
            self.d.restore(b["backup"])
        c = self.d.connect(); self.assertEqual(c.execute("SELECT COUNT(*) FROM tenants").fetchone()[0], 1)
        os.symlink(self.path, os.path.join(self.dir, "link.db"))
        with self.assertRaises(db.DatabaseError):
            self.d.restore(os.path.join(self.dir, "link.db"))
        c.close()

    def test_write_transaction_rollback_and_serialised_commit(self):
        with self.assertRaises(RuntimeError):
            with self.d.write_transaction() as c:
                c.execute("INSERT INTO tenants (id,name) VALUES ('tx','X')")
                raise RuntimeError("abort")
        c = self.d.connect(); self.assertIsNone(c.execute("SELECT 1 FROM tenants WHERE id='tx'").fetchone()); c.close()
        errors = []
        def work(tid):
            try:
                with self.d.write_transaction() as cc:
                    cc.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid))
            except Exception as exc:
                errors.append(str(exc))
        threads = [threading.Thread(target=work, args=("tc%d" % i,)) for i in range(4)]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(errors, [])
        c = self.d.connect(); self.assertEqual(c.execute("SELECT COUNT(*) FROM tenants WHERE id LIKE 'tc%'").fetchone()[0], 4); c.close()


class TestTenantLifecycle(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "p.db")); self.d.migrate()
        self.c = self.d.connect()
        for tid in ("ta", "tb"):
            self.c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
            self.c.execute("INSERT INTO users (id,tenant_id,email,password_hash,role) VALUES (?,?,?,?,?)",
                           ("u_" + tid, tid, tid + "@x.test", "hash", "owner"))
            self.c.execute("INSERT INTO sessions (token,user_id,expires_at) VALUES (?,?,?)", ("tok_" + tid, "u_" + tid, "2099-01-01"))
            self.c.execute("INSERT INTO tenant_budgets (tenant_id) VALUES (?)", (tid,))
            self.c.execute("INSERT INTO jobs (id,tenant_id,kind) VALUES (?,?,?)", ("j_" + tid, tid, "test"))
            self.c.execute("INSERT INTO accounts (id,tenant_id,code,name,kind) VALUES (?,?,?,?,?)",
                           ("acct_" + tid, tid, "cash", "Cash", "asset"))
            self.c.execute("INSERT INTO journal_entries (id,tenant_id,memo) VALUES (?,?,?)", ("je_" + tid, tid, "memo"))
            self.c.execute("INSERT INTO journal_lines (entry_id,account_id,debit_cents) VALUES (?,?,?)", ("je_" + tid, "acct_" + tid, 100))
        self.c.commit()

    def tearDown(self): self.c.close(); self._td.cleanup()

    def test_export_is_tenant_scoped_and_deterministic(self):
        a = tl.export_tenant_data(self.c, "ta")
        self.assertEqual(a["counts"]["users"], 1); self.assertEqual(a["counts"]["sessions"], 1)
        self.assertEqual(a["counts"]["journal_lines"], 1)
        self.assertEqual(a["data"]["tenants"][0]["id"], "ta")
        self.assertNotIn("tb", str(a["data"]))
        b = tl.export_tenant_data(self.c, "ta")
        self.assertEqual(a["sha256"], b["sha256"])
        self.assertTrue(tl.export_tenant_data(self.c, "tb")["data"]["tenants"][0]["id"] == "tb")

    def test_erasure_removes_only_target_and_writes_verified_receipt(self):
        self.assertTrue(tl.integrity_audit(self.c)["ok"])
        res = tl.erase_tenant_data(self.c, "ta", confirm_tenant_id="ta", requested_by="owner")
        self.assertTrue(res["ok"]); self.assertTrue(res["verified_absent"]); self.assertGreaterEqual(res["rows_deleted"], 7)
        self.assertIsNone(self.c.execute("SELECT 1 FROM tenants WHERE id='ta'").fetchone())
        self.assertIsNone(self.c.execute("SELECT 1 FROM journal_lines WHERE entry_id='je_ta'").fetchone())
        self.assertIsNone(self.c.execute("SELECT 1 FROM sessions WHERE token='tok_ta'").fetchone())
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM tenants WHERE id='tb'").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM users WHERE tenant_id='tb'").fetchone()[0], 1)
        receipt = self.c.execute("SELECT * FROM tenant_erasure_receipts WHERE id=?", (res["receipt_id"],)).fetchone()
        self.assertEqual(receipt["receipt_sha256"], res["receipt_sha256"])
        audit = tl.integrity_audit(self.c); self.assertTrue(audit["ok"]); self.assertEqual(audit["receipts"], 1)
        with self.assertRaises(tl.TenantLifecycleError):
            tl.erase_tenant_data(self.c, "ta", confirm_tenant_id="ta")
        with self.assertRaises(tl.TenantLifecycleError):
            tl.erase_tenant_data(self.c, "tb", confirm_tenant_id="wrong")

    def test_erasure_rolls_back_atomically_on_fk_failure(self):
        self.c.execute("CREATE TRIGGER block_tenant_delete BEFORE DELETE ON tenants BEGIN SELECT RAISE(ABORT, 'blocked'); END")
        self.c.commit()
        with self.assertRaises(Exception):
            tl.erase_tenant_data(self.c, "ta", confirm_tenant_id="ta")
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM tenants WHERE id='ta'").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM users WHERE tenant_id='ta'").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM journal_entries WHERE tenant_id='ta'").fetchone()[0], 1)
        self.assertEqual(self.c.execute("SELECT COUNT(*) FROM tenant_erasure_receipts").fetchone()[0], 0)


if __name__ == "__main__": unittest.main()
