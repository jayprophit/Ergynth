# Polsia remediation programme

Owner authorisation: 2026-12-26, remove technical blockers and limitations within existing security, preservation, third-party rights and zero additional spend constraints. Routine technical decisions are delegated; evidence gates remain mandatory.

| ID | Work package | Acceptance | State |
|---|---|---|---|
| POL-001 | Identity and tenant isolation | Server-enforced identity and cross-tenant denial tests | OPEN |
| POL-002 | Execution security | Mandatory authenticated bridge, scoped tools, isolated workers and adversarial tests | OPEN |
| POL-003 | Licensing | LIC-001 through LIC-007 resolved with provenance, notices and clean build | OPEN |
| POL-004 | Backend | Validated API and durable job lifecycle | OPEN |
| POL-005 | Persistence | Versioned schema, migrations, backup and restore tests | OPEN |
| POL-006 | Governance | Server-enforced approval and audit controls | OPEN |
| POL-007 | Genesis integration | Versioned adapter and end-to-end orchestration evidence | OPEN |
| POL-010 | Agent Bridge | Versioned tool contracts and isolation tests | OPEN |
| POL-011 | Knowledge preservation | Verify database digest, inspect privacy and provenance, test retrieval and recovery | OPEN |
| POL-039 | Harness | Reproducible tests, CI and independent evidence | OPEN |
| POL-040 | Requirements | Exhaustive inventory with stable IDs, dependencies and acceptance evidence | OPEN |

Execution order: preserve baseline; inventory source and rights; replace unverified assets; generate SBOM and notices; verify CI; implement security and backend; integrate shared services; test; independently verify. Never claim a registry or simulation is a live integration. No history rewrite or deletion of unique evidence without verified preservation. No automatic paid provider calls. This is an initial work register, not an exhaustive requirements inventory.
