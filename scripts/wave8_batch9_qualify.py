#!/usr/bin/env python3
"""Wave 8 batch 9 live qualification: GitHub repository intelligence + controlled isolated repo development + containment report."""
import json, os, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
os.environ.setdefault("POLSIA_LIVE_INFERENCE", "1")
from server import auto_dev, containment, creation, db, dev_graph, knowledge as kn, predictive as pr, provider_manager as PM, repo_intel as ri


def main():
    ev = {"schema": "ergynth.wave8.batch9.repo-intelligence/1", "credential_value_recorded": False, "spend_gbp": 0}
    if not os.environ.get("OPENCODE_GO_API_KEY"):
        print(json.dumps({"ok": False, "error": "OPENCODE_GO_API_KEY not present"})); return 2
    td = tempfile.TemporaryDirectory()
    try:
        d = db.Database(os.path.join(td.name, "q.db")); d.migrate(); c = d.connect()
        c.execute("INSERT INTO tenants (id, name) VALUES ('tn_q','Q')"); c.commit()
        PM.add_connection(c, "tn_q", name="Go", kind="opencode_go", model="gpt-5.6-luna", key_env="OPENCODE_GO_API_KEY")
        ev["containment"] = containment.status()
        # 1. live GitHub import of Ergynth repository
        try:
            imp = ri.import_github(c, "tn_q", "jayprophit", "Ergynth", max_files=140)
            repo_id = imp["repository_id"]
            summary = imp["summary"]
            ev["repository_import"] = {
                "ok": True, "repository_id": repo_id, "provider": imp["summary"]["provider"],
                "commit_sha": imp["commit_sha"], "branch": imp["branch"], "licence": summary["licence"],
                "file_count": summary["file_count"], "languages": summary["languages"],
                "symbol_counts": summary["symbol_counts"],
                "syntax_aware_files": summary["analysis_modes"]["syntax-aware"][:20],
                "dependency_count": summary["dependency_count"], "test_files_count": len(summary["tests"]["test_files"]),
                "endpoints": summary["endpoints"][:10], "database_tables": summary["database_tables"][:10],
                "security_sensitive_files": summary["security_sensitive_files"][:15],
                "requirement_mapping_sample": summary["requirement_mapping"][:10],
                "gaps": {"missing_requirements_count": len(summary["gaps"]["missing_requirements"]),
                         "missing_requirements_sample": summary["gaps"]["missing_requirements"][:5],
                         "untested_components_count": len(summary["gaps"]["untested_components"]),
                         "security_sensitive_count": len(summary["gaps"]["security_sensitive_files"])},
                "documents_ingested_count": len(imp.get("documents_ingested", [])),
                "api_token_reference_used": imp.get("metadata", {}).get("api_token_reference_used", False),
                "limitations": summary["analysis_limitations"]}
        except Exception as exc:
            ev["repository_import"] = {"ok": False, "error": type(exc).__name__ + ": " + str(exc)[:600]}
            raise
        # 2. repository -> development graph integration
        proj = creation.create_project(c, "tn_q", "Imported Ergynth Graph", "Repository graph for imported Ergynth", kind="document", idempotency_key="b9-graph")
        gsync = ri.sync_to_graph(c, "tn_q", repo_id, proj["project_id"])
        g = dev_graph.get_graph(c, "tn_q", proj["project_id"])
        ev["graph_integration"] = {"ok": gsync["nodes_linked"] > 10, "project_id": proj["project_id"],
                                   "nodes_linked": gsync["nodes_linked"], "graph_node_count": len(g["nodes"]),
                                   "contains_repository_node": any(n["kind"] == "repository" for n in g["nodes"])}
        # 3. locate imported spec requirement and bounds
        blocks = kn.list_blocks(c, "tn_q", entity_type="requirement")
        spec_reqs = [b for b in blocks if "summarise_files" in (b.get("description") or "") and b.get("source_version")]
        if not spec_reqs:
            # Imported spec doc may not be in first docs batch; ingest from imported repo file map if available
            repo_detail = ri.get_repository(c, "tn_q", repo_id, include_files=True)
            fmap = {x["path"]: x for x in repo_detail["files"]}
            spec_path = next((p for p in fmap if p.endswith("docs/specs/summarise-files.md")), None)
            if spec_path:
                content = c.execute("SELECT content FROM repository_files WHERE repository_id=? AND path=?", (repo_id, spec_path)).fetchone()["content"]
                ing = kn.ingest_document(c, "tn_q", "summarise-files.md", content, title="Imported Summarise Files Spec")
                blocks = [b for b in ing["blocks"] if b["entity_type"] == "requirement"]
                spec_reqs = [b for b in blocks if "summarise_files" in (b.get("description") or "")]
                kn.sync_to_graph(c, "tn_q", proj["project_id"], document_id=ing["document"]["id"], create_tasks=True)
        spec_doc_id = spec_reqs[0]["document_id"]
        spec_blocks_all = kn.list_blocks(c, "tn_q", document_id=spec_doc_id)
        spec_blocks = [b for b in spec_blocks_all if b["entity_type"] in ("requirement", "acceptance_criteria", "constraint")]
        spec_blocks.sort(key=lambda b: (int((b["source_location"] or "line 0").split()[-1] or 0), b["name"]))
        spec_meta = {"requirement_blocks": [{"id": b["id"], "entity_type": b["entity_type"], "description": b["description"][:240], "source_location": b["source_location"]} for b in spec_blocks[:10]],
                     "source_document_ids": sorted({b["document_id"] for b in spec_reqs})}
        ev["requirement_extraction"] = spec_meta
        # 4. predictive plan for modifying imported repo source (advisory)
        target = "server/fullstack_templates.py"
        pred = pr.predict_change(c, "tn_q", proj["project_id"], "source_change", [target, "test_summarise.py"])
        ev["prediction"] = {"prediction_id": pred["prediction_id"], "risk": pred["predicted"]["risk"],
                            "recommended": pred["predicted"]["recommended_candidate"],
                            "alternatives": [a["candidate"] for a in pred["predicted"]["alternatives"]],
                            "authoritative": False}
        # 5. controlled self-development on isolated imported copy (not production repo)
        repo_detail = ri.get_repository(c, "tn_q", repo_id, include_files=True)
        content = c.execute("SELECT content FROM repository_files WHERE repository_id=? AND path=?", (repo_id, target)).fetchone()
        if content is None:
            raise RuntimeError("imported repository did not include " + target + " within max_files")
        baseline = {"fullstack_templates.py": content["content"].strip() + "\n",
                    "test_baseline.py": "import unittest\nimport fullstack_templates as ft\nclass T(unittest.TestCase):\n    def test_base(self):\n        self.assertIn('index.html', ft.generate_fullstack_files('D','i'))\n"}
        goal = ("Implement this specification in fullstack_templates.py. " +
                " ".join(b["description"] for b in spec_blocks[:10]) +
                " Add a unittest file test_summarise.py covering empty input, multiple files with UTF-8 bytes, and sorted paths, and preserve existing behaviour.")
        out = auto_dev.run_self_development(c, "tn_q", "Imported Repo Development", goal, baseline,
                                            model="gpt-5.6-luna", verifier_model="glm-5.3-flash",
                                            max_tool_steps=10, max_repairs=1)
        actual = pr.record_actual(c, "tn_q", pred["prediction_id"],
                                  {"passed": bool(out["implementation"]["tests_after"]["passed"]),
                                   "changed_paths": out["implementation"]["changed_paths"],
                                   "tokens_used": (out["implementation"].get("usage_total") or {}).get("total_tokens", 0)})
        diffs = out["implementation"]["diffs"]
        commit_manifest = {
            "prepared": True, "published": False,
            "publication_status": "prepared-local-qualification-only; no remote branch/PR created in this run",
            "branch": "ergynth/wave8-repository-dev", "base_commit": imp["commit_sha"],
            "files": [{"path": p, "before_sha256": d0.get("before_sha256"), "after_sha256": d0.get("after_sha256"),
                       "diff_preview": d0.get("diff", "")[:1500]} for p, d0 in diffs.items()],
            "tests": {k: out["implementation"]["tests_after"].get(k) for k in ("tests_run", "failures", "errors", "passed", "output_sha256")},
            "review": {k: out["verification"].get(k) for k in ("verified", "provider", "model", "independence_level", "shared_provider", "independence_claimed")},
            "rollback": out["rollback"]}
        ev["repository_development"] = {
            "ok": out["ok"], "workspace_project": out["project_id"], "source_repository": repo_id,
            "changed_paths": out["implementation"]["changed_paths"],
            "tests_after": commit_manifest["tests"],
            "verification": commit_manifest["review"],
            "rollback_verified": out["rollback"].get("verified"),
            "production_repository_modified": out["production_repository_modified"],
            "commit_manifest": commit_manifest,
            "prediction_evaluated": {"error": actual["error"], "actual": actual["actual"]},
            "trace": ["repository:%s@%s" % (repo_id, imp["commit_sha"][:12]),
                      "source_document:" + ",".join(spec_meta["source_document_ids"]),
                      "requirements:" + ",".join(b["id"] for b in spec_reqs[:3]),
                      "graph_project:" + proj["project_id"],
                      "workspace_project:" + out["project_id"],
                      "changed_files:" + ",".join(out["implementation"]["changed_paths"]),
                      "tests_passed:" + str(out["implementation"]["tests_after"]["passed"]),
                      "review_verified:" + str(out["verification"].get("verified")),
                      "publication:prepared_not_pushed"]}
        ev["ok"] = bool(ev["repository_import"]["ok"] and ev["graph_integration"]["ok"] and out["ok"])
    except Exception as exc:
        ev["error"] = type(exc).__name__ + ": " + str(exc)[:800]; ev["ok"] = False
    finally:
        td.cleanup()
    if "--write-evidence" in sys.argv:
        os.makedirs(os.path.join(ROOT, "docs", "evidence"), exist_ok=True)
        with open(os.path.join(ROOT, "docs", "evidence", "wave8-batch9-repo-intelligence.json"), "w") as fh:
            json.dump(ev, fh, indent=2); fh.write("\n")
    print(json.dumps(ev, indent=2))
    return 0 if ev.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
