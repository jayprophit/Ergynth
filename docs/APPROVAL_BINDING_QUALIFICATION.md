# Approval eligibility and persisted binding qualification

This local control-plane change keeps ordinary, finite JSON payload hashes
compatible with existing approvals. It does not send messages, execute external
actions, approve spending, or change owner approval requirements.

* Canonical payloads accept JSON types only, with string object keys, finite
  numbers and bounded nesting. The digest and persisted JSON are derived from
  the same canonical snapshot. A malformed, duplicate-key or digest-mismatched
  stored payload is not eligible for approval or consumption. Historical rows
  with the migration's placeholder `{}` but a different digest require a fresh,
  normally authorised approval; no historical digest or decision is rewritten.
* Approved and pending records expire, including during advisory eligibility
  reads. Malformed expiry timestamps fail closed. An expiry observed inside an
  existing caller transaction does not commit unrelated caller work.
* A registered delegation must still be active, scoped to the action and
  appropriate to its risk when eligibility is checked and when the approval
  is consumed. Revoked/expired grants do not authorise a first execution.
  Low-risk historical free-form delegation labels remain distinct from
  registered grant references. Inconsistent stored risk classification,
  missing approver or high-risk self-approval cannot pass eligibility.
* Advisory `check` returns false for malformed input. Atomic consumption
  repeats the exact stored-payload, expiry, delegation and requester checks; a
  local truthy string is not an approval decision.

The new regressions use synthetic engineering approval requests in disposable
SQLite databases. Existing approval HTTP lifecycle tests exercise the same
service entry points. This is a bounded control-plane qualification, not a
production reviewer, external-provider reconciliation, deployment, or
independent operational acceptance report.
