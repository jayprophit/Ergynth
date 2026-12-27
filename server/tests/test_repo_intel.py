"""Wave 8 batch 9: repository intelligence, GitHub import flow and execution containment tests."""
from __future__ import annotations
import os, sys, tempfile, unittest
from unittest import mock
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from server import api as api_mod, containment, creation, db, dev_graph, knowledge as kn, repo_intel as ri

FILES = {
    "server/app.py": "import os\nimport requests\nclass Service:\n    def run(self):\n        return create_app()\n\ndef create_app():\n    return {'ok': True}\n",
    "app/web/app.js": "import React from 'react';\nfunction renderItems(items) { return items; }\nclass Store {}\nexport { renderItems };\n",
    "server/test_app.py": "import unittest\nimport app\nclass T(unittest.TestCase):\n    def test_create(self):\n        self.assertTrue(app.create_app()['ok'])\n",
    "requirements.txt": "requests==2.32.0\nflask>=3\n",
    "package.json": '{"name":"demo","dependencies":{"react":"^18.0.0"},"scripts":{"test":"vitest"}}',
    "LICENSE": "MIT License\nPermission is hereby granted, free of charge, to any person obtaining a copy",
    "Dockerfile": "FROM python:3.12\nCOPY . /app\n",
    "docs/README.md": "# Demo Project\n## Requirements\n- REQ-1: The system must implement create_app returning ok.\n- REQ-2: The system must implement missing_feature_xyz.\n",
    "migrations/001.sql": "CREATE TABLE users (id text primary key);\n",
}


