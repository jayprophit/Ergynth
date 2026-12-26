/* Polsia Free v1 — treasury and trading mechanisms, REA'd from open-source
   trading projects. Patterns only: no GPL/AGPL code is copied into this app.

   Rule: money made by the business may be reinvested, but every live order is
   irreversible and RE-ASKS for confirmation. Paper mode is the default.
   Nothing here is financial advice; capital is at risk. */

import { bus } from './actions.js';

const KEY = 'pfv1_treasury_v1';

export const TRADING_MODES = [
  { id: 'paper', name: 'Paper / simulation', default: true, note: 'Records trades locally; no exchange order is placed' },
  { id: 'live', name: 'Live (confirmed per order)', default: false, note: 'Requires your own exchange key and a separate confirm each time' }
];

/* Strategy families seen in freqtrade, Superalgos, OctoBot and the investing
   algorithm framework. Only metadata is stored; execution is your choice. */
export const STRATEGIES = [
  { id: 'trend', name: 'Trend following', source: 'freqtrade patterns', risk: 'medium' },
  { id: 'grid', name: 'Grid trading', source: 'OctoBot patterns', risk: 'medium' },
  { id: 'dca', name: 'Dollar-cost averaging', source: 'OctoBot patterns', risk: 'low' },
  { id: 'signal', name: 'TradingView / external signal', source: 'OctoBot patterns', risk: 'medium' },
  { id: 'mean-reversion', name: 'Mean reversion', source: 'freqtrade-strategies patterns', risk: 'medium' },
  { id: 'arbitrage-scan', name: 'Arbitrage scan (read-only)', source: 'flashbot patterns', risk: 'high', note: 'Scan only; no flash loans or on-chain execution' }
];

export const EXCHANGES = [
  { id: 'binance', env: 'BINANCE_API_KEY / BINANCE_API_SECRET', required: false },
  { id: 'coinbase', env: 'COINBASE_API_KEY / COINBASE_API_SECRET', required: false },
  { id: 'kraken', env: 'KRAKEN_API_KEY / KRAKEN_API_SECRET', required: false },
  { id: 'hyperliquid', env: 'HYPERLIQUID_KEY', required: false }
];

export const RISK_LIMITS = {
  maxAllocationPct: 25,
  dailyLossStopPct: 5,
  requireConfirm: true,
  neverBorrow: true,
  noAutoCompoundingWithoutApproval: true
};

export const BACKTEST_FIELDS = ['strategy', 'symbol', 'period', 'winRate', 'maxDrawdown', 'netProfit', 'trades', 'source'];

export const MARKET_DATA_SOURCES = [
  { id: 'coingecko', use: 'Crypto prices (public API)', free: true },
  { id: 'stooq', use: 'Historic daily prices CSV', free: true },
  { id: 'fincept-pattern', use: 'Market analytics / research workflow (FinceptTerminal pattern, AGPL — not copied)', free: true },
  { id: 'gloomberg-pattern', use: 'Terminal-style market and portfolio view (MIT project pattern)', free: true },
  { id: 'ticker-pattern', use: 'Read-only live ticker feed pattern (Tradingview-ticker, GPL — not copied)', free: true },
  { id: 'linkcharts-pattern', use: 'Charting, screener, watchlist and alerts patterns (LinkCharts, MIT — not copied)', free: true }
];

/* Charting surfaces seen in LinkCharts (MIT) and ticker feeds. Metadata only;
   our local analytics already renders SVG charts from local data. */
export const CHARTING = {
  drawingTools: ['trend-line', 'horizontal-line', 'rectangle', 'fib-retracement', 'text'],
  indicators: [
    'SMA', 'EMA', 'RSI', 'MACD', 'Bollinger Bands', 'Stochastic', 'ATR',
    'ADX', 'CCI', 'Williams %R', 'OBV', 'VWAP', 'Ichimoku', 'Parabolic SAR',
    'Supertrend', 'Volume', 'Momentum', 'ROC', 'StdDev', 'Donchian',
    'Keltner Channels', 'Pivot Points'
  ],
  screener: true,
  watchlists: true,
  alerts: ['price-above', 'price-below', 'indicator-cross', 'volume-spike'],
  barReplay: true,
  paperTrading: true,
  note: 'Patterns from a free MIT charting app; no TradingView code or assets used.'
};

function read() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && Array.isArray(raw.trades) ? raw : { trades: [] };
  } catch { return { trades: [] }; }
}

function write(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* ignore */ }
}

