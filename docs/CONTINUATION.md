# Continuation state (durable — every session is disposable)

## CURRENT STATUS (single source of truth in this file)

- Repository: **jayprophit/Ergynth** · product **Ergynth** (retired names: Engynth interim, Polsia legacy). Identity: `docs/IDENTITY.md`.
- Latest work: commit 080a46bf + this commit: **149 backend tests**. WP-051 runtime profiles IMPLEMENTED (server/profiles.py: standalone/ecosystem/hybrid/offline; standalone disables ecosystem clients; offline blocks live inference). WP-051/WP-052 decomposed into testable sub-requirements (051e–g, 052a–n NOT_STARTED). F116/F118 tightened (no fallback on transport errors; exact SHA pins).
- Backend = Python stdlib only, schema v5, spend £0. Paid inference disabled unless live + allow-paid + finite ceiling + explicit price + DB-verified active reservation. Entitlements: `POLSIA_ENTITLEMENTS` JSON keyed `provider/model` or `provider/model#cred8` only (F120); ':free' only trusted on openrouter.ai.
- Findings F116/F118/F119/F120 IMPLEMENTED and tested this round. F117 NOT_STARTED (real upstream bindings). F115 PARTIAL (ownership/expiry/settlement + streaming accounting F087 open).
- POL-F102 remains PARTIAL: Genesis schemas corrected (task / choices[0].message.content); Aetherius ONE and Agent Bridge adapters are fixture-only HTTP contracts, not bound to ProgrammeControlStore / execution_contract.py.

- Runtime enforcement (WP-051d/g): providers gates now consult POLSIA_PROFILE — offline blocks external network inference (execute/execute_stream/infer/spend_allowed), permits local on-device inference with POLSIA_LIVE_INFERENCE=1; unknown profile fails closed. Worker inherits via providers.infer. Provider builder-level restriction remains PARTIAL (WP-051g). F116: empty Genesis agent result now raises instead of falling back.


- **WP-052a/b IMPLEMENTED** (this commit): `server/planner.py` — objective validation; versioned plan schema `ergynth.plan/1`; capability allowlist; measurable acceptance criteria per step; token/step/depth limits; dependency graph validation (unknown/none/self/cycles); governance fields (grant/permissions/roles) rejected; persistence via migration 006 (schema v6); idempotent `save_plan`; tenant-scoped `get_plan`; `decompose` enqueues only dependency-ready steps as durable jobs with idempotency keys; `complete_step` unblocks dependents, ignores duplicates, completes plan; `revise` stores validated new revision. spend_allowed now checks offline profile before free-tier classification.
- **Planner hardening (this commit)**: F121 revision-scoped job keys; F122 completion requires matching queued job + dependencies done + sha256 evidence digest; F124 company ownership + approved-only decomposition; F125 immutable plan_revisions + plan_step_events (migration 007, schema v7); F126 title/key/agent/criteria length + measurability limits. F123 remains PARTIAL (atomic step-update+enqueue not yet one transaction / no reconciliation sweep).
- **Next**: WP-052c–d (agent manager/coordinator), WP-052h (tool registry + permissions), WP-052j (verification), WP-052l (recovery), WP-052n (oversight), WP-055 first standalone workflow (research + operational planning), API routes + dashboard for plans, decomposition of remaining WPs, PWA/iPad, packaging, licensing.

## Next (dependency order — standalone first per revised priorities)
0. **WP-051e–g, WP-052a–n**: expose profile in API/UI; build the standalone agent harness (planner → decomposition → durable jobs → verification → recovery) using jobs/worker/providers/router only.
1. **POL-F117 + WP-050** (parallel, not a prerequisite): isolated CI job checking out pinned upstreams (Genesis afe45f43, Aetherius ONE becb3e05, Agent Bridge 5c700d65); bind adapters to real Python classes; run the first integrated business workflow end-to-end (company → objective → durable tasks → plan → orchestration → Agent Bridge permissioned execution incl. plan/authorised execute/capture/verify/re-evaluate/finalise → verification → dashboard → interruption recovery), deterministic, non-financial.
2. **Standalone profile (WP-051/052)**: runtime profiles standalone|ecosystem|hybrid|offline; standalone must run with ecosystem repos absent; independent harness built on server/jobs.py, worker.py, providers.py, router.py; PWA + iPad optimisation (WP-057/058).
3. Business engines: CRM, commerce/invoicing, inventory/procurement, accounting statements, HR, planning, support, projects, analytics, assets, compliance.
4. Webhook receive + encrypted secrets; frontend F035–F044; pillar decomposition P01–P30 into measurable criteria with the 8-stage tracking scale (Specified → … → Complete).
5. Licensing: POL-LIC-010 original Ergynth design/copy, provenance, third-party model licences, trademark/domain clearance (POL-LIC-012).


## Scope expansion (universal access + proactive business platform — registration only)
- Registered **POL-WP-067…081** (universal access engine: tools, browser automation, pagination/extraction, computer-use, terminal/code, filesystem/docs, GitHub/SWE, MCP/skills/plugins, cloud/VM, remote desktop/cross-device, credential vault, permission profiles, research engine, memory/recovery, integration qualification) and **POL-WP-082…101** (messaging gateway, business context graph, proactive intelligence, daily briefings, conversational scheduling, universal inbox, CRM, scheduling, invoicing/treasury/procurement, portals/quotations/contracts, meetings/voice, reputation/marketing, visual workflow designer + SDK, connector marketplace, structured research/crawling, governance/portability/audit, industry templates, billing/entitlements, forecasting, app/dashboard builder). All sub-requirements are NOT_STARTED — **nothing in these packages is implemented**.
- Registry now 590 requirements; the weighted % is diluted by this registration (scope grew from 260 to 590), not a regression. First implementation step per the directive: finish the standalone agent harness (WP-052c/d/h/j/l/n, worker plan.step handler), then universal tool engine (WP-067) / browser engine (WP-068).
- Architectural decision recorded: Ergynth Standalone has its own universal access engine; Agent Bridge, Genesis, Aetherius ONE, Pi-Agent are optional interchangeable adapters. Licensing: implement original interfaces; review third-party licences (e.g. fair-code) before reuse; no paid services.

## Rules
£0 extra spend; never present fixtures/mocks as live; preserve evidence/history/IDs; Stage 61 belongs to Aetherius ONE.
