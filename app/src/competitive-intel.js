/* Polsia Free v1 — competitive intelligence registry.
   Distilled from two independent research assessments supplied 11 and 24 Nov
   2026 about the commercial polsia.com platform and adjacent systems.

   This is knowledge and guardrails only: it connects to nothing, gates nothing,
   and copies no competitor code, assets, branding or proprietary prompts.
   Claims below are attributed to their published sources, not independently
   audited here. Nothing in this file is legal, tax or financial advice. */

export const SOURCES = [
  { id: 'business-assessment', date: '2026-11-11', kind: 'independent business assessment',
    note: 'Fees, founder-reported earnings, B2B contract-intelligence thesis, 90-day launch plan.' },
  { id: 'full-gap-research', date: '2026-11-24', kind: 'independent architecture research',
    note: ' Competitor landscape, deployment modes, 100-area checklist, benchmark targets, audit classifications.' },
  { id: 'polsia-public', kind: 'vendor documentation and terms',
    note: 'Advertised departments, public terms, GitHub README; vendor claims, independently unverified.' },
  { id: 'customer-feedback', kind: 'public reviews (Trustpilot snapshot 3.5/5, 482 reviews)',
    note: 'Self-selected reviews; categories deduplicated, frequency not measured.' }
];

/* Vendor terms as reported by the assessment — recorded so our differences are
   explicit. We do not implement revenue share, credits or payout holds. */
export const REPORTED_VENDOR_ECONOMICS = {
  paymentFeePercent: 3,
  advertisingFeePercent: 20,
  settlementDays: 31,
  payoutCap: 'none reported',
  reportedPlanPricesUsd: { free: 0, standard: 20, pro: 50, max: '100-200' },
  ourStance: 'No credits, no revenue share, no paid gates, no feature gates; user owns keys and funds.'
};

/* Reproducible scenario arithmetic from the business assessment. These are
   illustrative inputs, not forecasts; exclude VAT, discounts and costs. */
export const REVENUE_SCENARIO = {
  priceGbpPerMonth: 99,
  assumedOperatingMargin: 0.20,
  customersForOneMillionArr: 842,
  customersForOneMillionOperatingProfit: 4210,
  caveat: 'Illustrative only. Demand, pricing and retention are unvalidated.'
};

/* Deduplicated failure patterns from public feedback and our local answer.
   This is the most useful competitive signal: reliability beats more agents. */
export const FAILURE_PATTERNS = [
  { id: 'repeat-bug', reported: 'Same bug fixed repeatedly', localAnswer: 'Independent tests + regression detection' },
  { id: 'credits-for-fixes', reported: 'Credits consumed correcting agent mistakes', localAnswer: 'No credits; repairs logged as free fixes' },
  { id: 'false-complete', reported: 'Marked fixed but still broken', localAnswer: 'Evidence-based completion criteria, no self-certification' },
  { id: 'onboarding-stall', reported: 'Failed or stalled onboarding', localAnswer: 'Resumable onboarding with local state' },
  { id: 'delays', reported: 'Delayed projects', localAnswer: 'Deadlines, escalation, alternate owner' },
  { id: 'quality-variance', reported: 'Variable output quality', localAnswer: 'Local quality gates + human review' },
  { id: 'support', reported: 'Difficulty obtaining support', localAnswer: 'Diagnostics export + human escalation' },
  { id: 'commercial-uncertainty', reported: 'Uncertain commercial results', localAnswer: 'Validate demand before building; no invented metrics' },
  { id: 'over-intervention', reported: 'Excessive founder intervention', localAnswer: 'One-time remembered authorisation, sensitive actions re-ask' },
  { id: 'hard-to-extend', reported: 'Generated apps hard to extend', localAnswer: 'Portable repo + documented architecture' }
];

export const ADJACENT_PLATFORMS = {
  autonomousCompany: ['Paperclip', 'NanoCorp', 'Cofounder', 'Atoms', 'Soleur', 'Marblism', 'Sintra AI', 'Lindy', 'Relevance AI', 'Manus'],
  agentHarnesses: ['OpenClaw', 'Hermes Agent', 'Claude Code', 'Codex', 'OpenCode', 'OpenHands', 'Cline', 'Roo Code', 'Aider', 'Goose'],
  orchestration: ['LangGraph', 'CrewAI', 'Microsoft Agent Framework', 'AutoGen', 'Google ADK', 'OpenAI Agents SDK', 'MetaGPT', 'CAMEL', 'Semantic Kernel', 'Pydantic AI'],
  workflowAndErp: ['n8n', 'Make', 'Zapier', 'Activepieces', 'Node-RED', 'Temporal', 'Apache Airflow', 'Prefect', 'Odoo', 'ERPNext', 'Twenty', 'Mautic', 'Appsmith', 'Metabase'],
  knowledgeAndModels: ['Obsidian', 'Graphify', 'GraphRAG', 'Neo4j', 'Mem0', 'Letta', 'Qdrant', 'pgvector', 'Ollama', 'LM Studio', 'llama.cpp', 'vLLM', 'LiteLLM', 'OpenRouter', 'DSPy'],
  decentralised: ['Olas', 'Fetch.ai / ASI', 'SingularityNET', 'Bittensor', 'Akash', 'Golem', 'Nosana', 'io.net', 'IPFS', 'Filecoin', 'libp2p', 'Matrix', 'Hyperledger Fabric', 'Ethereum', 'Safe', 'Aragon', 'W3C DID', 'Verifiable Credentials', 'CometBFT', 'Automerge / Yjs']
};

/* Five deployment modes from one core. We currently run local/hybrid; the rest
   are reference, not provisioned. */
