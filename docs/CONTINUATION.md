# Continuation state (durable — every session is disposable)

## CURRENT STATUS (single source of truth in this file)

- Repository: **jayprophit/Ergynth** · product name **Ergynth** · retired names: Engynth (interim), Polsia (legacy). Identity: `docs/IDENTITY.md`.
- Latest verified checkpoint: 905fbd29 (Engynth URLs) + this Ergynth rename commit; **121 backend tests**; registry **210 requirements** (`docs/REQUIREMENTS.md`); CI 10/10 on the previous commit, re-verified below.
- Backend = Python stdlib only, schema v5, spend £0. Paid external inference disabled unless live + `POLSIA_ALLOW_PAID=1` + finite `POLSIA_MAX_SPEND_USD>0` + explicit `POLSIA_PRICE_PER_1K_USD>0` + tenant reservation; billing class separate from location (free tiers/subscriptions need no paid opt-in); local/mock free.
- Fixes landed at 55c0b3d8: F110 reservation enforced at execute/execute_stream, F111 order-independent consensus, F112 billing classification.

## Open — ordered next work
1. **POL-F102** ecosystem consumer adapters (priority 1) — revision-pinned: Genesis `afe45f43`, Aetherius ONE `becb3e05`, Agent Bridge `5c700d65`, local models, authorised third-party providers; capability discovery, auth, timeouts, cancellation, recovery, idempotency, provenance; deterministic fixtures + negative tests.
2. **First autonomous business workflow** (priority 2): company → objective → durable tasks → model plan → orchestration → Agent Bridge permissions/tools → verify & record → dashboard progress/outputs/errors/cost → resume after interruption. Controlled, non-financial first.
3. Provider modes (priority 3): genesis, local, third-party, hybrid, hive, consensus, free-first, BYOK, fallback — billing/selection/availability configurable.
4. Business engines (priority 4): CRM, commerce/invoicing, inventory/procurement, accounting/reporting, HR, marketing, planning, support, projects, multi-company, analytics, assets, compliance — persistence, APIs, tenant isolation, journey tests.
5. Licensing/identity (priority 5): original design/copy (POL-LIC-010), per-file provenance, knowledge-db ownership/privacy audit, third-party model licences, cross-repo licence boundaries, historical Git object remediation, trademark/domain clearance (POL-LIC-012), controlled website migration.
6. Webhook receive route + encrypted secret store; frontend hardening F035–F044/F012b; pillar decomposition P01–P30.

## Rules
£0 extra spend; no paid inference/financial action without owner authorisation; never present mocks as live; preserve evidence/history/IDs; Stage 61 belongs to Aetherius ONE (separate workstream).
