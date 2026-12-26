/* Every capability the solo runner advertises must exist in the single CAPABILITIES
   registry, be free by default and be callable from chat and the team loop.
   Section 5n's browser automation, paginator and local analytics are first-class
   capabilities here, not a separate dead-end list. */
import { describe, it, expect } from 'vitest';
import { CAPABILITIES, CAPABILITY_BY_ID, callCapability } from '../src/registries.js';
import { SOLO_CAPABILITIES } from '../src/solo.js';

describe('one capability registry, callable end to end', () => {
  it('registers every capability the solo runner advertises', () => {
    for (const id of SOLO_CAPABILITIES) {
      expect(CAPABILITY_BY_ID[id], 'missing capability: ' + id).toBeTruthy();
    }
  });

  it('gives every capability a free default, zero cost and no required gate', () => {
    for (const c of CAPABILITIES) {
      expect(c.id).toBeTruthy();
      expect(c.name).toBeTruthy();
      expect(c.freeProvider).toBeTruthy();
      expect(c.cost).toBe(0);
      expect(c.required).not.toBe(true);
    }
  });

  it('calls each registered capability and returns a local result', () => {
    for (const c of CAPABILITIES) {
      const r = callCapability(c.id, 'capability registry probe', { taskId: 'T-CAP' });
      expect(r.ok, 'call failed: ' + c.id).toBe(true);
      expect(r.cost).toBe(0);
      expect(r.output).toBeTruthy();
      expect(r.name).toBe(c.name);
    }
  });

  it('keeps section 5n supporting tools first-class and source-linked', () => {
    for (const id of ['browser', 'paginator', 'analytics']) {
      const c = CAPABILITY_BY_ID[id];
      expect(c).toBeTruthy();
      expect(c.source).toMatch(/^https:\/\//);
    }
    const browser = callCapability('browser');
    expect(browser.data.actions.length).toBe(8);
    expect(callCapability('paginator').data.keyboard).toBe(true);
    expect(callCapability('analytics').data.export).toBe('csv');
  });

  it('ranks documents locally for embeddings/search without a paid vector DB', () => {
    const c = CAPABILITY_BY_ID.embeddings;
    expect(c).toBeTruthy();
    expect(c.source).toMatch(/^https:\/\//);
    const r = callCapability('embeddings', 'SQLite ranking', { documents: [
      { id: 'a', title: 'Search', text: 'SQLite FTS5 ranks with BM25' },
      { id: 'b', title: 'Unrelated', text: 'A note about gardening' }
    ] });
    expect(r.ok).toBe(true);
    expect(r.cost).toBe(0);
    expect(r.data.indexed).toBe(2);
    expect(r.data.hits[0].id).toBe('a');
    expect(r.data.engine).toMatch(/local|sqlite/);
  });

  it('treats commerce records as test-mode, never a feature gate', () => {
    for (const id of ['payments', 'invoice', 'receipt', 'crypto']) {
      const r = callCapability(id, 'a test sale');
      expect(r.ok).toBe(true);
      expect(r.gate).toBe('paymentCredential');
      expect(r.cost).toBe(0);
      expect(r.output).toMatch(/test mode|test-only|test-mode|no feature/i);
    }
    expect(callCapability('webhook').data.secretStored).toBe(false);
  });
});
