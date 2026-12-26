# Continuation state (durable — every session is disposable)

## CURRENT STATUS (single source of truth in this file)

- Repository: **jayprophit/Ergynth** · product **Ergynth** (retired names: Engynth interim, Polsia legacy). Identity: `docs/IDENTITY.md`.
- Latest work: commit 097d3040 + this commit: **129 backend tests**, registry **235 requirements** (16 new standalone work packages POL-WP-051…066 registered, all NOT_STARTED; weighted % dropped because scope grew — not regression).
- Backend = Python stdlib only, schema v5, spend £0. Paid inference disabled unless live + allow-paid + finite ceiling + explicit price + DB-verified active reservation. Entitlements: `POLSIA_ENTITLEMENTS` JSON keyed `provider/model` or `provider/model#cred8` only (F120); ':free' only trusted on openrouter.ai.
- Findings F116/F118/F119/F120 IMPLEMENTED and tested this round. F117 NOT_STARTED (real upstream bindings). F115 PARTIAL (ownership/expiry/settlement + streaming accounting F087 open).
- POL-F102 remains PARTIAL: Genesis schemas corrected (task / choices[0].message.content); Aetherius ONE and Agent Bridge adapters are fixture-only HTTP contracts, not bound to ProgrammeControlStore / execution_contract.py.

## Next (dependency order)
1. **POL-F117 + WP-050**: isolated CI job checking out pinned upstreams (Genesis afe45f43, Aetherius ONE becb3e05, Agent Bridge 5c700d65); bind adapters to real Python classes; run the first integrated business workflow end-to-end (company → objective → durable tasks → plan → orchestration → Agent Bridge permissioned execution incl. plan/authorised execute/capture/verify/re-evaluate/finalise → verification → dashboard → interruption recovery), deterministic, non-financial.
2. **Standalone profile (WP-051/052)**: runtime profiles standalone|ecosystem|hybrid|offline; standalone must run with ecosystem repos absent; independent harness built on server/jobs.py, worker.py, providers.py, router.py; PWA + iPad optimisation (WP-057/058).
3. Business engines: CRM, commerce/invoicing, inventory/procurement, accounting statements, HR, planning, support, projects, analytics, assets, compliance.
4. Webhook receive + encrypted secrets; frontend F035–F044; pillar decomposition P01–P30 into measurable criteria with the 8-stage tracking scale (Specified → … → Complete).
5. Licensing: POL-LIC-010 original Ergynth design/copy, provenance, third-party model licences, trademark/domain clearance (POL-LIC-012).

## Rules
£0 extra spend; never present fixtures/mocks as live; preserve evidence/history/IDs; Stage 61 belongs to Aetherius ONE.
