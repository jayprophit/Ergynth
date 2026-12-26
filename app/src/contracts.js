/* Polsia Free v1 — smart-contract reference registry.
   Knowledge only. This app does NOT deploy, sign or execute smart contracts.
   Any on-chain action uses the person's own wallet and per-transaction approval
   through the bridge. Not legal advice. */

export const CONTRACT_MODELS = [
  {
    id: 'permissioned', name: 'Enterprise / permissioned',
    control: 'Single company or consortium',
    benefit: 'Internal efficiency, cost reduction, auditability',
    speed: 'high, low fixed fees', mutability: 'updatable / pausable by admins',
    examples: ['Hyperledger', 'R3 Corda']
  },
  {
    id: 'permissionless', name: 'Public / permissionless',
    control: 'Open to anyone; code/community governance',
    benefit: 'Trustless execution, censorship resistance, global access',
    speed: 'variable + gas fees', mutability: 'typically immutable',
    examples: ['Ethereum', 'Solana']
  }
];

export const PUBLIC_BENEFITS = [
  { id: 'trustless', note: 'Exchange without bank/lawyer/escrow intermediary' },
  { id: 'censorship-resistance', note: 'No single party can stop or alter the contract' },
  { id: 'composability', note: 'Money Legos; stacked in one transaction' },
  { id: 'global-access', note: 'Wallet + internet; no credit history needed' },
  { id: 'dao-governance', note: 'Community votes release funds automatically' },
  { id: 'fractional-ownership', note: 'Split high-value assets into tokens with payouts' }
];

export const ENTERPRISE_BENEFITS = [
  { id: 'reconciliation', note: 'Single shared source of truth replaces separate databases' },
  { id: 'compliance', note: 'KYC/AML rules in code + unalterable audit trail' },
  { id: 'instant-settlement', note: 'Seconds instead of T+2 clearing' },
  { id: 'supply-chain', note: 'IoT triggers release payment on verified delivery' },
  { id: 'back-office', note: 'Automated claims and payroll tasks' }
];

export const CROSS_SECTOR = [
  { id: 'royalties', note: 'Programmable resale royalties for creators' },
  { id: 'self-sovereign-identity', note: 'Prove a fact without exposing documents' },
  { id: 'escrow-milestones', note: 'Stage payments as project milestones are verified' },
  { id: 'dynamic-access', note: 'Tickets/licenses expire, transfer or adjust automatically' }
];

export const GUARDRAILS = {
  deployContracts: false,
  signTransactions: false,
  holdPrivateKeys: false,
  requiresPersonWallet: true,
  requiresPerTransactionApproval: true,
  auditBeforeInteraction: true,
  neverBypassCensorshipOrLaw: true
};

export const PRINCIPLES = [
  'Smart contracts are irreversible: code is law, mistakes are permanent',
  'The person owns the wallet and keys; this app never holds them',
  'On-chain interactions need per-transaction approval',
  'Audit a contract (honeypot, mint, liquidity locks, holder concentration) before any interaction',
  'Compliance and tax obligations remain with the person',
  'Nothing here is legal or financial advice'
];

if (typeof window !== 'undefined') {
  window.PFV1_CONTRACTS = {
    CONTRACT_MODELS, PUBLIC_BENEFITS, ENTERPRISE_BENEFITS, CROSS_SECTOR,
    GUARDRAILS, PRINCIPLES
  };
}
