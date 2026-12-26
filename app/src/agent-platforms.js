/* Polsia Free v1 — AI agent platform landscape reference.
   Competitor/market knowledge only. No platform is "connected" without the
   person's own account or keys, and no feature is gated by any of them. */

export const CENTRALISED = [
  { id: 'polsia', note: 'Autonomous company builder; hosted, subscription + fees' },
  { id: 'nanocorp', note: 'Public live feed + revenue dashboard; flat fee + withdrawal %' },
  { id: 'willo', note: 'Flat monthly, no revenue share, human approval gates' },
  { id: 'brainer-ceo', note: 'AI CEO + six departments' },
  { id: 'cofounder-co', note: 'Managed stack + approval gates before risky actions' },
  { id: 'launchyard', note: 'Ecommerce/micro-SaaS/ads; refunds credits for agent errors' },
  { id: 'sistava', note: 'AI employees in your existing channels' },
  { id: 'marblism', note: 'Flat-rate AI employees incl. phone answering' },
  { id: 'vybe', note: 'Enterprise Slack-native, SOC2/SSO/RBAC, audit logs' }
];

export const DECENTRALISED = [
  { id: 'virtuals', note: 'Tokenised co-owned agents with wallets/payment cards; on-chain revenue' },
  { id: 'olas-autonolas', note: 'Agent app store (Pearl); agents buy/sell labour on-chain' },
  { id: 'fetch-ai', note: 'Agentverse marketplace; economic agents negotiate and transact' },
  { id: 'elizaos', note: 'Open-source AI OS; self-sovereign agents, treasuries, social, DAO' },
  { id: 'cyreneai', note: 'Zero-trust, wallet auth, multi-agent workflows' },
  { id: 'paperclip', note: 'Open-source company-scoped control plane, self-hosted' },
  { id: 'agent-zero', note: 'Self-hosted agent framework, private servers' }
];

export const TRADEOFFS = [
  { feature: 'Setup', centralised: 'No-code; minutes', decentralised: 'Technical; wallets/tokens/self-hosting' },
  { feature: 'Payments', centralised: 'Fiat (Stripe/ads)', decentralised: 'On-chain wallets + contracts' },
  { feature: 'Ownership', centralised: 'Vendor servers, fees, terms', decentralised: 'Your keys/servers' },
  { feature: 'Best for', centralised: 'Non-technical solo founders', decentralised: 'Web3 builders, DAOs, developers' }
];

/* Patterns we already implement, so these platforms are references, not gaps. */
export const COVERED_PATTERNS = [
  'role-based team + swappable engines',
  '13-phase REA loop + human gate',
  'A2A language on the shared bus',
  'decision register + audit log',
  'public read-only live feed',
  'local treasury with paper-first trades',
  'per-transaction confirmation for irreversible actions',
  'self-hosted static app (no vendor lock-in)',
  'free-first capability registry'
];

/* The one genuinely new pattern from this landscape. */
export const AGENT_COMMERCE = {
  id: 'agent-to-agent-labour',
  note: 'Olas/Fetch model: agents offer and buy discrete labour from one another',
  ourStatus: 'reference only',
  requirements: ['agent identity', 'service catalogue', 'offer/accept protocol', 'settlement via person-owned keys', 'reputation record'],
  allowed: false,
  reason: 'Autonomous economic contracting needs identity, settlement and legal clarity not present here'
};

export const PRINCIPLES = [
  'No competitor platform is required to use this app',
  'No credentials, wallets or tokens from these platforms are stored here',
  'Centralised convenience and decentralised sovereignty are both valid; we stay local-first',
  'Agent-to-agent commerce is recorded as knowledge, not executed',
  'Enterprise certifications (SOC2/SSO) are organisational, not claimed by this build'
];

export const DISCLAIMER = 'Market reference only. Not an endorsement, integration or recommendation.';

if (typeof window !== 'undefined') {
  window.PFV1_AGENT_PLATFORMS = {
    CENTRALISED, DECENTRALISED, TRADEOFFS, COVERED_PATTERNS,
    AGENT_COMMERCE, PRINCIPLES, DISCLAIMER
  };
}
