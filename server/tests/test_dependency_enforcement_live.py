"""Behavioural specification for Project Dependency Enforcement (Pi-authored spec test)."""
import sqlite3, unittest
from server import project_dependencies as pd


def make_db():
    c = sqlite3.connect(":memory:"); c.row_factory = sqlite3.Row
    c.executescript("""
    CREATE TABLE business_projects (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, status TEXT NOT NULL);
    CREATE TABLE project_dependencies (id TEXT PRIMARY KEY, tenant_id TEXT NOT NULL, project_id TEXT NOT NULL,
      depends_on_project_id TEXT NOT NULL, relation_type TEXT NOT NULL, created_by TEXT DEFAULT '', created_at TEXT DEFAULT '');
    """)
    rows = [("A","t1","in_progress"),("B","t1","in_progress"),("C","t1","in_progress"),("D","t1","in_progress"),
            ("E","t1","in_progress"),("C2","t2","delivered"),("F","t1","in_progress")]
    c.executemany("INSERT INTO business_projects VALUES (?,?,?)", rows)
    deps = [("d1","t1","A","B","requires"),("d2","t1","B","C","requires"),("d3","t1","A","D","informs"),
            ("d4","t1","E","Z","requires"),("d5","t1","F","D","informs")]
    c.executemany("INSERT INTO project_dependencies (id,tenant_id,project_id,depends_on_project_id,relation_type) VALUES (?,?,?,?,?)", deps)
    c.commit(); return c


class EnforcementDecisionTests(unittest.TestCase):
    def setUp(self): self.c = make_db()

    def test_advisory_reports_blockers_but_allows(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="advisory")
        self.assertEqual(out["mode"], "advisory"); self.assertTrue(out["allowed"])
        self.assertEqual(out["blocking"], [{"project_id": "B", "status": "in_progress"},
                                           {"project_id": "C", "status": "in_progress"}])
        self.assertIn("D", out["informational"]); self.assertNotIn("D", [x["project_id"] for x in out["blocking"]])
        self.assertTrue(out["reasons"])

    def test_enforced_blocks_on_incomplete_direct_and_transitive(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(len(out["blocking"]), 2)
        self.assertTrue(any("B" in r for r in out["reasons"]))

    def test_completed_prerequisites_release_project(self):
        self.c.execute("UPDATE business_projects SET status='delivered' WHERE tenant_id='t1' AND id IN ('B','C')"); self.c.commit()
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertTrue(out["allowed"]); self.assertEqual(out["blocking"], []); self.assertEqual(out["reasons"], [])

    def test_direct_complete_but_transitive_incomplete_blocks(self):
        self.c.execute("UPDATE business_projects SET status='complete' WHERE tenant_id='t1' AND id='B'"); self.c.commit()
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(out["blocking"], [{"project_id": "C", "status": "in_progress"}])

    def test_missing_prerequisite_project_is_blocking(self):
        out = pd.enforcement_decision(self.c, "t1", "E", mode="enforced")
        self.assertFalse(out["allowed"]); self.assertEqual(out["blocking"], [{"project_id": "Z", "status": "missing"}])

    def test_informational_only_is_non_blocking(self):
        out = pd.enforcement_decision(self.c, "t1", "F", mode="enforced")
        self.assertTrue(out["allowed"]); self.assertEqual(out["blocking"], []); self.assertEqual(out["informational"], ["D"])

    def test_cross_tenant_status_isolation(self):
        out = pd.enforcement_decision(self.c, "t1", "A", mode="enforced")
        self.assertFalse(out["allowed"])  # t2 delivered C must not influence t1
        self.assertEqual(out["blocking"], [{"project_id": "B", "status": "in_progress"}, {"project_id": "C", "status": "in_progress"}])

    def test_validation(self):
        with self.assertRaises(ValueError): pd.enforcement_decision(self.c, "t1", "A", mode="bogus")
        with self.assertRaises(LookupError): pd.enforcement_decision(self.c, "t1", "NOPE", mode="enforced")
        with self.assertRaises(ValueError): pd.enforcement_decision(self.c, "t1", "A", target_status="", mode="enforced")


if __name__ == "__main__": unittest.main()