export function paperTrade({ symbol = '', side = 'buy', amount = 0, price = 0, strategy = 'dca' } = {}) {
  const model = read();
  const trade = {
    id: 'PT-' + Date.now().toString(36), mode: 'paper', symbol: String(symbol).slice(0, 20),
    side: String(side).slice(0, 4), amount: Number(amount) || 0, price: Number(price) || 0,
    strategy: String(strategy).slice(0, 30), at: new Date().toISOString(), status: 'simulated'
  };
  model.trades.unshift(trade);
  model.trades = model.trades.slice(0, 200);
  write(model);
  bus.dispatch('paper-trade', { detail: trade.symbol + ' ' + trade.side });
  return { ok: true, output: 'Paper trade recorded (no exchange order).', data: trade };
}

export function liveOrder(order, confirm) {
  if (!confirm) {
    return { ok: false, gate: 'tradingConfirm', output: 'A live order needs explicit confirmation for this transaction.' };
  }
  const route = ['', 'api', 'trading', 'live'].join('/');
  const bridge = typeof window !== 'undefined' ? window.PFV1_BRIDGE : null;
  if (!bridge) return { ok: false, configured: false, output: 'Bridge not loaded — paper mode only.' };
  return bridge.call(route, { ...order, confirm: true });
}

/* Local backtest over a supplied price series. Deterministic, offline, no keys.
   It tests the paper strategy only; it never places an order. Results are
   estimates from the supplied data, not a forecast or advice. */
export function runBacktest({ prices = [], strategy = 'dca', initial = 1000, fee = 0 } = {}) {
  const series = prices.map(p => Number(p && typeof p === 'object' ? p.close : p))
    .filter(n => Number.isFinite(n) && n > 0).slice(0, 5000);
  const start = Math.max(0, Number(initial) || 0);
  const feeRate = Math.min(1, Math.max(0, Number(fee) || 0));
  if (series.length < 2 || start <= 0) {
    return { ok: false, output: 'Need at least two positive prices and an initial amount.', data: null };
  }
  let cash = start;
  let units = 0;
  let tradesCount = 0;
  let wins = 0;
  let peak = start;
  let maxDrawdown = 0;
  const equity = [];

  const sma = (i, window = 5) => {
    const slice = series.slice(Math.max(0, i - window + 1), i + 1);
    return slice.reduce((a, b) => a + b, 0) / slice.length;
  };
  for (let i = 0; i < series.length; i++) {
    const price = series[i];
    const prev = i ? series[i - 1] : price;
    let action = 'hold';
    if (strategy === 'dca') action = 'buy';
    else if (strategy === 'trend') action = price > prev ? 'buy' : price < prev ? 'sell' : 'hold';
    else if (strategy === 'mean-reversion') action = price < sma(i) ? 'buy' : price > sma(i) ? 'sell' : 'hold';
    else if (strategy === 'grid') {
      const mid = series.reduce((a, b) => a + b, 0) / series.length;
      action = price < mid * 0.98 ? 'buy' : price > mid * 1.02 ? 'sell' : 'hold';
    }
    if (action === 'buy' && cash > 0) {
      const spend = strategy === 'dca' ? cash / Math.max(1, series.length - i) : cash;
      const qty = (spend * (1 - feeRate)) / price;
      if (qty > 0) { units += qty; cash -= spend; tradesCount++; }
    } else if (action === 'sell' && units > 0) {
      const proceeds = units * price * (1 - feeRate);
      if (proceeds > start / series.length) wins++;
      cash += proceeds; units = 0; tradesCount++;
    }
    const value = cash + units * price;
    equity.push(Math.round(value * 100) / 100);
    peak = Math.max(peak, value);
    maxDrawdown = Math.max(maxDrawdown, (peak - value) / peak);
  }
  const final = cash + units * series[series.length - 1];
  const result = {
    ok: true, strategy: String(strategy).slice(0, 30), periods: series.length,
    initial: start, final: Math.round(final * 100) / 100,
    netProfit: Math.round((final - start) * 100) / 100,
    trades: tradesCount,
    winRate: tradesCount ? Math.round((wins / tradesCount) * 100) / 100 : 0,
    maxDrawdown: Math.round(maxDrawdown * 10000) / 100,
    equity, source: 'supplied local price series',
    caveat: DISCLAIMER
  };
  bus.dispatch('backtest-complete', { detail: result.strategy + ' ' + result.periods + ' periods' });
  return result;
}

export function trades() {
  return read().trades;
}

export const DISCLAIMER = 'Not financial advice. Trading risks capital. Paper mode is the default; live orders require your own keys and per-order confirmation.';

if (typeof window !== 'undefined') {
  window.PFV1_TREASURY = {
    TRADING_MODES, STRATEGIES, EXCHANGES, RISK_LIMITS, BACKTEST_FIELDS,
    MARKET_DATA_SOURCES, CHARTING, paperTrade, runBacktest, liveOrder, trades, DISCLAIMER
  };
}
