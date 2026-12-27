"""Stage 101: live SQLite tenant isolation qualification across auth, export, erase, backup/restore and concurrency."""
from __future__ import annotations
import hashlib, json, os, sys, tempfile, threading, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import db, auth, tenant_lifecycle as tl


class Stage101TenantIsolation(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.dir = self.td.name
        self.path = os.path.join(self.dir, "tenant-isolation.db")
        self.d = db.Database(self.path); self.d.migrate()
        with self.d.write_transaction() as c:
            for tid in ("tenant-alpha", "tenant-beta"):
                c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
                c.execute("INSERT INTO users (id,tenant_id,email,password_hash,role) VALUES (?,?,?,?,?)",
                          ("u-" + tid, tid, tid + "@example.test", "hash", "owner"))
                c.execute("INSERT INTO tenant_budgets (tenant_id) VALUES (?)", (tid,))
                c.execute("INSERT INTO jobs (id,tenant_id,kind,status) VALUES (?,?,?,?)",
                          ("job-" + tid, tid, "isolation-test", "queued"))
                c.execute("INSERT INTO accounts (id,tenant_id,code,name,kind) VALUES (?,?,?,?,?)",
                          ("acct-" + tid, tid, "cash", "Cash", "asset"))
                c.execute("INSERT INTO journal_entries (id,tenant_id,memo) VALUES (?,?,?)",
                          ("je-" + tid, tid, "memo-" + tid))
                c.execute("INSERT INTO journal_lines (entry_id,account_id,debit_cents) VALUES (?,?,?)",
                          ("je-" + tid, "acct-" + tid, 100))
        self.c = self.d.connect()
        self.tokens = {}
        for tid in ("tenant-alpha", "tenant-beta"):
            self.tokens[tid] = auth.new_session(self.c, "u-" + tid)

    def tearDown(self):
        self.c.close(); self.d.close(); self.td.cleanup()

    def test_session_identity_binds_exact_tenant_and_cross_tenant_token_invalid(self):
        a = auth.resolve_session(self.c, self.tokens["tenant-alpha"])
        b = auth.resolve_session(self.c, self.tokens["tenant-beta"])
        self.assertEqual(a["tenant_id"], "tenant-alpha"); self.assertEqual(b["tenant_id"], "tenant-beta")
        self.assertIsNone(auth.resolve_session(self.c, self.tokens["tenant-alpha"] + "x"))
        self.assertNotEqual(a["user_id"], b["user_id"])
        # explicit negative lookup: alpha user is not a member of beta
        self.assertIsNone(self.c.execute(
            "SELECT 1 FROM users WHERE id=? AND tenant_id=?", (a["user_id"], "tenant-beta")).fetchone())

    def test_exports_are_strictly_tenant_scoped_and_deterministic(self):
        ea = tl.export_tenant_data(self.c, "tenant-alpha")
        ea2 = tl.export_tenant_data(self.c, "tenant-alpha")
        eb = tl.export_tenant_data(self.c, "tenant-beta")
        self.assertEqual(ea["tenant_id"], "tenant-alpha"); self.assertEqual(eb["tenant_id"], "tenant-beta")
        self.assertEqual(ea["sha256"], ea2["sha256"])
        ja = json.dumps(ea["data"], sort_keys=True); jb = json.dumps(eb["data"], sort_keys=True)
        self.assertIn("job-tenant-alpha", ja); self.assertNotIn("job-tenant-beta", ja)
        self.assertIn("job-tenant-beta", jb); self.assertNotIn("job-tenant-alpha", jb)
        self.assertNotIn("tenant-beta@example.test", ja)
        self.assertNotIn("tenant-alpha@example.test", jb)
        self.assertEqual(ea["data"]["tenants"][0]["id"], "tenant-alpha")
        self.assertEqual(eb["data"]["tenants"][0]["id"], "tenant-beta")

    def test_tenant_erasure_does_not_touch_other_tenant_and_backup_restore_preserves_isolation(self):
        backup = self.d.backup_with_manifest(os.path.join(self.dir, "backup.db"))
        self.assertTrue(db.Database.verify_backup_manifest(backup["backup"], expected_schema_version=self.d.expected_version())["ok"])
        receipt = tl.erase_tenant_data(self.c, "tenant-beta", confirm_tenant_id="tenant-beta", requested_by="stage101-test")
        self.assertTrue(receipt["ok"])
        self.assertTrue(receipt["verified_absent"])
        self.assertNotIn("tenant_id", receipt)
        stored = self.c.execute("SELECT tenant_id_hash, receipt_sha256 FROM tenant_erasure_receipts WHERE id=?",
                                (receipt["receipt_id"],)).fetchone()
        self.assertEqual(tuple(stored), (receipt["tenant_id_hash"], receipt["receipt_sha256"]))
        self.assertEqual(receipt["tenant_id_hash"], "sha256:" + hashlib.sha256(b"tenant-beta").hexdigest())
        self.assertNotIn("tenant-beta", json.dumps(receipt))  # hash-only privacy receipt
        self.assertIsNone(self.c.execute("SELECT 1 FROM tenants WHERE id='tenant-beta'").fetchone())
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM tenants WHERE id='tenant-alpha'").fetchone())
        self.assertIsNotNone(self.c.execute("SELECT 1 FROM jobs WHERE id='job-tenant-alpha'").fetchone())
        self.assertIsNone(self.c.execute("SELECT 1 FROM jobs WHERE id='job-tenant-beta'").fetchone())
        # export of erased tenant must fail rather than leak alpha data
        with self.assertRaises(tl.TenantLifecycleError):
            tl.export_tenant_data(self.c, "tenant-beta")
        self.c.close()  # Quiesce readers before replacing the WAL database.
        restored = self.d.restore(backup["backup"], expected_schema_version=self.d.expected_version())
        self.assertTrue(restored["ok"])
        self.c = self.d.connect()
        self.assertEqual(sorted(r[0] for r in self.c.execute("SELECT id FROM tenants").fetchall()),
                         ["tenant-alpha", "tenant-beta"])
        ea = tl.export_tenant_data(self.c, "tenant-alpha"); eb = tl.export_tenant_data(self.c, "tenant-beta")
        self.assertEqual(ea["data"]["tenants"][0]["id"], "tenant-alpha")
        self.assertEqual(eb["data"]["tenants"][0]["id"], "tenant-beta")
        self.assertNotIn("tenant-beta", json.dumps(ea["data"]))

    def test_concurrent_tenant_writes_remain_isolated_and_durable(self):
        errors = []
        def worker(tid, n):
            try:
                for i in range(5):
                    with self.d.write_transaction() as c:
                        c.execute("INSERT INTO jobs (id,tenant_id,kind,status) VALUES (?,?,?,?)",
                                  (f"concurrent-{tid}-{i}", tid, "concurrency", "queued"))
            except Exception as exc:
                errors.append(str(exc))
        threads = [threading.Thread(target=worker, args=(t, 5)) for t in ("tenant-alpha", "tenant-beta")]
        [t.start() for t in threads]; [t.join() for t in threads]
        self.assertEqual(errors, [])
        for tid in ("tenant-alpha", "tenant-beta"):
            rows = self.c.execute("SELECT tenant_id, COUNT(*) FROM jobs WHERE kind='concurrency' AND tenant_id=? GROUP BY tenant_id", (tid,)).fetchall()
            self.assertEqual(len(rows), 1); self.assertEqual(rows[0][1], 5)
        integrated = tl.integrity_audit(self.c)
        self.assertTrue(integrated.get("ok", False))


if __name__ == "__main__":
    unittest.main()
