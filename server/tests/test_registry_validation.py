"""Registry consistency validation: authoritative totals, unique IDs, refs, lock."""
from __future__ import annotations
import copy, json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import api as api_mod, db, requirements as R


class TestRegistryValidation(unittest.TestCase):
    def setUp(self):
        self.reg = R.load_registry()

    def test_registry_and_lock_are_consistent(self):
        self.assertEqual(R.validate_registry(self.reg), [])
        ids = R.requirement_ids(self.reg)
        self.assertEqual(len(ids), len(set(ids)))
        lock = R.load_lock()
        self.assertIsNotNone(lock)
        self.assertEqual(lock["ids_sha256"], R.ids_digest(ids))
        self.assertGreaterEqual(len(ids), lock["original_preserved"])

    def test_unintentional_scope_change_is_detected(self):
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][-1]["requirements"].pop()
        fails = R.validate_registry(reg)
        self.assertTrue(any("registry scope changed" in f for f in fails), fails)

    def test_duplicate_unknown_status_and_unresolved_refs_rejected(self):
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][0]["requirements"].append(dict(reg["work_packages"][0]["requirements"][0]))
        self.assertTrue(any("duplicate id" in f for f in R.validate_registry(reg, check_lock=False)))
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][0]["requirements"][0]["status"] = "MADE_UP"
        self.assertTrue(any("unknown status" in f for f in R.validate_registry(reg, check_lock=False)))
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][0]["requirements"][0]["depends_on"] = "POL-DOES-NOT-EXIST"
        self.assertTrue(any("unresolved reference" in f for f in R.validate_registry(reg, check_lock=False)))
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][0]["requirements"][0]["parent"] = "POL-WP-002"
        self.assertEqual(R.validate_registry(reg, check_lock=False), [])
        reg = copy.deepcopy(self.reg)
        reg["work_packages"][1]["depends_on"] = [reg["work_packages"][2]["id"]]
        reg["work_packages"][2]["depends_on"] = [reg["work_packages"][1]["id"]]
        self.assertTrue(any("cycle" in f for f in R.validate_registry(reg, check_lock=False)))

    def test_api_summary_matches_registry_and_board_is_current(self):
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        d = db.Database(os.path.join(td.name, "r.db")); d.migrate()
        api = api_mod.Api(d, auth_limit=1000)
        st, p = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.assertEqual(st, 201)
        st, out = api.handle("GET", "/api/v1/requirements/summary", token=p["data"]["token"], client="t")
        self.assertEqual(st, 200)
        expected = R.summary(self.reg)
        self.assertEqual(out["data"], expected)
        board = open(os.path.join(R.ROOT, "docs", "REQUIREMENTS.md"), encoding="utf8").read()
        self.assertIn("**Registered requirements: %d " % expected["total"], board)
        self.assertIn("| %s | %d |" % ("IMPLEMENTED", expected["statuses"].get("IMPLEMENTED", 0)), board)


if __name__ == "__main__":
    unittest.main()