export const DEPLOYMENT_MODES = [
  { id: 'centralised-cloud', status: 'REFERENCE' },
  { id: 'self-hosted', status: 'REFERENCE' },
  { id: 'local-offline', status: 'LIVE' },
  { id: 'decentralised', status: 'REFERENCE' },
  { id: 'hybrid-federated', status: 'PARTIAL' }
];

/* Granular autonomy: an agent may be automatic for routine reversible work and
   still be gated for money, contracts, data or irreversible actions. */
export const AUTONOMY_LEVELS = [
  { id: 'observe', note: 'Read only; propose, never act' },
  { id: 'plan', note: 'Plan only; nothing runs until authorised' },
  { id: 'ask', note: 'Each outward action waits for approval' },
  { id: 'auto-reversible', note: 'Routine reversible work runs on remembered authorisation' },
  { id: 'auto-constrained', note: 'Automatic inside a declared budget and scope; sensitive actions re-ask' }
];

export const ALWAYS_ASK = ['payment', 'transfer', 'contract', 'publish', 'delete', 'permissions', 'deploy', 'sensitive-data'];

/* Research-proposed executive structure; departments may create specialists
   inside budget and permission bounds. No AI role may grant itself money or
   security powers, disable audit, or approve its own sensitive action. */
export const ORG_ROLES = [
  'CEO', 'COO', 'CTO', 'CFO', 'CMO', 'CIO', 'CISO', 'CPO', 'CSO', 'CRO', 'CHRO', 'Chief Scientist', 'Compliance Officer', 'Auditor'
];

export const ORG_HARD_LIMITS = [
  'No self-appointed financial permissions',
  'No overriding security restrictions',
  'No disabling or editing the audit trail',
  'No self-approval of sensitive actions',
  'Human owners retain legal responsibility'
];

/* Self-healing rules — the key differentiator identified in the research. */
export const RELIABILITY_RULES = [
  'Completion requires acceptance criteria, tests and evidence, never self-belief',
  'Bounded retry budget, then escalate to a different owner or a human',
  'Regressions are detected by independent tests before a fix is called done',
  'Durable tasks survive interruption and resume instead of restarting from zero',
  'Failed work returns to the board; repair is recorded, never hidden'
];

export const BENCHMARK_TARGETS = [
  { id: 'unauthorised-financial-actions', target: 'zero' },
  { id: 'cross-company-data-leakage', target: 'zero in security tests' },
  { id: 'duplicate-payment-execution', target: 'zero in retry tests' },
  { id: 'critical-workflow-recovery', target: '100% in defined failure scenarios' },
  { id: 'routine-task-completion', target: '>=95% on a defined benchmark' },
  { id: 'critical-security-vulnerabilities', target: 'zero known unresolved at release' },
  { id: 'external-actions-recorded', target: '100%' },
  { id: 'budget-limit-enforcement', target: '100% in policy tests' },
  { id: 'failed-deployment-recovery', target: 'tested automated rollback' },
  { id: 'offline-capability', target: 'defined core workflows remain available' },
  { id: 'data-portability', target: 'successful export and restoration' },
  { id: 'provider-independence', target: 'multiple interchangeable providers' }
];

/* The 10 audit classifications from the research. Visible status is never
   upgraded to "verified" without a passing test. */
export const AUDIT_CLASSIFICATIONS = ['Verified', 'Implemented', 'Partial', 'Unverified', 'Missing', 'Defective', 'Placeholder', 'Proposed', 'Redundant'];

export const REQUIREMENT_CHECKLIST = {
  areas: 100,
  note: 'Proposed assessment areas, not 100 confirmed defects. Use with the audit classifications.',
  status: 'REFERENCE'
};

/* Reference vertical from the business assessment. It is a possible customer
   business our app could help run, not a built product or a revenue claim. */
export const REFERENCE_VERTICAL = {
  id: 'contract-intelligence',
  name: 'B2B public-procurement opportunity intelligence',
  initialSegment: 'facilities management and commercial cleaning suppliers',
  dataSupply: 'EU ~800,000 notices/year, >EUR 815bn value; UK Find a Tender (per research)',
  product: ['discover and deduplicate notices', 'match to capabilities/geography', 'flag eligibility and missing evidence', 'source-linked bid-readiness report', 'deadline and renewal monitoring'],
  gate: 'Three businesses willing to commit to a paid pilot before major build',
  status: 'REFERENCE',
  warning: 'AI eligibility output is not a verified legal conclusion; preserve official sources and flag uncertainty.'
};

export const CONDUCT = [
  'Functional behaviour may be studied; proprietary implementation must not be copied',
  'Original branding and designs; document provenance and dependency licences',
  'Private customer data, prompts and credentials stay off-chain by default',
  'Decentralised compute does not imply decentralised governance; configure separately',
  'Blockchain is not mandatory for routine operations',
  'No guaranteed returns, no invented customers, revenue or testimonials',
  'Deterministic workflows handle predictable work; LLMs are used where they add value'
];

export function listTargets() { return BENCHMARK_TARGETS.slice(); }

if (typeof window !== 'undefined') {
  window.PFV1_INTEL = {
    SOURCES, REPORTED_VENDOR_ECONOMICS, REVENUE_SCENARIO, FAILURE_PATTERNS,
    ADJACENT_PLATFORMS, DEPLOYMENT_MODES, AUTONOMY_LEVELS, ALWAYS_ASK,
    ORG_ROLES, ORG_HARD_LIMITS, RELIABILITY_RULES, BENCHMARK_TARGETS,
    AUDIT_CLASSIFICATIONS, REQUIREMENT_CHECKLIST, REFERENCE_VERTICAL,
    CONDUCT, listTargets
  };
}
