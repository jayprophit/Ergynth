# Continuation state (durable — every session is disposable)

## CURRENT STATUS (single source of truth in this file)

- Repository: **jayprophit/Ergynth** · product **Ergynth** (retired: Engynth interim, Polsia legacy). Identity: `docs/IDENTITY.md`.
- Latest work: commit a04b1c8a (rename migration, 10/10 CI) + this commit: **128 backend tests**, registry regenerated in `docs/REQUIREMENTS.md`.
- Backend = Python stdlib only, schema v5, spend £0. Paid inference disabled unless live + `POLSIA_ALLOW_PAID=1` + finite `POLSIA_MAX_SPEND_USD>0` + explicit `POLSIA_PRICE_PER_1K_USD>0` + validated active reservation. Billing entitlement per provider/model/credential via `POLSIA_ENTITLEMENTS` JSON (`free_tier|subscription|included|paid|...`); unknown never free; local/mock free.
- POL-F102: contract adapters written (`server/integration.py`: Genesis `afe45f43`, Aetherius ONE `becb3e05`, Agent Bridge `5c700d65`; pins in `server/contracts/ecosystem_pins.json`), tested with deterministic fixtures only — **contract-tested, not live**.
- F113 sitemap URLs migrated; F114 entitlements scoped; F115 scope validated against a live reservation row (PARTIAL: streaming accounting F087 still open).

## Next (dependency order from the Stage-61 directive)
1. **POL-WP-050 first integrated workflow** (not started): company → objective → durable tasks → plan (Genesis or mock/authorised alt) → Aetherius ONE coordination client → Agent Bridge permissioned execution client → verification/persistence → dashboard (status, provenance, cost) → restart recovery; deterministic end-to-end test with fixture transports; tenant isolation; zero unauthorised spend. Controlled, non-financial.
2. Wire adapters into API/worker (real routes + dashboard data) — label contract-tested vs locally-integrated vs simulated vs live.
3. Business engines: CRM, commerce/invoicing, inventory/procurement, accounting statements/multi-company, HR, planning, support, projects, analytics, assets, compliance.
4. Webhook receive + encrypted secrets; frontend F035–F044/F012b; streaming budget accounting F087; pillar decomposition P01–P30.
5. Licensing: POL-LIC-010 original Ergynth design/copy, provenance audit, third-party model licences, trademark/domain clearance (POL-LIC-012).

## Rules
£0 extra spend; no paid inference without owner authorisation; never present fixtures/mocks as live; preserve evidence/history/IDs; Stage 61 belongs to Aetherius ONE.
