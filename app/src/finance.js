/* Polsia Free v1 — finance/DeFi reference taxonomy and hard guardrails.
   Knowledge only: this module defines what exists, NOT permission to trade it.
   Paper mode stays the default. Live actions need your own keys and a separate
   confirmation. Not financial advice; capital is at risk. */

export const ASSET_CLASSES = [
  { id: 'fiat', name: 'Fiat / Forex', examples: ['USD', 'GBP', 'EUR', 'JPY'], hours: '24/5' },
  { id: 'crypto', name: 'Crypto / tokens', examples: ['BTC', 'ETH', 'SOL'], hours: '24/7' },
  { id: 'stablecoin', name: 'Stablecoins', examples: ['USDC', 'USDT', 'DAI'], hours: '24/7' },
  { id: 'equity', name: 'Equities / shares', examples: ['AAPL', 'NVDA'], hours: 'exchange hours' },
  { id: 'bond', name: 'Bonds / fixed income', examples: ['gilts', 'corporate'], hours: 'exchange hours' },
  { id: 'derivative', name: 'Derivatives', examples: ['futures', 'perpetuals', 'options', 'CFDs'], hours: 'varies' },
  { id: 'tokenised', name: 'Tokenised / RWA', examples: ['tokenised bonds', 'property'], hours: '24/7 on-chain' }
];

export const MECHANISMS = [
  { id: 'smart-contract', env: 'on-chain', use: 'Swap/lend/borrow via ABI' },
  { id: 'mint-burn', env: 'on-chain', use: 'Create/redeem tokens or LP positions' },
  { id: 'staking', env: 'on-chain', use: 'Lock for PoS yield; automate reward claims' },
  { id: 'compounding', env: 'both', use: 'Reinvest yield into principal' },
  { id: 'lending', env: 'both', use: 'Supply to earn interest or borrow against collateral' },
  { id: 'flash-loan', env: 'on-chain', use: 'Borrow and repay in one block', allowed: false },
  { id: 'p2p', env: 'both', use: 'Direct trade via escrow or OTC' }
];

export const STRATEGY_CLASSES = [
  { id: 'scalping', risk: 'high' }, { id: 'spatial-arbitrage', risk: 'medium' },
  { id: 'triangular-arbitrage', risk: 'medium' }, { id: 'market-making', risk: 'medium' },
  { id: 'funding-rate-arbitrage', risk: 'medium' }, { id: 'dca', risk: 'low' },
  { id: 'grid', risk: 'medium' }, { id: 'trend', risk: 'medium' },
  { id: 'mean-reversion', risk: 'medium' }, { id: 'flash-arbitrage', risk: 'high', allowed: false },
  { id: 'mev-front-run', risk: 'illegal-harmful', allowed: false },
  { id: 'sandwich', risk: 'illegal-harmful', allowed: false }
];

export const PLATFORMS = [
  { id: 'uniswap', type: 'DEX', chain: 'Ethereum/L2' },
  { id: 'pancakeswap', type: 'DEX', chain: 'BNB Chain' },
  { id: 'curve', type: 'DEX', chain: 'multi' },
  { id: 'raydium-jupiter', type: 'DEX/aggregator', chain: 'Solana' },
  { id: 'dydx-hyperliquid', type: 'perp DEX', chain: 'on-chain' },
  { id: 'aave-compound', type: 'lending', chain: 'multi' },
  { id: 'binance-kraken-coinbase-bybit', type: 'CEX', chain: 'custodial' },
  { id: 'ibkr-alpaca-oanda-ig', type: 'TradFi broker', chain: 'regulated' }
];

export const INFRASTRUCTURE = [
  { id: 'oracles', examples: ['Chainlink'], use: 'External price/data feeds' },
  { id: 'rpc', examples: ['Alchemy', 'Infura', 'QuickNode', 'self-hosted'], use: 'Read chain state, broadcast tx' },
  { id: 'simulation', examples: ['Tenderly', 'Foundry'], use: 'Simulate before broadcasting', required: true },
  { id: 'private-mempool', examples: ['Flashbots', 'Jito'], use: 'MEV protection for your own orders' },
  { id: 'indexing', examples: ['The Graph'], use: 'Index contract events' }
];

/* Deterministic guardrails live OUTSIDE the AI model. */
export const GUARDRAILS = {
  killSwitch: true,
  maxDrawdownPct: 5,
  slippageTolerancePct: 0.5,
  maxPositionPct: 10,
  simulationBeforeBroadcast: true,
  humanConfirmLiveOrder: true,
  neverBorrow: true,
  neverFrontRun: true,
  neverFlashLoan: true,
  guaranteedReturns: false,
  commingleClientFunds: false,
  segregateClientFunds: true
};

const FLAG_KEY = 'pfv1_kill_switch_v1';

export function killSwitch(on) {
  try { localStorage.setItem(FLAG_KEY, on ? 'on' : 'off'); } catch { /* ignore */ }
  return on;
}
export function isKilled() {
  try { return localStorage.getItem(FLAG_KEY) === 'on'; } catch { return false; }
}
export function orderAllowed(order = {}) {
  if (isKilled()) return { ok: false, reason: 'kill-switch engaged' };
  if (order.mode !== 'paper' && !order.confirm) return { ok: false, reason: 'live order needs confirm' };
  if (order.strategy && STRATEGY_CLASSES.some(s => s.id === order.strategy && s.allowed === false)) {
    return { ok: false, reason: 'strategy excluded by safety policy' };
  }
  return { ok: true, reason: 'within guardrails' };
}

/* Deliberately NOT implemented, with reasons. */
export const EXCLUDED = [
  { id: 'mev-front-run-sandwich', reason: 'Manipulative and likely unlawful; harms other traders' },
  { id: 'flash-loan-arbitrage', reason: 'Uncollateralised leverage and atomic failure risk; not appropriate here' },
  { id: 'autonomous-live-compounding', reason: 'Irreversible reinvestment must be approved each time' },
  { id: 'autonomous-short-selling', reason: 'Unlimited loss; human gate required' },
  { id: 'guaranteed-returns', reason: 'A guarantee cannot be honestly made: all investment carries risk; promising it is a regulatory red flag' },
  { id: 'commingling-client-funds', reason: 'Client money must be segregated; using it for the operator\'s own trading is a conflict of interest and often unlawful' }
];

export const DISCLAIMER = 'Not financial advice. TradFi is regulated (FCA/SEC) and needs KYC/AML. DeFi needs your own keys. Capital is at risk.';

if (typeof window !== 'undefined') {
  window.PFV1_FINANCE = {
    ASSET_CLASSES, MECHANISMS, STRATEGY_CLASSES, PLATFORMS, INFRASTRUCTURE,
    GUARDRAILS, killSwitch, isKilled, orderAllowed, EXCLUDED, DISCLAIMER
  };
}
