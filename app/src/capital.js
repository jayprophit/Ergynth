/* Polsia Free v1 — capital allocation, sizing and institutional-method reference.
   This is knowledge + deterministic guardrails, NOT an instruction to trade.
   Paper mode default. No guarantees. No client-fund pooling. Not advice. */

export const ALLOCATION_RULES = [
  { id: '10-90', name: '10/90 barbell', domain: 'trading', safe: 90, risk: 10, note: 'Core in low-risk yield, small asymmetric sleeve' },
  { id: '10-20-30-40', name: 'Pyramiding', domain: 'position sizing', tranches: [10, 20, 30, 40], note: 'Scale in on confirmation; invert to scale out' },
  { id: '1-2-percent', name: '1-2% risk rule', domain: 'risk', maxRiskPct: 2, note: 'Max equity risk per trade via entry-to-stop distance' },
  { id: '50-30-20', name: 'Personal cash flow', domain: 'personal', needs: 50, wants: 30, savings: 20 },
  { id: '80-20', name: 'Pareto', domain: 'business/trading', note: 'Prune bottom strategies; focus top 20%' },
  { id: '70-20-10', name: 'Corporate treasury', domain: 'business', ops: 70, reserve: 20, distribution: 10 },
  { id: 'runway', name: '3-6 month runway', domain: 'personal/business', months: [3, 6], note: 'Liquid cash before risk capital' }
];

export const STRATEGY_METHODS = [
  { id: 'mean-reversion', family: 'quantitative', note: 'Bollinger/RSI/z-score' },
  { id: 'trend-momentum', family: 'quantitative', note: 'MA crossover, MACD, ADX' },
  { id: 'stat-arb-pairs', family: 'relative-value', note: 'Correlated pair spread divergence/convergence' },
  { id: 'grid', family: 'market-structure', note: 'Laddered limit orders in ranges' },
  { id: 'twap-vwap', family: 'execution', note: 'Slice large orders to reduce slippage' },
  { id: 'sentiment-event', family: 'information', note: 'News/filings NLP; latency-sensitive' },
  { id: 'liquidity-provision', family: 'yield', note: 'DEX fees vs impermanent loss' },
  { id: 'delta-neutral', family: 'yield', note: 'Spot + short hedge to farm yield' },
  { id: 'options-wheel', family: 'yield', note: 'Cash-secured puts then covered calls' },
  { id: 'basis-carry', family: 'relative-value', note: 'Spot vs dated futures spread' },
  { id: 'restaking-yield-tokenisation', family: 'yield', note: 'PT/YT split; fixed vs speculative yield' }
];

export const CAPITAL_PRACTICES = [
  { id: 'pay-yourself-first', domain: 'individual', note: 'Automate savings/investing before spending' },
  { id: 'sinking-funds', domain: 'individual', note: 'Separate buckets; drawdowns stay isolated' },
  { id: 'dca', domain: 'individual', note: 'Fixed schedule, neutralises timing emotion' },
  { id: 'profit-first', domain: 'business', note: 'Sales - Profit = Expenses; sweep to separate accounts' },
  { id: 'treasury-sweep', domain: 'business', note: 'Idle cash to money market/T-bills overnight' },
  { id: 'tax-loss-harvesting', domain: 'business', note: 'Offset gains; respect wash-sale rules' },
  { id: 'ring-fencing-spv', domain: 'business', note: 'Isolate high-risk operations from core assets' }
];

export const INSTITUTIONAL_METHODS = [
  { id: 'smart-order-routing', note: 'Split across venues (DEX aggregators / CCXT)' },
  { id: 'factor-investing', note: 'Score by value, momentum, quality, low-vol, size' },
  { id: 'risk-parity', note: 'Weight by volatility, not dollars; ATR/stddev sizing' },
  { id: 'yield-curve-regime', note: 'Macro/regime filter via rates and carry' },
  { id: 'kelly', note: 'Fractional Kelly (half/quarter) for sizing; use conservative cap', allowed: 'fractional-only' }
];

export const TRADER_PERSONAS = [
  { id: 'stat-pattern', name: 'Statistical pattern', note: 'Models, HMM, regression; no fundamentals' },
  { id: 'global-macro', name: 'Global macro', note: 'Asymmetric risk/reward, trend, liquidity alignment' },
  { id: 'market-maker', name: 'Market maker', note: 'Fair-value quoting, tight spreads, rebates' }
];

export const COPY_TRADING = {
  onchain: 'Mirror public wallets via analytics; high exit-liquidity risk',
  cex: 'Regulated lead-trader allocation; FCA/other rules may apply',
  wrapper: 'Independent risk engine capping volatility and drawdown before mirroring',
  requiredChecks: ['source-wallet-reputation', 'liquidity-depth', 'slippage', 'drawdown-cap', 'no-exit-liquidity']
};

export const OVERLOOKED = [
  { id: 'maker-rebates', note: 'Limit orders that add liquidity may earn rebates' },
  { id: 'honeypot-filter', note: 'Audit contract for mint, honeypot, locked LP, holder concentration before any token buy' },
  { id: 'walk-forward', note: 'Out-of-sample walk-forward beats overfit backtests' },
  { id: 'monte-carlo', note: 'Randomised sequences + slippage to test worst case' },
  { id: 'oracle-feeds', note: 'Chainlink / index feeds for price sanity' },
  { id: 'rpc-redundancy', note: 'Multiple RPCs to avoid rate limits' }
];

export const EXCLUDED = [
  { id: 'front-running', reason: 'Manipulative and likely unlawful; harms other market participants' },
  { id: 'liquidity-hunting', reason: 'Deliberately pushing price into retail stops is predatory' },
  { id: 'dark-pool-deception', reason: 'Deceptive order display is not appropriate here' },
  { id: 'exit-liquidity-exploit', reason: 'Using copy-traders as exit liquidity is fraud-like' },
  { id: 'full-kelly', reason: 'Full Kelly is too aggressive; fractional only' }
];

export const RISK_CAPS = {
  maxRiskPerTradePct: 2,
  maxRiskSleevePct: 10,
  reservePct: 20,
  runwayMonths: 6,
  fractionalKelly: 'quarter',
  requireWalkForward: true,
  requireContractAudit: true
};

export const DISCLAIMER = 'Educational reference only. Not financial advice. No guaranteed returns. Capital at risk. Tax and regulation depend on your entity and jurisdiction.';

if (typeof window !== 'undefined') {
  window.PFV1_CAPITAL = {
    ALLOCATION_RULES, STRATEGY_METHODS, CAPITAL_PRACTICES, INSTITUTIONAL_METHODS,
    TRADER_PERSONAS, COPY_TRADING, OVERLOOKED, EXCLUDED, RISK_CAPS, DISCLAIMER
  };
}
