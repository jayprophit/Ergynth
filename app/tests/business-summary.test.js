import { describe, expect, it } from 'vitest';
import { readFileSync } from 'node:fs';
import { URL } from 'node:url';
import { businessMetricSummary } from '../src/business-summary.js';

describe('business metric honesty', () => {
  it('distinguishes unmeasured visitors and revenue from numerical zero', () => {
    const summary = businessMetricSummary();
    expect(summary.body).toContain('ALL-TIME VISITORS: NOT MEASURED');
    expect(summary.body).toContain('REVENUE: NOT MEASURED');
    expect(summary.body).not.toContain('$0.00');
    expect(summary.body).not.toContain('ALL-TIME VISITORS: 1');
  });

  it('never labels a synthetic clock as measured freshness', () => {
    const summary = businessMetricSummary();
    expect(summary.meta).toContain('NOT MEASURED');
    expect(summary.meta).not.toContain('UPDATED');
  });

  it('keeps the dashboard home connected to the honest summary without a fake timer', () => {
    const home = readFileSync(new URL('../src/dashhome.js', import.meta.url), 'utf8');
    expect(home).toContain('const summary = businessMetricSummary()');
    expect(home).not.toContain('updatedMinutes');
    expect(home).not.toContain('UPDATED 10M AGO');
    expect(home).not.toContain('ALL-TIME VISITORS: 1');
  });
});
