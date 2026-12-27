"""Genuine read-only MAT adapter qualification using vendored canonical MAT
records (Materials-Atlas-Table-Codex---MAT @ 9fe22a75...)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from server import api as api_mod, db, hive, hive_intelligence as HI, mat, providers, tools


class TestMatAdapter(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.m = mat.MatAdapter()

    def test_all_canonical_records_present_and_validated(self):
        recs = self.m.records()
        self.assertEqual(len(recs), 119)
        self.assertEqual(recs[0]["mat_id"], "MAT:0000")
        self.assertEqual(recs[-1]["mat_id"], "MAT:0118")
        bad = [r["mat_id"] for r in recs if not self.m.get(r["mat_id"])["validation"]["valid"]]
        self.assertEqual(bad, [])
        self.assertEqual(self.m.get("MAT:0000")["record"]["record_class"], "FOUNDATION_REFERENCE")

    def test_element_lookup_both_record_layouts(self):
        h = self.m.element("H")
        self.assertEqual(h["record"]["atomic_number"], 1)
        self.assertEqual(h["record"]["ionization"]["first"]["value"], 13.598434599702)
        self.assertEqual(h["validation"]["valid"], True)
        # MAT:0010+ uses canonical registry-record layout
        au = self.m.element(79)
        self.assertEqual(au["record"]["record_name"], "Gold")
        self.assertEqual(au["record"]["symbol"], "Au")
        self.assertEqual(au["provenance"]["record_layout"], "registry-record")
        neon = self.m.element("Neon")
        self.assertEqual(neon["record"]["atomic_number"], 10)
        self.assertEqual(neon["record"]["symbol"], "Ne")
        with self.assertRaises(mat.MatError):
            self.m.element("Unobtainium")

    def test_properties_units_provenance_and_missing_not_invented(self):
        props = self.m.properties("MAT:0001")
        ion = next(e for e in props["entries"] if e["path"] == "ionization.first")
        self.assertEqual(ion["unit"], "eV")
        self.assertEqual(ion["uncertainty"], 0.000000000012)
        self.assertEqual(ion["source_id"], "SRC-000005")
        neon = self.m.properties("MAT:0010")
        weights = [e for e in neon["entries"] if e["path"].endswith("atomic_weight")]
        self.assertEqual(weights[0]["value"], 20.1797)
        self.assertEqual(weights[0]["unit"], None)
        # null values remain null, not fabricated
        nulls = [e for e in neon["entries"] if e["path"].endswith("electronegativity")]
        self.assertIsNone(nulls[0]["value"])

    def test_search_sources_and_evidence(self):
        self.assertEqual([r["mat_id"] for r in self.m.search("lith")], ["MAT:0003"])
        self.assertEqual(self.m.search("gold", record_class="CHEMICAL_ELEMENT")[0]["mat_id"], "MAT:0079")
        with self.assertRaises(mat.MatError):
            self.m.search("x", record_class="NOT_A_CLASS")
        src = self.m.source("SRC-H-001")
        self.assertEqual(src["source"]["source_id"], "SRC-000005")
        self.assertEqual(src["provenance"]["repository"], mat.MAT_REPO)
        ev = self.m.evidence_receipt("MAT:0001")
        self.assertEqual(ev["schema"], "ergynth.mat.evidence/1")
        self.assertTrue(ev["record_digest"].startswith("sha256:"))
        self.assertEqual(self.m.get("MAT:9999") if False else None, None)
        with self.assertRaises(mat.MatError):
            self.m.get("MAT:9999")

    def test_controlled_sync_validates_remote_bytes(self):
        path = self.m.root / "records" / "0001-Hydrogen-H" / "data" / "structured" / "0001-Hydrogen-H.yaml"
        raw = path.read_bytes()
        seen = {}
        def opener(url):
            seen["url"] = url
            return raw
        out = self.m.sync_record("MAT:0001", opener=opener)
        self.assertEqual(out["provenance"]["retrieved_via"], "github-raw-pinned")
        self.assertIn(mat.MAT_REVISION, seen["url"])
        # wrong identity / oversized payload rejected
        bad = raw.replace(b'MAT:0001', b'MAT:0002', 1)
        with self.assertRaises(mat.MatError):
            self.m.sync_record("MAT:0001", revision="deadbeef", opener=lambda u: bad)
        with self.assertRaises(mat.MatError):
            self.m.sync_record("MAT:0001", revision="deadbeef", opener=lambda u: b"x" * 2_000_000)


class TestMatIntegration(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.d = db.Database(os.path.join(self._td.name, "mat.db"))
        self.d.migrate()
        self.api = api_mod.Api(self.d, auth_limit=1000)
        st, p = self.api.handle("POST", "/api/v1/auth/register",
                                {"email": "owner@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        self.token = p["data"]["token"]
        self.tenant = p["data"]["user"]["tenant_id"]
        self.c = self.d.connect()
        self.c.execute("INSERT INTO tenant_budgets (tenant_id, token_limit, usd_limit) VALUES (?, 200000, 10)",
                       (self.tenant,)); self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_mat_http_api(self):
        api = lambda method, path, body=None: self.api.handle(method, path, body, self.token, "t")
        st, d = api("GET", "/api/v1/mat/status")
        self.assertEqual(st, 200); self.assertEqual(d["data"]["records"], 119); self.assertTrue(d["data"]["read_only"])
        st, d = api("GET", "/api/v1/mat/records?q=lith")
        self.assertEqual(st, 200); self.assertEqual(d["data"][0]["mat_id"], "MAT:0003")
        st, d = api("GET", "/api/v1/mat/records/MAT:0001")
        self.assertEqual(st, 200); self.assertEqual(d["data"]["record"]["record_name"], "Hydrogen")
        st, d = api("GET", "/api/v1/mat/records/MAT:0001/properties")
        self.assertEqual(st, 200); self.assertTrue(any(e["path"] == "ionization.first" for e in d["data"]["entries"]))
        st, d = api("GET", "/api/v1/mat/elements/79")
        self.assertEqual(st, 200); self.assertEqual(d["data"]["record"]["symbol"], "Au")
        st, d = api("GET", "/api/v1/mat/records/MAT:0001/evidence")
        self.assertEqual(st, 200); self.assertTrue(d["data"]["record_digest"].startswith("sha256:"))
        st, d = api("GET", "/api/v1/mat/sources/SRC-H-001")
        self.assertEqual(st, 200); self.assertEqual(d["data"]["source"]["source_id"], "SRC-000005")
        st, e = api("GET", "/api/v1/mat/records/MAT:9999")
        self.assertEqual(st, 404)
        st, e = self.api.handle("GET", "/api/v1/mat/status", token=None, client="t")
        self.assertEqual(st, 401)

    def test_mat_tools_and_hive_research_agent(self):
        reg = tools.default_registry()
        res = reg.invoke("mat.lookup", {"mat_id": "MAT:0001"}, granted={"mat.read"}, tenant_id=self.tenant)
        self.assertEqual(res["output"]["record"]["record_name"], "Hydrogen")
        self.assertTrue(tools.verify_receipt(res, tenant_id=self.tenant, capability="mat.read",
                                             tool_name="mat.lookup", args={"mat_id": "MAT:0001"}))
        with self.assertRaises(tools.ToolError):
            reg.invoke("mat.lookup", {"mat_id": "MAT:0001"}, granted={"finance.read"}, tenant_id=self.tenant)
        # Hive research agent selects and executes MAT tool through the boundary
        hid = hive.identity(self.c, self.tenant)["hive_id"]
        agent = hive.register_agent(self.c, hid, "materials-researcher", "scientist", ["mat.read"], model="fixture")
        reply = json.dumps({"answer": "Hydrogen ionisation is 13.598 eV", "confidence": 0.9, "rationale": "MAT record",
                            "tool_calls": [{"tool": "mat.element", "args": {"identifier": "H"}}]})
        out = HI.run_agent(self.c, hid, agent["agent_id"], "Find Hydrogen ionisation energy",
                           provider=providers.MockProvider(reply=reply))
        self.assertTrue(out["simulated"])
        self.assertTrue(out["tool_results"][0]["ok"])
        element = out["tool_results"][0]["output"]["record"]
        self.assertEqual(element["record_name"], "Hydrogen")
        self.assertIn("mat.read", agent["capabilities"])


if __name__ == "__main__":
    unittest.main()
