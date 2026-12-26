"""Local validation for the free SQLite FTS5 / BM25 search capability."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import server  # noqa: E402


DOCS = [
    {"id": "a", "title": "Team workflow", "text": "One team of roles works together on a shared task."},
    {"id": "b", "title": "Free services", "text": "Local SQLite FTS5 and BM25 rank documents without a paid API."},
    {"id": "c", "title": "Human oversight", "text": "Authorise once; sensitive actions still ask again."},
]


class TestSearchKnowledge(unittest.TestCase):
    def test_route_is_registered(self):
        self.assertIn("/api/search/query", server.ROUTES)
        self.assertEqual(server.ROUTES["/api/search/query"], server.search_knowledge)

    def test_empty_query_is_refused(self):
        self.assertFalse(server.search_knowledge({"query": "", "documents": DOCS})["ok"])

    def test_local_ranking_returns_a_hit(self):
        result = server.search_knowledge({"query": "SQLite BM25", "documents": DOCS, "limit": 5})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["indexed"], 3)
        self.assertGreaterEqual(len(result["data"]["hits"]), 1)
        self.assertIn("SQLite", result["output"])
        self.assertNotIn("sk-", result["output"])

    def test_no_documents_still_returns_a_clean_result(self):
        result = server.search_knowledge({"query": "anything"})
        self.assertTrue(result["ok"])
        self.assertEqual(result["data"]["hits"], [])


if __name__ == "__main__":
    unittest.main()
