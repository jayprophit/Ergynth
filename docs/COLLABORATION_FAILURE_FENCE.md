# Fenced collaboration worker failure cleanup

An expired handler can return after recovery has leased the same work to
another worker, or after the owner has cancelled the cycle. Previously, the
old worker's retry-limit cleanup directly set the work status to blocked,
overwriting the new assignment or emergency cancellation.

Failure cleanup now uses an immediate SQLite transaction and checks the
original work ID, tenant, lease token, fencing token, current registered worker,
lease liveness, generation, current assignment and non-terminal state. A stale
callback returns an explicit no-change status. Current callbacks atomically
requeue or block according to the existing retry limit and close their lease.
A matching local budget reservation, if present, is released only inside the
validated current-generation transition. An uncertain cleanup returns
`recovery_required` rather than claiming success.

The tests use disposable SQLite and synthetic handlers, including real expiry,
reassignment, emergency stop, incorrect fence/work/reservation identity,
current retries and idempotent release. No paid or external operation occurs.

This is not a general recovery or budget redesign: stale held reservations
need dedicated reconciliation, and success-side evidence/settlement atomicity
and other lease mutation methods remain separate qualification work.
