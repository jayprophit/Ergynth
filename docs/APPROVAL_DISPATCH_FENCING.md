# Durable approval dispatch and attempt fencing

External approval execution is deliberately different from atomic internal
writes. `execute_external` and `resume_execution` now require an idle SQLite
connection, so their intent/attempt claim transaction owns its commit before
a callback is invoked. A caller-owned active transaction is refused without
consuming approval, dispatching, committing or rolling back caller work.
`execute_in_tx` remains the explicit internal-write entry point.

The callback may have crossed an external boundary even if its result is
uncertain. If it leaves an active transaction on the connection, finalisation
refuses to commit unrelated work and leaves the durable intent for operator
reconciliation.

The existing monotonically increasing `attempts` field is an exact callback
generation fence, requiring no schema migration. Both success and failure
updates require the same tenant, execution ID, running status and generation.
A stale callback from a reconciled and reissued attempt cannot set the newer
intent successful/uncertain or emit a completion/uncertainty event for it.
Both initial and resumed execution and same-key retries use the fence. The
provider idempotency key must still match the original intent binding before retry, and the only
retryable intent statuses are failed_unknown and reconcile_required. Failure
records retain exception type, not potentially sensitive provider exception
text.

These protections are for the local SQLite intent/audit boundary. They do not
guarantee exactly-once external effects: a stale invocation may already have
affected a provider, and operators must reconcile ambiguous outcomes using
the real provider's independently verified idempotency semantics. No real
provider, money, publishing, deployment or production operation was tested.

Regression tests use harmless local fixture callbacks, independent SQLite
connections, and deterministic events to hold an old attempt while a new
one runs. They reproduce both nested dispatch before durable commit and stale
success/failure overwrites; they also verify normal durable visibility and
preserve caller-owned local transactional execution.
