# Collaboration dispatch and lease identity

The worker selects one eligible queued work item, and the controller now receives
that exact ID. The controller never silently chooses another item when the
selection becomes unavailable. Controller callers that do not specify an ID
still select in queue order, restricted to the worker's persisted registered
capabilities. Low-level acquisition independently enforces capability authority.

Worker construction and execution validate claimed capabilities against the
authenticated registration. The handler is invoked only after the selected
work item, lease response and durable lease row agree on work/cycle identity.
The lease claim's check and insert are serialized with SQLite's immediate write
transaction where the caller has not already opened a transaction.

Local qualification uses disposable SQLite databases, deterministic work
ordering, synthetic handlers, no external calls or spend. It exercises the
actual worker, controller, lease and evidence paths, including a competing
claim and two independent database connections. The original false completion
was reproduced: a worker executed the selected engineering item but the
controller recorded completion for the older research item.

This change does not claim qualification of live AI workers or production
deployment, nor does it resolve all retry/recovery, budget atomicity or
evidence filesystem boundaries. Existing owner approval and independent
acceptance gates remain unchanged.
