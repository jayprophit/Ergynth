/* Local AI-human guardrails and cloud-fabric £0-first policy. */
import { describe, it, expect, beforeEach } from 'vitest';
import {
  EVIDENCE_STATES, COST_LEVELS, DEFAULT_PAID_POLICY, quotaController,
  SERVICE_CLASSES, PROVIDER_REGISTRY, CREDENTIAL_BROKER_RULES,
  routeObject, PROVISIONING_GATES, VIRTUAL_TREE
} from '../src/cloud-fabric.js';
import {
  IDENTITY, HOUSE_RULES, INTENTS, CAPABILITIES, classifyIntent, replyFor,
  memory, snapshot, eraseMemory
} from '../src/ai-human.js';

describe('cloud fabric', () => {
  it('defaults to local-first and denies paid usage', () => {
    expect(COST_LEVELS[0].id).toBe('L0');
    expect(COST_LEVELS.find(l => l.id === 'TRIAL_ONLY').default).toBe(false);
    expect(DEFAULT_PAID_POLICY.paidUsageAllowed).toBe(false);
    expect(quotaController(1, 10, true).action).toBe('require-human-approval');
  });

  it('warns, degrades and pauses before any charge', () => {
    expect(quotaController(7, 10).action).toBe('warn');
    expect(quotaController(96, 100).action).toBe('failover-or-local-fallback');
    expect(quotaController(100, 100).action).toBe('pause-never-charge');
  });

  it('routes by data class and keeps a provider-independent path', () => {
    const media = routeObject({ classification: 'MEDIA', size: 100, project: 'Genesis' });
    expect(media.logicalPath).toMatch(/^\/Aetherius\/Projects\/Genesis\/Media\/Video\//);
    expect(media.route.backend).toBe('OBJECT_STORAGE');
    expect(routeObject({ classification: 'SECRET' }).route.backend).toBe('CREDENTIAL_BROKER');
    expect(VIRTUAL_TREE.length).toBeGreaterThan(10);
  });

  it('holds no credentials and uses an evidence vocabulary', () => {
    const json = JSON.stringify(PROVIDER_REGISTRY);
    expect(json).not.toMatch(/password|secret|api[_-]?key/i);
    expect(SERVICE_CLASSES).toContain('DATABASE_SQL');
    expect(CREDENTIAL_BROKER_RULES.join(' ')).toMatch(/time-limited/);
    expect(PROVISIONING_GATES.find(g => g.id === 'payment-authorisation').human).toBe(true);
    expect(EVIDENCE_STATES).toContain('VERIFIED');
  });
});

describe('local AI human', () => {
  beforeEach(() => { eraseMemory(); });

  it('discloses that it is an AI and makes no consciousness claim', () => {
    expect(IDENTITY.kind).toBe('AI assistant');
    expect(IDENTITY.disclosure).toMatch(/do not have feelings or consciousness/i);
    expect(HOUSE_RULES.join(' ')).toMatch(/no claims of emotion/i);
    expect(CAPABILITIES.find(c => c.id === 'render').source).toBe('canvas avatar');
  });

  it('classifies intents deterministically', () => {
    expect(classifyIntent('build a landing page')).toBe('work');
    expect(classifyIntent('read https://example.org')).toBe('read');
    expect(classifyIntent('research competitors')).toBe('research');
    expect(classifyIntent('hello')).toBe('chat');
    expect(INTENTS).toContain('research');
  });

  it('replies without inventing completion or legal conclusions', () => {
    expect(replyFor('work', { ok: true, output: 'queued' })).toMatch(/team/);
    expect(replyFor('read', { ok: false, output: 'blocked' })).toMatch(/could not/i);
    expect(replyFor('chat', {})).toMatch(/AI|understand|next/i);
  });

  it('keeps conversation memory local and exportable', () => {
    expect(memory()).toHaveLength(0);
    const snap = snapshot();
    expect(snap.identity.kind).toBe('AI assistant');
    expect(snap.memory).toEqual([]);
    expect(eraseMemory().ok).toBe(true);
  });
});
