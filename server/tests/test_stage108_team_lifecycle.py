"""Stage 108: migration 028 engineering-team tables lifecycle qualification.

Tenant scoping, export, erasure with hash-only receipt, backup/restore,
referential integrity, stale-lease worker recovery, concurrent worker activity
and credential redaction for team_agent_leases / team_agent_messages /
team_agent_memory.
"""
import json
import os
import tempfile
import threading
import time
import unittest

from server import db, engineering_teams as et, tenant_lifecycle as tl

NOW = "2026-01-01T00:00:00Z"


class TeamLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.td.name, "teams.db")
        self.d = db.Database(self.path)
        self.d.migrate()
        self.c = self.d.connect()
        with self.d.write_transaction() as c:
            for tid in ("t1", "t2"):
                c.execute("INSERT INTO tenants (id,name) VALUES (?,?)", (tid, tid.upper()))
                c.execute("INSERT INTO ai_team_runs (id,tenant_id,project_id,goal,status,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
                          ("run-" + tid, tid, "p1", "goal " + tid, "running", NOW, NOW))
                c.execute("INSERT INTO ai_team_tasks (id,run_id,tenant_id,idx,role,title,status,depends_on,worker_id) VALUES (?,?,?,?,?,?,?,?,?)",
                          ("task-" + tid, "run-" + tid, tid, 0, "backend_engineer", "implement", "running", "[]", "worker-" + tid))
                c.execute("INSERT INTO team_agent_leases (task_id,run_id,tenant_id,agent_role,worker_id,lease_id,acquired_at,heartbeat_at,expires_at,status) VALUES (?,?,?,?,?,?,?,?,?,?)",
                          ("task-" + tid, "run-" + tid, tid, "backend_engineer", "worker-" + tid, "lease-" + tid, NOW, NOW, time.time() - 5, "active"))
                c.execute("INSERT INTO team_agent_messages (id,run_id,tenant_id,from_role,to_role,kind,content,digest,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          ("msg-" + tid, "run-" + tid, tid, "backend_engineer", "test_engineer", "result", "content-marker-" + tid, "d" * 64, NOW))
                c.execute("INSERT INTO team_agent_memory (id,run_id,tenant_id,agent_role,scope,mem_key,value_json,digest,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          ("mem-priv-" + tid, "run-" + tid, tid, "backend_engineer", "private", "notes", json.dumps({"secret_note": "private-marker-" + tid}), "e" * 64, NOW))
                c.execute("INSERT INTO team_agent_memory (id,run_id,tenant_id,agent_role,scope,mem_key,value_json,digest,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                          ("mem-team-" + tid, "run-" + tid, tid, "backend_engineer", "team", "plan", json.dumps({"note": "team-marker-" + tid}), "e" * 64, NOW))

    def tearDown(self):
        self.c.close()
        self.d.close()
        self.td.cleanup()

    def test_migration_028_tables_present(self):
        names = {r[0] for r in self.c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("team_agent_leases", "team_agent_messages", "team_agent_memory"):
            self.assertIn(table, names)
        self.assertGreaterEqual(self.d.expected_version(), 28)

    def test_tenant_export_is_scoped_for_team_tables(self):
        exp = tl.export_tenant_data(self.c, "t1")
        self.assertEqual(exp["counts"].get("team_agent_leases"), 1)
        self.assertEqual(exp["counts"].get("team_agent_messages"), 1)
        self.assertEqual(exp["counts"].get("team_agent_memory"), 2)
        raw = json.dumps(exp["data"], sort_keys=True)
        for marker in ("task-t1", "msg-t1", "private-marker-t1", "team-marker-t1", "run-t1"):
            self.assertIn(marker, raw)
        for marker in ("task-t2", "msg-t2", "private-marker-t2", "team-marker-t2", "run-t2"):
            self.assertNotIn(marker, raw)

    def test_private_and_shared_memory_are_distinguishable_per_role(self):
        priv = self.c.execute(
            "SELECT agent_role,value_json FROM team_agent_memory WHERE tenant_id='t1' AND scope='private' AND agent_role='backend_engineer'").fetchall()
        self.assertEqual(len(priv), 1)
        other = self.c.execute(
            "SELECT COUNT(*) FROM team_agent_memory WHERE tenant_id='t1' AND scope='private' AND agent_role='test_engineer'").fetchone()[0]
        self.assertEqual(other, 0)
        team = self.c.execute("SELECT COUNT(*) FROM team_agent_memory WHERE tenant_id='t1' AND scope='team'").fetchone()[0]
        self.assertEqual(team, 1)

    def test_erasure_removes_only_target_tenant_and_receipt_is_hash_only(self):
        backup = self.d.backup_with_manifest(os.path.join(self.td.name, "backup.db"))
        receipt = tl.erase_tenant_data(self.c, "t2", confirm_tenant_id="t2", requested_by="stage108-test")
        self.assertTrue(receipt["ok"])
        for table in ("team_agent_leases", "team_agent_messages", "team_agent_memory"):
            self.assertIsNone(self.c.execute(f"SELECT 1 FROM {table} WHERE tenant_id='t2'").fetchone(), table)
            self.assertIsNotNone(self.c.execute(f"SELECT 1 FROM {table} WHERE tenant_id='t1'").fetchone(), table)
        receipt_json = json.dumps(receipt, sort_keys=True)
        for marker in ("private-marker-t2", "team-marker-t2", "content-marker-t2"):
            self.assertNotIn(marker, receipt_json)
        # hash-only tenant reference: raw tenant id not in the receipt
        self.assertNotIn('"t2"', receipt_json)
        self.assertTrue(self.d.restore(backup["backup"], expected_schema_version=self.d.expected_version())["ok"])
        c2 = self.d.connect()
        try:
            for table in ("team_agent_leases", "team_agent_messages", "team_agent_memory"):
                self.assertIsNotNone(c2.execute(f"SELECT 1 FROM {table} WHERE tenant_id='t2'").fetchone(), table)
            self.assertTrue(tl.integrity_audit(c2)["ok"])
        finally:
            c2.close()

    def test_foreign_tenant_rows_are_excluded_and_detected(self):
        with self.d.write_transaction() as c:
            c.execute("INSERT INTO team_agent_memory (id,run_id,tenant_id,agent_role,scope,mem_key,value_json,digest,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                      ("mem-ghost", "run-ghost", "ghost", "backend_engineer", "team", "k", "{}", "f" * 64, NOW))
        audit = tl.integrity_audit(self.c)
        self.assertFalse(audit["ok"])
        self.assertTrue(any(o["table"] == "team_agent_memory" for o in audit["tenant_orphans"]))
        with self.d.write_transaction() as c:
            c.execute("DELETE FROM team_agent_memory WHERE tenant_id='ghost'")
        self.assertTrue(tl.integrity_audit(self.c)["ok"])

    def test_stale_lease_recovery_is_tenant_scoped(self):
        rec = et.recover_stale_leases(self.c, "t2", now=time.time() + 1000)
        self.assertEqual(rec["recovered"], ["task-t2"])
        self.assertEqual(rec["count"], 1)
        self.assertEqual(self.c.execute("SELECT status FROM team_agent_leases WHERE task_id='task-t2'").fetchone()[0], "expired")
        self.assertEqual(self.c.execute("SELECT status FROM ai_team_tasks WHERE id='task-t2'").fetchone()[0], "pending")
        self.assertEqual(self.c.execute("SELECT status FROM team_agent_leases WHERE task_id='task-t1'").fetchone()[0], "active")
        self.assertEqual(self.c.execute("SELECT status FROM ai_team_tasks WHERE id='task-t1'").fetchone()[0], "running")

    def test_concurrent_worker_writes_remain_tenant_scoped(self):
        errors = []

        def worker(tenant, n):
            conn = db.Database(self.path).connect()
            try:
                for i in range(n):
                    et._record_message(conn, "run-" + tenant, tenant, "backend_engineer", "", "result", "%s-concurrent-%d" % (tenant, i))
            except Exception as exc:  # pragma: no cover
                errors.append(exc)
            finally:
                conn.close()

        threads = [threading.Thread(target=worker, args=("t1", 10)),
                   threading.Thread(target=worker, args=("t2", 10))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        for tenant in ("t1", "t2"):
            rows = self.c.execute("SELECT tenant_id,content FROM team_agent_messages WHERE content LIKE ?",
                                  (tenant + "-concurrent-%",)).fetchall()
            self.assertEqual(len(rows), 10)
            self.assertTrue(all(r["tenant_id"] == tenant for r in rows))

    def test_credentials_redacted_in_messages_and_memory(self):
        secret_a = "sk-abcdefghijklmnop1234"
        secret_b = "ghp_abcdefghijklmnopqrstuvwx123456"
        et._record_message(self.c, "run-t1", "t1", "backend_engineer", "", "result",
                           "use header Authorization: Bearer %s and %s" % (secret_a, secret_b))
        et._write_memory(self.c, "run-t1", "t1", "backend_engineer", "private", "creds",
                         {"api_key": secret_a, "nested": {"token": "Bearer " + "abcdefgh12345678"}})
        message = self.c.execute("SELECT content FROM team_agent_messages WHERE tenant_id='t1' ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        memory = self.c.execute("SELECT value_json FROM team_agent_memory WHERE mem_key='creds'").fetchone()[0]
        for blob in (message, memory):
            self.assertIn("[REDACTED]", blob)
            self.assertNotIn(secret_a, blob)
            self.assertNotIn(secret_b, blob)
            self.assertNotIn("abcdefgh12345678", blob)
        export = json.dumps(tl.export_tenant_data(self.c, "t1")["data"], sort_keys=True)
        self.assertNotIn(secret_a, export)
        self.assertNotIn(secret_b, export)

    def test_backup_restore_preserves_team_tables(self):
        backup = self.d.backup_with_manifest(os.path.join(self.td.name, "backup2.db"))
        with self.d.write_transaction() as c:
            c.execute("DELETE FROM team_agent_messages WHERE tenant_id='t1'")
        self.assertIsNone(self.c.execute("SELECT 1 FROM team_agent_messages WHERE tenant_id='t1'").fetchone())
        self.assertTrue(self.d.restore(backup["backup"], expected_schema_version=self.d.expected_version())["ok"])
        c2 = self.d.connect()
        try:
            self.assertIsNotNone(c2.execute("SELECT 1 FROM team_agent_messages WHERE tenant_id='t1'").fetchone())
            self.assertTrue(tl.integrity_audit(c2)["ok"])
        finally:
            c2.close()


if __name__ == "__main__":
    unittest.main()
