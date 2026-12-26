/* Local, deterministic strategy testing on a supplied price series. */
import { describe, it, expect } from 'vitest';
import { runBacktest, STRATEGIES, RISK_LIMITS, TRADING_MODES } from '../src/treasury.js';

const rising = [100, 102, 105, 104, 110, 115, 120, 118, 125];
const choppy = [100, 98, 101, 97, 103, 99, 104, 100, 106];

describe('paper strategy backtesting', () => {
  it('keeps paper mode as the default and live gated', () => {
    expect(TRADING_MODES.find(m => m.id === 'paper').default).toBe(true);
    expect(RISK_LIMITS.requireConfirm).toBe(true);
    expect(RISK_LIMITS.neverBorrow).toBe(true);
    expect(STRATEGIES.length).toBeGreaterThanOrEqual(5);
  });

  it('runs a deterministic backtest with the documented result fields', () => {
    const r = runBacktest({ prices: rising, strategy: 'trend', initial: 1000 });
    expect(r.ok).toBe(true);
    expect(r.periods).toBe(rising.length);
    expect(r.equity).toHaveLength(rising.length);
    expect(Number.isFinite(r.netProfit)).toBe(true);
    expect(r.maxDrawdown).toBeGreaterThanOrEqual(0);
    expect(r.winRate).toBeGreaterThanOrEqual(0);
    expect(r.source).toMatch(/supplied local/i);
    const again = runBacktest({ prices: rising, strategy: 'trend', initial: 1000 });
    expect(again.netProfit).toBe(r.netProfit);
  });

  it('supports dca, mean-reversion and grid without placing orders', () => {
    for (const strategy of ['dca', 'mean-reversion', 'grid']) {
      const r = runBacktest({ prices: choppy, strategy, initial: 500, fee: 0.001 });
      expect(r.ok).toBe(true);
      expect(r.trades).toBeGreaterThanOrEqual(0);
    }
  });

  it('rejects invalid series instead of inventing results', () => {
    expect(runBacktest({ prices: [100], initial: 1000 }).ok).toBe(false);
    expect(runBacktest({ prices: [100, 0], initial: 1000 }).ok).toBe(false);
    expect(runBacktest({ prices: rising, initial: 0 }).ok).toBe(false);
  });
});
