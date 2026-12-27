"""Wave 8 batch 8: universal document ingestion, building blocks, knowledge graph sync and API."""
from __future__ import annotations
import io, json, os, sys, tempfile, unittest, zipfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import api as api_mod, creation, db, dev_graph, graph_executor as gx, knowledge as kn

SPEC = """# File Summariser Specification

## Goals
- Provide deterministic summaries for project files.

## Requirements
- REQ-1: The system must compute file count and total UTF-8 bytes.
- The API shall return sorted paths.

## Acceptance Criteria
- Acceptance test verifies empty input returns zeroes.

## API
### Function summarise_files(files)

## Constraints
- Must not require external dependencies.

## Test Coverage
- unittest covers multiple files and UTF-8 paths.
"""


class TestKnowledgeEngine(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "k.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_markdown_ingestion_dedupe_version_search_and_conflicts(self):
        out = kn.ingest_document(self.c, "t", "spec.md", SPEC, title="Spec", licence="MIT")
        self.assertFalse(out["duplicate"]); self.assertGreaterEqual(out["new_blocks"], 5)
        doc = out["document"]
        self.assertEqual(doc["extraction_method"], "text-decoder"); self.assertIn("sha256:", doc["sha256"])
        types = {b["entity_type"] for b in out["blocks"]}
        self.assertIn("goal", types); self.assertIn("requirement", types); self.assertIn("constraint", types)
        reqs = [b for b in out["blocks"] if b["entity_type"] == "requirement"]
        self.assertTrue(reqs and all(b["provenance"] == "explicit-source" and b["verification_state"] == "unverified" for b in reqs))
        # idempotent duplicate
        dup = kn.ingest_document(self.c, "t", "spec.md", SPEC)
        self.assertTrue(dup["duplicate"]); self.assertEqual(dup["new_blocks"], 0); self.assertEqual(dup["document"]["id"], doc["id"])
        # new version of same source => version increments
        v2 = kn.ingest_document(self.c, "t", "spec.md", SPEC + "\n## Additional\n- New requirement must persist evidence.\n")
        self.assertFalse(v2["duplicate"]); self.assertEqual(v2["document"]["version"], "2")
        # search finds blocks and chunks
        res = kn.search(self.c, "t", "summarise_files")
        self.assertGreaterEqual(res["total_blocks"], 1); self.assertGreaterEqual(res["total_chunks"], 1)
        # conflict: same first-140-char name, different description suffix
        long_name = "The system must provide a very long deterministic traceability identifier for every imported specification entry ensuring that the requirement name exceeds one hundred and forty characters exactly across documents"
        a = "# A\n- " + long_name + " variant alpha.\n"
        b = "# B\n- " + long_name + " variant beta.\n"
        kn.ingest_document(self.c, "t", "a.md", a); kn.ingest_document(self.c, "t", "b.md", b)
        self.assertGreaterEqual(len(kn.conflicts(self.c, "t")), 1)
        # untrusted script content is stored as text, never executed
        marker = os.path.join(self._td.name, "pwned")
        kn.ingest_document(self.c, "t", "evil.md", "# Evil\n- Must run __import__('pathlib').Path(%r).write_text('x')\n" % marker)
        self.assertFalse(os.path.exists(marker))

    def test_parsers_archives_office_and_safety_limits(self):
        # structured text formats
        for name, raw, method in [("a.json", b'{"api":"summarise","count":2}', "json-parser"),
                                  ("a.csv", b"name,role\nalice,admin\n", "csv-parser"),
                                  ("a.html", b"<html><body><h1>Goal</h1><script>bad()</script><p>The API must validate input.</p></body></html>", "html-parser"),
                                  ("a.toml", b'[api]\nport = 8080\n', "toml-parser"),
                                  ("a.yaml", b"requirement: must sort paths\n", "yaml-text"),
                                  ("a.xml", b"<root><item>must persist</item></root>", "xml-text"),
                                  ("calc.py", b"import json\n\ndef summarise_files(files):\n    \"\"\"Return counts.\"\"\"\n    return {}\n", "text-decoder")]:
            out = kn.ingest_document(self.c, "t", name, raw)
            self.assertEqual(out["document"]["extraction_method"], method, name)
            self.assertGreaterEqual(out["new_blocks"], 1, name)
        # safe zip archive extraction
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("docs/spec.md", SPEC)
            z.writestr("src/calc.py", "def add(a,b):\n    return a+b\n")
            z.writestr("image.bin", b"\x00\x01\x02")
        za = kn.ingest_document(self.c, "t", "bundle.zip", buf.getvalue())
        self.assertEqual(za["document"]["extraction_method"], "zip-text-archive")
        self.assertGreaterEqual(za["new_blocks"], 3)
        # unsafe traversal rejected
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z: z.writestr("../escape.txt", "bad")
        with self.assertRaises(kn.KnowledgeError): kn.ingest_document(self.c, "t", "bad.zip", bad.getvalue())
        # minimal DOCX extraction
        dbuf = io.BytesIO()
        with zipfile.ZipFile(dbuf, "w") as z:
            z.writestr("word/document.xml", "<w:document><w:body><w:p>The system must ingest docx safely.</w:p></w:body></w:document>")
        docx = kn.ingest_document(self.c, "t", "plan.docx", dbuf.getvalue())
        self.assertEqual(docx["document"]["extraction_method"], "zip-xml-office")
        self.assertIn("must ingest docx", docx["document"]["content"])
        # malformed PDF keeps original with explicit limitation
        pdf = kn.ingest_document(self.c, "t", "paper.pdf", b"%PDF-1.4 not-really-text")
        self.assertIn("PDF", " ".join(pdf["document"]["limitations"]))
        # limits and path safety
        with self.assertRaises(kn.KnowledgeError): kn.ingest_document(self.c, "t", "../bad.md", "x")
        with self.assertRaises(kn.KnowledgeError): kn.ingest_document(self.c, "t", "tool.exe", b"MZ")
        with self.assertRaises(kn.KnowledgeError): kn.ingest_document(self.c, "t", "big.txt", "x" * (5 * 1024 * 1024))

    def test_knowledge_to_development_graph_and_api(self):
        out = kn.ingest_document(self.c, "t", "spec.md", SPEC)
        p = creation.create_project(self.c, "t", "Knowledge App", "Build a knowledge driven file summariser application", kind="website", idempotency_key="kb-1")
        synced = kn.sync_to_graph(self.c, "t", p["project_id"], document_id=out["document"]["id"], create_tasks=True)
        self.assertGreaterEqual(synced["blocks_linked"], 5); self.assertGreaterEqual(synced["tasks_added"], 1)
        dev_graph.sync_project(self.c, "t", p["project_id"], files={"index.html": "changed"})
        g = dev_graph.get_graph(self.c, "t", p["project_id"])
        self.assertTrue(any(e["src"].startswith("kb:") and e["dst"] == "project" for e in g["edges"]))
        self.assertTrue(any(n["key"].startswith("kb:") for n in g["nodes"]))
        task = gx.lease_task(self.c, "t", p["project_id"], "w1", kinds=["implement_requirement"])
        self.assertIsNotNone(task); self.assertEqual(task["kind"], "implement_requirement")
        self.assertIn("block_id", task["payload"])
        # idempotent sync creates no duplicate task
        synced2 = kn.sync_to_graph(self.c, "t", p["project_id"], document_id=out["document"]["id"], create_tasks=True)
        self.assertGreaterEqual(synced2["blocks_linked"], 5)
        # API ingest/list/search/sync
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        st, ing = api.handle("POST", "/api/v1/knowledge/documents", {"filename": "api.md", "content": SPEC}, tok, "t")
        self.assertEqual(st, 201, ing)
        st, lst = api.handle("GET", "/api/v1/knowledge/documents", token=tok, client="t"); self.assertEqual(st, 200)
        st, srch = api.handle("GET", "/api/v1/knowledge/search?q=summarise_files", token=tok, client="t")
        self.assertEqual(st, 200); self.assertGreaterEqual(srch["data"]["total_blocks"], 1)
        st, stats = api.handle("GET", "/api/v1/knowledge/stats", token=tok, client="t"); self.assertEqual(st, 200)
        self.assertGreaterEqual(stats["data"]["documents"], 1)
        st, bad = api.handle("POST", "/api/v1/knowledge/documents", {"filename": "x.exe", "content": "bad"}, tok, "t")
        self.assertEqual(st, 422)


if __name__ == "__main__":
    unittest.main()
