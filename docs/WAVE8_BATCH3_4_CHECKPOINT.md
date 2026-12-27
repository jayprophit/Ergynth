# Wave 8 batch 3 + 4 durable checkpoint

Verified baseline on `main` after PR #18 and PR #19:

- Batch 3 PR #18 merged at `ab5cfacba53d47f1a6a0576e5f2c5004a1d6c6c3987b8aa176601ff45eb342c8`: genuine AI full-stack generation pipeline (`server/fullstack_ai.py`), live-qualified with OpenCode Go `gpt-5.6-luna` (23,165 tokens, cost 0). Generated architecture/backend/frontend/tests; 3 bounded repair attempts; contract/auth/tenant/CRUD/SQLite persistence passed; final tests 2/2 passed using deterministic contract fallback tests after model-generated tests remained unreliable (`tests_source=deterministic-contract-fallback`); live edit + restore rollback verified. Evidence: `docs/evidence/wave8-batch3-ai-fullstack.json`.
- Batch 4 PR #19 merged at `d1631991094ff1cb5c80f3702cb2d449e8266bc754bcf389d162afb0047adf33`: persistent adaptive development graph (`server/dev_graph.py`, migration `019_development_graph.sql`, schema v19). Tables `dev_graph_nodes`, `dev_graph_edges`, `dev_graph_events`; non-destructive sync preserving deactivated history; requirements/files/tests/components/roles/models/tasks/defects; typed relations; impact analysis and next-task proposals; APIs `GET /creation/projects/{id}/graph` and `POST /creation/projects/{id}/impact`; integrated with create/update/converse/restore/test; defects recorded on failed tests.
- **307 backend tests** local (2 iPad skips run on Linux CI); PR #19 checks **11/11 green**. Requirements remain 630 (weighted 27.8%, any-progress 40.5%). £0 additional spend.
- PR #18 `main` CI: backend/app/etc passed; deployed Playwright/Lighthouse were in progress when recorded.

Outstanding: update `docs/HANDOFF.json` and `docs/CONTINUATION.md` to include batches 3–4 (this file is an interim checkpoint); verify post-merge main CI for `d163199`; then continue with streaming/tool calling in `server/ai_runtime.py`, Hive AI teams/orchestrator configuration, document ingestion/building blocks, visual editor, GitHub import/publication, multi-host/browser execution, unified seven-project ecosystem build harness, acceptance audit.

Next exact actions: merge docs updates; implement `server/ingest.py` + migration for building blocks; extend `ai_runtime.chat_stream` using `providers.execute_stream`; add Hive team config/roles over `hive_intelligence.ProviderChain`.
