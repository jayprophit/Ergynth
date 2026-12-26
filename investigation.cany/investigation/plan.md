# Plan

1. [done] Study the brief, existing build and prior findings — Visual match is 100%; team, engines and 13 phases exist; two capability-registry gaps found.
2. [done] Register the seven orphan capabilities — browser, paginator, analytics, invoice, receipt, crypto and webhook now exist in CAPABILITIES with free defaults and local callCapability results; SOLO_CAPABILITIES no longer advertises dead ids.
3. [done] Add the local SQLite FTS5 / BM25 search capability — embeddings capability registered with a browser BM25-style fallback; bridge gained /api/search/query with a real in-memory FTS5 index and a Python test.
4. [done] Verify tests, build and visual check — 63/63 JS tests, 10/10 bridge tests, build succeeds, graphify updated, rebuild_check 100% at all three widths.
