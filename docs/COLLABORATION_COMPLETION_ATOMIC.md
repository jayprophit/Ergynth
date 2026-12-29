# Atomic collaboration dispatch and completion

On the prior worker stack, SQLite completion committed the work and lease
before recording its evidence or review request. The worker also settled its
reservation separately. A failed evidence/outbox insert could therefore leave
a falsely completed item, and a successful controller API call could leave a
held reservation.

The authoritative controller now owns one immediate write transaction for
successful completion:

- Authenticate the exact current tenant/cycle/work/worker lease, token and
  fencing generation, and check the active assignment and current registered
  capability. Nested caller-owned transactions are rejected without being
  committed.
- Transition the work and lease, insert the unverified evidence reference and
  review outbox record, and settle its exact dispatch reservation, or roll
  everything back. A colliding review request key is rejected, not silently
  reused.
- Dispatch itself commits the lease, generation-specific reservation and
  dispatch receipt together. Retries use a different lease-specific key;
  manual budget APIs cannot create or settle controller-owned dispatch keys.
- Both HTTP completion routes and the legacy Python lease completion
  compatibility entrypoint require an explicit evidence reference and delegate
  to the same atomic operation; there is no state-only completion shortcut.
  The worker also flushes its artifact bytes before recording the reference.

The disposable SQLite tests inject actual evidence, review, settlement and
dispatch write failures; inspect durable state using an independent
connection; exercise two simultaneous completion callers; and test the real
worker and API paths. Existing lifecycle tests continue to assert rejection of
stale, expired, revoked and cancelled generations, now with explicit evidence
arguments. Their protected source change is visible and requires qualification
of the new candidate; historical attestation evidence is not reused.

## Limits

Evidence remains **unverified** until the existing independent acceptance
process succeeds. The artifact file itself is outside the database
transaction; an unreferenced file can remain after rollback or crash, and
filesystem directory durability/orphan collection needs separate
qualification. Legacy held reservations lacking a lease-generation binding fail
closed and require reconciliation; expired/revoked reservation recovery and
other lease mutation methods are separate work. No live providers, paid
operations, deployment or external attestation are exercised here.
