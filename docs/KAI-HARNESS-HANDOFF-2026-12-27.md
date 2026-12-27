# Ergynth — Kai parallel harness batch handoff (2026-12-27)

## Baseline and scope

Pinned upstream: `jayprophit/Ergynth` at `3d574d930777f1000aaa1adee406b52bd81fc97e7c8aa18e0973e0b1f68ca4f2`.
This is a separate development batch; do not overwrite concurrent main/Pi work.
Three ChatGPT implementation subagents ran in parallel with a coordinating integration agent. Files were partitioned by ownership and cross-reviewed. All work was local and offline for model inference; no external paid provider or Codespace was started. The current environment had a Python shell, but no authenticated Codespaces CLI. The GitHub connector was used for revision-pinned source access and publication.

## Delivered

- Tool boundary: bounded fail-closed JSON schema subset, strict canonical JSON, Event/callable cooperative cancellation, immutable schemas, sanitised failures, version-2 receipts bound to args/output/tenant/tool/job/revision/agent context. CRM and finance placeholder tools explicitly identify simulated output.
- Agent manager: serialised assignment; scoped approved-plan, step, capability and live-job/fence authority; reject unassigned, ambiguous, stale, disabled and other-tenant agents. Bound persisted payload/lease snapshot checked against approved step before any handler runs.
- Planner/jobs: atomic enqueue and linkage; atomic completion, assignment and dependent scheduling; current revision fencing, cancellation of obsolete running/queued work, bounded dead-job generations and recoverable completed-job gap. Strict receipt recomputation and matching full immutable context; no digest-only completion.
- Worker/API: authoritative grants rather than self-grant, checks full approved payload and fresh scope on cooperative cancellation, rejects public creation of plan.step jobs. Explicit stale lease versus cancellation status. Tests use actual local worker receipts, not forged digest strings.
- CI candidate: event-revision checkout (bounded ref deepen and fail closed); four isolated deterministic qualification matrix jobs with digest-backed log artefacts. See PR/branch for actual workflow availability and CI evidence. No production deployment was requested.

## Evidence

Run in an isolated local copy with POLSIA_PROFILE=standalone, POLSIA_PROVIDER=mock, POLSIA_LIVE_INFERENCE=0, POLSIA_ALLOW_PAID=0:
- Backend: 183/183 tests pass (155 baseline + 28 new).
- Four separate subprocess workstreams: tool boundary 7, agent manager 7, planner recovery 10, worker integration 4, all pass; start/end offsets in `verification/kai-harness-batch-2026-12-27/parallel.json`.
- Four real worker instances on independent SQLite connections each hold different leases, enter a controlled report handler concurrently at a barrier, emit receipts and reconcile plan/assignment completion. This is deterministic local concurrency, not live AI inference or multi-host lease qualification.
- Two independent concurrency cases repeated ten times each (20/20), reported by the agent-manager reviewer.
- `verification/kai-harness-batch-2026-12-27/SHA256SUMS` authenticates the saved local test logs and parallel summary. Those logs are test evidence, not an external provider receipt.
- Existing 590 requirement IDs/statuses preserved. No readiness or independent product acceptance increase is claimed.

## Remaining gates — next batch

1. Resolve atomic agent-policy revalidation at result commit (revocation between last check and job completion); transaction-aware fencing and idempotent tools before irreversible writes. Add adversarial regression for revocation/reassignment between handler return and result commit.
2. Bind plan approval to authenticated principal, tenant, revision and digest; trusted internal save_plan still defaults approved for existing callers. Add substantive, separately controlled acceptance of plan outputs rather than treating receipt consistency as semantic success.
3. Handle pre-upgrade unversioned plan.step jobs via explicit migration/recovery; they are fail-closed under stricter execution. Resolve terminal plan/blocked descendant lifecycle. Consider DB-level active assignment uniqueness after auditing legacy rows.
4. Replace placeholder CRM/finance read tools with real scoped business records. Qualify read-only tools before browser automation or privileged commands.
5. Expand standalone business workflow and browser pagination on controlled local fixture; then qualify real browser/tool integrations; do not label fixture-level inference as live.
6. Review all open licensing/provenance issues and remove remaining legacy product copy before release. Preserve MIT for qualifying original code and all third-party notices.
7. Verify remote PR checks at the precise published candidate SHA. If workflow writes are unavailable via the GitHub connector, apply the prepared workflow changes from the handoff patch only after review. Never lower quality thresholds or bypass branch protection. Merge/deploy only after applicable separate authorisation and checks.

Continue via Autonomous Engineering and Continuous Improvement Protocol v2.0: recover/orient → investigate/prioritise → plan/architect → execute → evaluate/improve → assure/verify → publish/release → observe/recover → learn/advance. Partition work by dependency/file ownership, durable worker output, independent cross-review, bounded retry, £0 additional expenditure, clean-pass publication on authorised development branches. Preserve all 590 canonical IDs and target 100% mapped, implemented and independently accepted. Reconfirm current main and the published branch before editing.
