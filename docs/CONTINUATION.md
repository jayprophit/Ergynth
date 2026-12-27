# Continuation state (durable — every session is disposable)

## CURRENT STATUS
- **WP-078a IMPLEMENTED** (schema v9, migration 009): approval centre core with risk classification, payload-digest binding (approval cannot be replayed for another action/payload/tenant), separation of duties, delegation label, TTL expiry, revocation. API + UI wiring (WP-078b) NOT_STARTED.
- Checkpoint `ea202a16` (PR #4 merged): fail-closed terminal execution unless an isolated runner is configured; hardened FS traversal (dirfd/no-follow, hard-link refusal); cross-tenant workspace binding tests. F123 now IMPLEMENTED per regression tests. Backend 195 tests; registry 590; HANDOFF.json reconciled.
- **WP-071/072 first slice (functional)**: `server/sandbox.py` workspace jail + argv-only allowlisted command runner + `fs.read`/`fs.write`/`terminal.run` tools (capability-gated, tenant workspace). 162 tests (1 skipped where OS forbids subprocess). Not yet: shell toolchains, containers, delete/search, WP-068/069, WP-055.
- Machine-readable handoff: `docs/HANDOFF.json` (baseline eff20df1, next packages WP-068/069/071/072, approval centre, WP-055).
- Main now includes **PR #2 merged** (merge commit 36394de2; candidate 9761c800): parallel harness remediation — strict tool input validation/cancellation/context-bound receipts, tenant-isolated atomic agent assignment, atomic job linkage/revision fencing/bounded retries/completed-job reconciliation, worker permission enforcement + immutable payload checks, 4-runner parallel qualification matrix. Local 183/183 tests; main CI 10/10 green including Lighthouse and deployed Playwright. Parallel workers exist as a CI job matrix (local runtime concurrency, not live third-party AI or multi-host).
- Repository **jayprophit/Ergynth** · product **Ergynth** (retired: Engynth, Polsia). Identity: `docs/IDENTITY.md`.
- **201 backend tests**, schema **v8**, spend **£0**. Metrics live only in the generated `docs/REQUIREMENTS.md` / `docs/requirements-history/`.
- Implemented: hardened backend/API, durable jobs + worker leases, provider catalogue + router, budget controls + entitlements (provider/model/credential), finance double-entry (currency-separated), runtime profiles with transport enforcement, validated planner (schema, governance rejection, graph, evidence-bound completion), decomposition into durable jobs, agent manager + coordinator, tool registry boundary (capability checks, tenant-bound evidence receipts, deterministic tools), worker `plan.step` handler, revision approval + obsolete-job cancellation + reconcile sweep, pinned fixture-level ecosystem clients (Genesis/Aetherius ONE/Agent Bridge — contract-tested only).

## Next (functional execution first — no further roadmap expansion)
1. WP-052d/l/n completion: parallel agent execution qualification, emergency stop/cancel, single-transaction plan step enqueue, richer verification engine.
2. WP-067 unified tool engine: richer typed schemas, timeouts/limits, sandboxing, plugin/licence registry. (WP-052h and WP-067 share `server/tools.py`.)
3. WP-068 browser automation & WP-069 pagination/extraction (real+fixture separation); WP-071 terminal & WP-072 filesystem only inside authorised sandboxes.
4. WP-055 first standalone business workflow (company research + operational planning) through API + dashboard, interruption recovery, ecosystem repos absent.
5. Remaining registered packages WP-074…101 — NOT_STARTED.

## Overlaps (single implementation, mapped IDs)
WP-052h ↔ WP-067 tools · WP-052i ↔ WP-074 MCP/plugins · WP-052e/f/g/l ↔ WP-080/083 memory/recovery · WP-052m ↔ WP-086 scheduling · WP-069/079 ↔ WP-096 research/pagination.

## Rules
£0 extra spend; no paid inference without explicit gates; never present fixtures/mocks as live; preserve IDs/evidence/history; Stage 61 belongs to Aetherius ONE.
