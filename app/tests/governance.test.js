/* Deterministic local budget ceiling: a planning guard, never a feature gate. */
import { describe, it, expect } from 'vitest';
import { BUDGET_LIMITS, checkBudget, GOVERNANCE_RULES } from '../src/governance.js';

describe('budget limits', () => {
  it('allows spend inside a declared ceiling', () => {
    expect(checkBudget('advertising', 40, {}).allowed).toBe(true);
    expect(checkBudget('advertising', 40, {}).remaining).toBe(60);
  });

  it('refuses spend above the ceiling', () => {
    const r = checkBudget('advertising', 120, { advertising: 0 });
    expect(r.allowed).toBe(false);
    expect(r.reason).toBe('per-action-limit');
  });

  it('always asks a human for transfers and unknown actions', () => {
    expect(checkBudget('transfer', 1).reason).toBe('human-approval-required');
    expect(checkBudget('unknown', 1).reason).toBe('human-approval-required');
    expect(BUDGET_LIMITS.perAction.transfer).toBe(0);
  });

  it('rejects invalid amounts and keeps separation of duties', () => {
    expect(checkBudget('advertising', -5).reason).toBe('invalid-amount');
    expect(checkBudget('advertising', 'x').reason).toBe('invalid-amount');
    expect(GOVERNANCE_RULES.join(' ')).toMatch(/cannot self-approve/);
  });
});
