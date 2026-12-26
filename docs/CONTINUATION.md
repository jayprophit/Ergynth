# Continuation state (durable — every session is disposable)

## CURRENT STATUS (single source of truth in this file)

- Repository: jayprophit/Polsia-free-v1-unlimited · working identity **Ergynth** (Polsia = legacy alias, `docs/IDENTITY.md`).
- Latest verified checkpoint: 58947b50 + the POL-F104–F109 remediation commit; **118 backend tests**; registry **204 requirements** (`docs/REQUIREMENTS.md`).
- Backend = Python stdlib only, schema v5, spend £0. Paid external inference disabled unless `POLSIA_LIVE_INFERENCE=1` + `POLSIA_ALLOW_PAID=1` + finite `POLSIA_MAX_SPEND_USD>0` + explicit `POLSIA_PRICE_PER_1K_USD>0`, and it requires a tenant-scoped durable reservation (F105). Local/mock inference is unpriced (F104).
- Fixes this round: F104 local pricing, F105 mandatory reservation, F106 non-finite limits, F107 empty consensus never agrees, F108 per-currency trial balance, F109 clean continuation file.

## Open — ordered next work
1. **POL-F102** ecosystem consumer adapters, revision-pinned: Genesis `afe45f43` (`genesis_model/server.py`, `aetherius_bridge.py`; endpoints /health /v1/models /v1/tools /v1/chat/completions /v1/agent), Aetherius ONE `becb3e05` (`harness/programme_control.py`: register/get, lease, heartbeat, complete w/ digests, expiry recovery, dependency scheduling, blockers — file-backed, not distributed), Agent Bridge `5c700d65` (`execution_contract.py`, `bridge.py`: receive→plan→execute→capture→verify→re-evaluate→checkpoint→finalise). Deterministic fixtures + negative tests + timeouts + idempotency + provenance. Consume, never duplicate; never expose Genesis research runtime to public tenants.
2. **Vertical execution path**: Studio → Core durable task → worker + router → Genesis (if configured) → Agent Bridge execution → verification → dashboard (status, results, receipts, errors, model provenance, cost). Label contract-tested / locally integrated / simulated / live.
3. Business engines: CRM, commerce/orders, inventory/procurement, planning, statements & multi-company, marketing, HR/workforce, support — deterministic rules + APIs + journey tests.
4. Webhook receive route + encrypted tenant secret store. 5. Frontend F035–F044 / F012b. 6. Pillar decomposition P01–P30, original Ergynth design/copy (POL-LIC-010 in progress), docs.

## Rules
£0 extra spend; no paid inference/financial action without owner authorisation; never present mocks as live; preserve evidence/history/IDs; Stage 61 belongs to Aetherius ONE (separate workstream).
