# Hive Mind capability comparison (traceable inspection)

Inspected canonical repositories on 2026-12-27 via GitHub API/raw (no runtime
changes were made to the other repositories in this wave). The four Hive Minds
remain independent; no mandatory central controller exists.

| Project | Inspected revision | Observed independent Hive mechanisms | Gap / next qualification |
| --- | --- | --- | --- |
| Ergynth | `9b8dfd4a045987109273ab1584c3e5bcaa42caf5db4d3ae6cf997ebaa28ea0c8` (this wave adds `server/hive_intelligence.py`, `server/remote_workers.py`, migration 013) | `server/hive.py`: persistent identity + HMAC proofs/rotation, governance, memory, specialist agents, planning, durable tasks with leases/fencing/recovery, consensus/disagreement; `server/hive_intelligence.py`: provider-chain structured agent reasoning, tools, debate, verification, reflection; remote authenticated workers | Genuine live provider inference not yet executed (no authorised credential/local model available); remote worker protocol qualified in-process, not across deployed hosts |
| Genesis | `dd177e57d59465d0ebbe4fc74f25860f7e1f9c71` | `genesis_model/native_hive.py` (native Hive/Singular Mind/Smart Mesh: local-first model selection, blackboard with provenance, role collaboration, worktree leases, checkpoint/resume, consensus/minority, critics, recovery); `genesis_model/hive_knowledge.py` (typed SQLite knowledge graph); `genesis_model/agent_approval.py` | Independent execution not run in this Ergynth workspace; Genesis-Model absorbed paths present under `genesis_model/` and `migrations/genesis-model/`; needs its own CI-qualified provider/model run |
| Aetherius ONE | `7c3b79d8611445c3be421b2243bc432fe0d0b618dd91a854359b11108f605590` | `docs/HIVE_MIND_ARCHITECTURE.md` (dual Hive selection/handover boundaries); `harness/hive_mind_orchestrator.py` referenced (selection policy, delegation, budgets, recovery, consensus, handover); `harness/workers.py` + `harness/agent_bridge.py` worker contracts | Provider-neutral orchestration and Agent-Bridge-compatible worker contracts exist; live cross-project delegation not yet qualified; IDE-Workspace absorbed scope needs independent verification |
| Aetherius OS | `f3d4954771a1fbdb7f0c180afe04b4ecf3c221e0` | Large platform tree with `.agents/aetherius.md`, `apps/aetherius-cloud/worker` and `ai-gateway` Cloudflare workers, operating-system/application services | Hive Mind identity/governance independent implementation not located by this bounded inspection; README declares `NOT_RELEASABLE`; binary/ternary/quantum/hybrid computing targets remain architectural |
| Agent-Bridge (interoperability substrate, not a fifth product Hive) | `6dca7ad01f722fb0dd3c7a038e32d4ef76e42fcc` | `orchestrator.py` (durable task graph, worker capability index, leases/heartbeat, verification, evidence ledger, retry/fallback), `agents/protocol.py` (protocol registry including OPENAI_COMPATIBLE, OLLAMA_COMPATIBLE, MCP, A2A, JSON_RPC), `agents/discovery.py`, `compute/agent_message_bus.py` | Candidate transport/orchestration substrate for federation; Ergynth adapter remains contract-fixture only (`server/integration.py`) |

## Qualification boundary

- This table records inspection and existing mechanisms; it does **not** count
  another project's capability as implemented in Ergynth or mark any Hive Mind
  as production-ready/federated.
- Ergynth's own independent Hive Mind is qualified locally (262 backend tests,
  simulated inference labelled as such); genuine live provider inference is
  blocked on authorised credentials/local model availability.
- Cross-project federation, distributed cross-host Hive execution, Aetherius OS
  Hive qualification and MAT integration remain outstanding.

## Wave 3 update (2026-12-27)

- MAT canonical repository located and inspected: `jayprophit/Materials-Atlas-Table-Codex---MAT` @ `9fe22a75b11ebf0a19560d42a3957661fd851d09`. Ergynth now has a read-only MAT adapter (`server/mat.py`) with 119 validated canonical records, source registry, properties and evidence receipts.
- Ergynth federation protocol (`server/federation.py`, migration 014) qualified across two independent SQLite Hive databases: authenticated peers, capability exchange, scoped/revocable grants, delegation with duplicate prevention, receiver-local approval/budget enforcement, result verification and partition reconciliation.
- Deployed cross-project federation (Ergynth<->Genesis/Aetherius ONE/Aetherius OS) and independent Hive Mind qualification in those repositories remain outstanding.
