/* Polsia Free v1 — CeFi / DeFi / CeDeFi reference registry.
   Knowledge and optional connection paths only. No KYC, no custody, no advice,
   no guaranteed returns. All keys stay with the person in the bridge env. */

export const CEFI = [
  { id: 'open-banking', name: 'Open Banking / instant payments', note: 'API account data and payments via the person\'s bank' },
  { id: 'credit-scoring', name: 'Algorithmic credit scoring', note: 'Regulated lending; not performed by this app' },
  { id: 'robo-advisory', name: 'Automated wealth management', note: 'Rebalancing/tax-loss harvesting; advisory rules apply' },
  { id: 'embedded-finance', name: 'Embedded finance', note: 'Payments/lending inside checkout flows' },
  { id: 'regtech', name: 'Fraud detection / RegTech', note: 'KYC/AML automation; not performed by this app' },
  { id: 'fractional', name: 'Fractional investing', note: 'Small increments of equities/property/bonds' }
];

export const DEFI = [
  { id: 'permissionless', name: 'Permissionless access', note: 'Wallet + internet; no credit file' },
  { id: 'settlement', name: '24/7 instant settlement', note: 'Seconds/minutes' },
  { id: 'composability', name: 'Programmable money', note: 'Money Legos; recorded, not auto-executed' },
  { id: 'transparency', name: 'Transparent ledgers', note: 'Real-time solvency verification' },
  { id: 'amm', name: 'Automated market makers', note: 'Pools replace order books' },
  { id: 'rwa', name: 'RWA tokenisation', note: 'Treasuries, commodities, property on-chain' }
];

export const CEDEFI = [
  { id: 'regulated-stablecoin', name: 'Regulated stablecoins', note: 'Fiat-backed, licensed issuer' },
  { id: 'tokenised-mmf', name: 'Tokenised money-market funds', note: 'On-chain shares of government debt' },
  { id: 'zk-compliance', name: 'Zero-knowledge compliance', note: 'Prove KYC/accredited status without exposing data; reference only' }
];

export const TRADEOFFS = [
  { feature: 'Custody', cefi: 'Regulated institution', defi: 'Self-custody / keys' },
  { feature: 'Intermediaries', cefi: 'Banks, processors, brokers', defi: 'Smart contracts' },
  { feature: 'Onboarding', cefi: 'KYC/AML', defi: 'Wallet only' },
  { feature: 'Protection', cefi: 'Statutory (e.g. FSCS)', defi: 'Irreversible; user bears risk' },
  { feature: 'Hours', cefi: 'Banking windows', defi: '24/7' },
  { feature: 'Transparency', cefi: 'Periodic audits', defi: 'Public real-time data' }
];

export const PRINCIPLES = [
  'This app performs no KYC and holds no custody of user funds',
  'DeFi transactions are irreversible; keys stay with the person',
  'No regulated or financial advice is given',
  'No feature is unlocked by a CeFi or DeFi account',
  'Optional integrations use the person\'s own env-held keys via the bridge',
  'No guaranteed returns, no commingling of client funds'
];

if (typeof window !== 'undefined') {
  window.PFV1_FINTECH = { CEFI, DEFI, CEDEFI, TRADEOFFS, PRINCIPLES };
}