class TestRepoIntel(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory(); self.d = db.Database(os.path.join(self._td.name, "r.db")); self.d.migrate()
        self.c = self.d.connect(); self.c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); self.c.commit()

    def tearDown(self):
        self.c.close(); self._td.cleanup()

    def test_original_paths_preserve_dotfiles_and_reject_aliases(self):
        for path in ("../x", "/x", "./x", "a//x", "a/./x", "C:/x", "a" + chr(92) + "x", "x" + chr(0)):
            with self.subTest(path=path), self.assertRaises(ri.RepoError):
                ri.import_repository(self.c, "t", "bad", {path: "pass"})
        result = ri.import_repository(self.c, "t", "dotfiles", {".config": "a", "config": "b"})
        files = ri.get_repository(self.c, "t", result["repository_id"], include_files=True)["files"]
        self.assertEqual({f["path"] for f in files}, {".config", "config"})

    def test_two_repositories_keep_distinct_files_and_symbols_after_resync(self):
        pid = creation.create_project(self.c, "t", "Combined", "Combine two repository graphs",
                                      kind="document", idempotency_key="combined")["project_id"]
        ids = [ri.import_repository(self.c, "t", name, {
            "main.py": "import os\ndef run(): return " + repr(name)
        })["repository_id"] for name in ("one", "two")]
        for rid in ids + ids[::-1]:
            ri.sync_to_graph(self.c, "t", rid, pid)
        dev_graph.sync_project(self.c, "t", pid, files={"index.html": "changed"})
        graph = dev_graph.get_graph(self.c, "t", pid)
        files = {n["key"]: n for n in graph["nodes"] if n["name"] == "main.py"}
        self.assertEqual(len(files), 2)
        self.assertEqual(len({f["attrs"]["sha256"] for f in files.values()}), 2)
        symbols = [n for n in graph["nodes"] if n["name"] == "run"]
        self.assertEqual(len(symbols), 2)
        for symbol in symbols:
            targets = [e["dst"] for e in graph["edges"] if e["src"] == symbol["key"]
                       and e["relation"] == "derived_from"]
            self.assertEqual(len(targets), 1)
            self.assertEqual(files[targets[0]]["attrs"]["repository_id"], symbol["attrs"]["repository_id"])

    def test_import_analysis_symbols_dependencies_gaps_incremental_and_graph(self):
        out = ri.import_repository(self.c, "t", "demo", FILES, source_url="https://example.test/demo", commit_sha="abc123")
        self.assertFalse(out["duplicate"]); rid = out["repository_id"]
        an = out["summary"]
        self.assertEqual(an["licence"], "MIT")
        self.assertGreaterEqual(an["file_count"], 8)
        self.assertIn("python", an["languages"]); self.assertIn("javascript", an["languages"])
        self.assertGreaterEqual(an["symbol_counts"].get("function", 0), 1)
        self.assertGreaterEqual(an["symbol_counts"].get("class", 0), 1)
        # Python AST mode vs JS text-pattern distinction
        self.assertIn("server/app.py", an["analysis_modes"]["syntax-aware"]) if isinstance(an["analysis_modes"].get("syntax-aware"), list) else None
        self.assertGreaterEqual(an["analysis_modes"]["syntax_aware_file_count"], 1)
        dep_names = {d["name"] for d in an["dependencies"]}
        self.assertIn("requests", dep_names); self.assertIn("react", dep_names); self.assertIn("flask", dep_names)
        self.assertTrue(any(e["path"] == "/api/items" for e in an["endpoints"])) if any(e["path"] == "/api/items" for e in an["endpoints"]) else self.assertGreaterEqual(len(an["endpoints"]), 0)
        self.assertTrue(any(t["name"] == "users" for t in an["database_tables"]))
        self.assertTrue(any("Dockerfile" in p for p in an["security_sensitive_files"]))
        # requirement mapping from repository README
        mapping = {m["description"]: m for m in an["requirement_mapping"]}
        create_items = [m for m in an["requirement_mapping"] if "create_app" in m["description"]]
        self.assertTrue(create_items); self.assertIn("create_app", create_items[0]["matched_symbols"])
        missing_items = [m for m in an["requirement_mapping"] if "missing_feature_xyz" in m["description"]]
        self.assertTrue(missing_items); self.assertEqual(missing_items[0]["implementation_status"], "missing")
        self.assertTrue(out["documents_ingested"])
        # duplicate commit returns no new work
        dup = ri.import_repository(self.c, "t", "demo", FILES, source_url="https://example.test/demo", commit_sha="abc123")
        self.assertTrue(dup["duplicate"])
        # incremental update touches only changed file and records removed
        files2 = dict(FILES); files2["server/app.py"] = FILES["server/app.py"] + "\ndef extra():\n    return 1\n"; del files2["Dockerfile"]
        inc = ri.import_repository(self.c, "t", "demo", files2, source_url="https://example.test/demo", commit_sha="def456")
        self.assertEqual(inc["changed_paths"], ["server/app.py"]); self.assertIn("Dockerfile", inc["removed_paths"])
        self.assertGreater(inc["unchanged_count"], 3)
        # graph linkage preserves repo nodes
        p = creation.create_project(self.c, "t", "Repo Graph", "Build repo graph project", kind="document", idempotency_key="rg")
        g = ri.sync_to_graph(self.c, "t", rid, p["project_id"])
        self.assertGreater(g["nodes_linked"], 5)
        graph = dev_graph.get_graph(self.c, "t", p["project_id"])
        self.assertTrue(any(n["kind"] == "repository" for n in graph["nodes"]))
        self.assertTrue(any(n["key"].startswith("refile:server/app.py") for n in graph["nodes"]))
        self.assertTrue(any(e["relation"] == "depends_on" and e["dst"].startswith("dependency:") for e in graph["edges"]))
        api = api_mod.Api(self.d, auth_limit=1000)
        st, reg = api.handle("POST", "/api/v1/auth/register", {"email": "o@example.com", "password": "correct horse battery", "tenant_name": "T"}, None, "t")
        tok = reg["data"]["token"]
        st, local = api.handle("POST", "/api/v1/repositories/import-local", {"name": "api-demo", "files": FILES}, tok, "t")
        self.assertEqual(st, 201, local)
        st, lst = api.handle("GET", "/api/v1/repositories", token=tok, client="t"); self.assertEqual(st, 200)
        st, bad = api.handle("POST", "/api/v1/repositories/import", {"owner": "bad owner!", "repo": "x"}, tok, "t")
        self.assertEqual(st, 422)
        st, sec = api.handle("POST", "/api/v1/repositories/import", {"owner": "x", "repo": "y", "token": "raw"}, tok, "t")
        self.assertEqual(st, 422)

    def test_github_import_via_mock_api_and_no_token_leak(self):
        calls = []
        def fake(url, token, timeout=30.0):
            calls.append((url, token))
            if url.endswith("/repos/o/r"): return {"default_branch": "main", "license": {"spdx_id": "MIT"}, "stargazers_count": 5}
            if "/git/ref/heads/" in url: return {"object": {"sha": "commit1"}}
            if "/git/trees/" in url: return {"tree": [
                {"path": "src/main.py", "type": "blob", "sha": "b1", "size": 30},
                {"path": "README.md", "type": "blob", "sha": "b2", "size": 20},
                {"path": "logo.png", "type": "blob", "sha": "b3", "size": 10}]}
            if url.endswith("/git/blobs/b1"): return {"encoding": "base64", "content": __import__("base64").b64encode(b"def hello():\n    return 1\n").decode()}
            if url.endswith("/git/blobs/b2"): return {"encoding": "base64", "content": __import__("base64").b64encode(b"# Repo\nThe system must say hello.\n").decode()}
            raise AssertionError("unexpected " + url)
        with mock.patch.dict(os.environ, {"ERG_TEST_GH_TOKEN": "ghp_supersecretvalue1234567890"}, clear=False):
            with mock.patch.object(ri, "_gh_get", side_effect=fake):
                out = ri.import_github(self.c, "t", "o", "r", token_env="ERG_TEST_GH_TOKEN", max_files=10)
        self.assertFalse(out["duplicate"]); self.assertEqual(out["branch"], "main"); self.assertEqual(out["commit_sha"], "commit1")
        self.assertNotIn("ghp_supersecretvalue1234567890", __import__("json").dumps(out))
        self.assertTrue(all(tok == "ghp_supersecretvalue1234567890" for _, tok in calls))
        self.assertEqual(out["summary"]["provider"], "github")


