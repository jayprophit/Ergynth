# Explicit test execution inputs

`engineering.test_execute` now requires a nonempty, bounded
`include_paths` list identifying existing files/directories inside the authorised
workspace. The service does not silently copy the whole workspace. Missing
selection is rejected before checking isolation or spawning a child. Root,
missing, credential/state paths, symlink inputs, duplicate and overlapping
paths are rejected. Nested credential/state entries and symlinks are still
excluded in the copy as defence in depth.

Example: `{"argv":["python3","-m","unittest","discover","-s","tests","-p","test_*.py"],"include_paths":["src","tests"],"timeout_seconds":60}`.
The list is part of the request identity. Callers should select only the
approved inputs necessary for the bounded test package. Legacy clients that
do not supply the selection receive `input_selection_required`; no hidden
fallback is enabled.

Qualification requires a real bubblewrap test with network isolation and an
explicit selection result. A missing native sandbox remains a failed
qualification and cannot be reported as an executed successful test. A
timed-out spawned attempt is reported as executed but unverified, never as
proof of non-execution.

This addresses input selection, not distributed resource quotas or race-free
filesystem sealing. Those are separate security qualifications. The existing
owner/test execution gates remain in force.
