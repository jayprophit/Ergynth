/* REA targets for the five named AI platforms: scope, guardrails, plans. */
import { describe, it, expect } from 'vitest';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import {
  TARGETS, GUARDRAILS, REA_PHASES, EVIDENCE, OBSERVATIONS, FIELD_NOTES,
  MODE_EQUIVALENTS, target, nextTarget, plan, status
} from '../src/rea-targets.js';

describe('REA targets', () => {
  it('covers the five platforms with public https entry points', () => {
    expect(TARGETS.map(t => t.id)).toEqual(['chatgpt', 'claude', 'manus', 'deepseek', 'kimi']);
    TARGETS.forEach(t => {
      expect(t.url).toMatch(/^https:\/\//);
      expect(t.authRequired).toBe(true);
      expect(t.publicSurface.length).toBeGreaterThan(0);
      expect(t.evidence).toBe('REFERENCE');
    });
  });

  it('keeps legal and ethical guardrails explicit', () => {
    const text = GUARDRAILS.join(' ');
    expect(text).toMatch(/never bypass a login/i);
    expect(text).toMatch(/never copy source code/i);
    expect(text).toMatch(/respect each platform/i);
    expect(EVIDENCE).toContain('BLOCKED');
  });

  it('builds a deterministic original-build plan, not a copy plan', () => {
    const p = plan('manus');
    expect(p.ok).toBe(true);
    expect(p.steps).toHaveLength(REA_PHASES.length);
    expect(p.steps.map(s => s.phase)).toEqual(REA_PHASES);
    expect(p.steps.at(-1).phase).toBe('attribute');
    expect(p.steps.some(s => /original equivalent/i.test(s.action))).toBe(true);
    expect(plan('nope').ok).toBe(false);
  });

  it('tracks progress without inventing completion', () => {
    expect(nextTarget([]).id).toBe('chatgpt');
    expect(nextTarget(['chatgpt', 'claude']).id).toBe('manus');
    expect(nextTarget(TARGETS.map(t => t.id))).toBe(null);
    const rows = status(['chatgpt']);
    expect(rows.find(r => r.id === 'chatgpt').done).toBe(true);
    expect(rows.find(r => r.id === 'claude').done).toBe(false);
    expect(target('kimi').vendor).toBe('Moonshot AI');
  });

  it('stores no credentials or tokens', () => {
    const json = JSON.stringify(TARGETS);
    expect(json).not.toMatch(/password|api[_-]?key|bearer|token/i);
  });

  it('records observed field notes without claiming a live connection', () => {
    expect(OBSERVATIONS.map(o => o.id)).toEqual(['chatgpt', 'claude', 'manus', 'deepseek', 'kimi']);
    expect(FIELD_NOTES).toHaveLength(OBSERVATIONS.length);
    OBSERVATIONS.forEach(o => {
      expect(EVIDENCE).toContain(o.status);
      expect(o.evidence.length).toBeGreaterThan(0);
      expect(o.observed.length).toBeGreaterThan(20);
      expect(o.implication).toMatch(/original|local|keep|never claim/i);
    });
    expect(OBSERVATIONS.find(o => o.id === 'kimi').status).toBe('OBSERVED');
    expect(OBSERVATIONS.find(o => o.id === 'chatgpt').status).toBe('BLOCKED');
    expect(target('kimi').surfaceEvidence).toBe('OBSERVED');
    expect(target('kimi').observedModes).toContain('Deep Research');
    const text = JSON.stringify([OBSERVATIONS, MODE_EQUIVALENTS]);
    expect(text).not.toMatch(/password|api[_-]?key|bearer|token/i);
  });

  it('maps observed modes to features this build already has', () => {
    expect(MODE_EQUIVALENTS.length).toBeGreaterThanOrEqual(6);
    MODE_EQUIVALENTS.forEach(m => {
      expect(m.observed).toBeTruthy();
      expect(m.ours).toBeTruthy();
      expect(m.where).toBeTruthy();
    });
    expect(MODE_EQUIVALENTS.some(m => /Scheduled/.test(m.observed) && /authorisation/.test(m.ours))).toBe(true);
  });

  it('serves the REA findings page without adding a paid gate', () => {
    const html = readFileSync(resolve(process.cwd(), 'rea/index.html'), 'utf8');
    expect(html).toMatch(/rea-targets\.js/);
    expect(html).toMatch(/Evidence ids are Craft Anything records/);
    expect(html).not.toMatch(/subscribe|paid feature|buy credits/i);
  });
});