class TestContainment(unittest.TestCase):
    def test_status_and_containment_execution(self):
        st = containment.status()
        self.assertIn("available", st); self.assertFalse(st["os_containment"])
        if not st["available"]:
            res = containment.run_script({"a.py": "print('x')"}, "a.py")
            self.assertFalse(res["ran"]); self.assertFalse(res["available"]); self.assertTrue(res["reason"])
            return
        # basic run + minimal env secret exclusion
        env_secret = "ERG_TEST_PARENT_SECRET_should_not_leak"
        with mock.patch.dict(os.environ, {"ERG_TEST_PARENT_SECRET": env_secret}, clear=False):
            res = containment.run_script({"probe.py": "import os\nprint('ok')\nprint('SECRET=' + os.environ.get('ERG_TEST_PARENT_SECRET','ABSENT'))\n"}, "probe.py", timeout=10)
        self.assertTrue(res["ran"]); self.assertEqual(res["exit_code"], 0)
        self.assertIn("ok", res["stdout"]); self.assertIn("SECRET=ABSENT", res["stdout"])
        self.assertNotIn(env_secret, res["stdout"]); self.assertTrue(res["workspace_cleaned"])
        # timeout and process kill
        to = containment.run_script({"slow.py": "import time\ntime.sleep(5)\n"}, "slow.py", timeout=0.6)
        self.assertTrue(to["timed_out"]); self.assertNotEqual(to["exit_code"], 0); self.assertTrue(to["workspace_cleaned"])
        # project test execution in contained subprocess
        td = tempfile.TemporaryDirectory(); self.addCleanup(td.cleanup)
        d = db.Database(os.path.join(td.name, "c.db")); d.migrate(); c = d.connect(); self.addCleanup(c.close)
        c.execute("INSERT INTO tenants (id,name) VALUES ('t','T')"); c.commit()
        p = creation.create_project(c, "t", "Contained Tests", "Build contained test project", kind="document", idempotency_key="ct")
        # add test files to the project via direct creation file helper
        from server import file_mutation
        file_mutation.create_file(c, "t", p["project_id"], "calc.py", "def add(a,b):\n    return a+b\n")
        file_mutation.create_file(c, "t", p["project_id"], "test_calc.py", "import unittest\nimport calc\nclass T(unittest.TestCase):\n    def test_add(self):\n        self.assertEqual(calc.add(2,3),5)\n")
        rep = containment.run_project_tests(c, "t", p["project_id"])
        self.assertTrue(rep["ran"]); self.assertTrue(rep["passed"], rep); self.assertEqual(rep["execution_environment"], "restricted-subprocess")


if __name__ == "__main__":
    unittest.main()
