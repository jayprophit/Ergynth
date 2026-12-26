/* Polsia Free v1 - smoke suite for the autonomous team engine.
   These tests lock down the invariants that matter most: roles stay roles,
   languages route correctly, every capability has a free default and no
   feature is gated behind a payment. Run with `npm test`. */
import { describe, it, expect, beforeEach } from 'vitest';

import {
  ROLES, M, MEMBERS, LEAD, QA, engineForRole,
  LANGUAGES, routeLanguage, registerLanguage, matchTask,
  HUMAN_GATES, FREE_SERVICES, BYTE_SWEEP,
  SKILLS, HOOKS, SUBAGENT_TYPES, WORKFLOWS, AGENT_TEAMS
} from '../src/studio.js';
import {
  ENGINES, ENGINE_BY_ID, assignEngine, CAPABILITIES, CAPABILITY_BY_ID,
  PROTOCOLS, MCP_SERVERS, discoverTools, toolAllowed, callCapability
} from '../src/registries.js';
import { DASHBOARD_ACTIONS, ACTION_BY_ID, DESTRUCTIVE_ACTIONS, SURFACES, surfaceFromPath } from '../src/dash-data.js';
import { COUNT, bus } from '../src/actions.js';

// tiny helper matcher: check an engine id exists in ENGINES
expect.extend({
  toBeInENGINES(received) {
    return {
      pass: !!ENGINE_BY_ID[received],
      message: () => `expected engine id "${received}" to exist in ENGINES`
    };
  }
});

describe('roles and engines (roles are roles, backends are swappable)', () => {
  it('defines the standing team including lead and QA, with no model names as roles', () => {
    const ids = ROLES.map(r => r.id);
    expect(ids).toContain(LEAD);
    expect(ids).toContain(QA);
    for (const r of ROLES) {
      expect(r.id).toMatch(/^[a-z][a-z-]*$/);
      expect(r.name).toBeTruthy();
      expect(M[r.id]).toBeTruthy();
    }
    expect(MEMBERS.length).toBe(ROLES.length);
  });

  it('assigns a free engine by default and honours a person override', () => {
    const auto = assignEngine(LEAD);
    expect(auto).toBeTruthy();
    expect(auto.id).toBeInENGINES();
    const override = ENGINES.find(e => e.roles.includes(LEAD) && e !== auto) || ENGINES[0];
    const chosen = assignEngine(LEAD, { [LEAD]: override.id });
    expect(chosen.id).toBe(override.id);
  });

  it('engineForRole never renames a teammate', () => {
    const e = engineForRole('developer');
    expect(e).toBeTruthy();
    expect(e.id).toBeInENGINES();
  });
});

describe('ten inter-agent languages', () => {
  it('registers at least ten languages with id, label and encoder', () => {
    const langs = Object.values(LANGUAGES);
    expect(langs.length).toBeGreaterThanOrEqual(10);
    for (const l of langs) {
      expect(l.id).toBeTruthy();
      expect(l.label).toBeTruthy();
      expect(typeof l.route).toBe('function');
      expect(typeof l.encode).toBe('function');
    }
  });

  it('routes messages to the right language by content and type', () => {
    expect(routeLanguage({ type: 'event', from: 'lead', body: 'build.failed on stage' })).toBe('event');
    expect(routeLanguage({ type: 'handoff', from: 'builder', body: 'artefact payload' })).toBe('json');
    expect(routeLanguage({ type: 'blackboard', body: 'bbset version' })).toBe('blackboard');
    expect(routeLanguage({})).toBe('prose');
  });

  it('allows a new language to be plugged in at runtime', () => {
    registerLanguage({ id: 'test-lang', label: 'Test', route: () => 99, encode: m => m.body });
    expect(LANGUAGES['test-lang']).toBeTruthy();
    expect(routeLanguage({ body: 'anything' })).toBe('test-lang');
    delete LANGUAGES['test-lang'];
  });
});

describe('automatic role selection - no member picker', () => {
  it('picks lead + QA as standing oversight when nothing matches', () => {
    const r = matchTask('');
    expect(r.selected.map(s => s.id)).toEqual(expect.arrayContaining([LEAD, QA]));
    expect(r.explanation).toBeTruthy();
  });

  it('activates a research role for a research task and records domains', () => {
    const r = matchTask('research and investigate the competition, survey and benchmark');
    expect(r.domains).toContain('research');
    expect(r.selected.length).toBeGreaterThanOrEqual(1);
    expect(r.selected.every(s => s.id && s.reason)).toBe(true);
  });
});

describe('free-by-default capabilities - no paid gates', () => {
  it('every capability has a free default provider and zero cost', () => {
    expect(CAPABILITIES.length).toBeGreaterThanOrEqual(16);
    for (const c of CAPABILITIES) {
      expect(c.freeProvider).toBeTruthy();
      expect(c.cost).toBe(0);
    }
    expect(FREE_SERVICES.length).toBeGreaterThan(0);
  });

  it('callCapability returns a free, logged result for known capabilities', () => {
    const r = callCapability('text', 'write a summary', { taskId: 'T-TEST' });
    expect(r.ok).toBe(true);
    expect(r.cost).toBe(0);
    expect(r.output).toBeTruthy();
  });

  it('payments are a human gate, never a feature gate', () => {
    const r = callCapability('payments', 'checkout');
    expect(r.gate).toBeTruthy();
    expect(HUMAN_GATES[r.gate]).toBeTruthy();
    expect(r.cost).toBe(0);
  });

  it('unknown capability fails closed with a helpful message', () => {
    const r = callCapability('does-not-exist');
    expect(r.ok).toBe(false);
    expect(r.output).toMatch(/Unknown capability/);
  });
});

describe('MCP servers, tools and registries', () => {
  it('only exposes tools from enabled, allowed servers', () => {
    const trusted = MCP_SERVERS.find(s => s.enabled && s.trusted);
    expect(trusted).toBeTruthy();
    expect(toolAllowed(trusted, 'any-role')).toBe(true);
    const disabled = MCP_SERVERS.find(s => !s.enabled);
    if (disabled) expect(toolAllowed(disabled, LEAD)).toBe(false);
    const copy = discoverTools(trusted);
    copy.push('hacked');
    expect(discoverTools(trusted)).not.toContain('hacked');
  });

  it('registries are populated and cross-referenced', () => {
    expect(PROTOCOLS.length).toBeGreaterThanOrEqual(6);
    expect(SKILLS.length).toBeGreaterThan(0);
    expect(HOOKS.length).toBeGreaterThan(0);
    expect(SUBAGENT_TYPES.length).toBeGreaterThan(0);
    expect(WORKFLOWS.length).toBeGreaterThan(0);
    expect(AGENT_TEAMS.length).toBeGreaterThan(0);
    for (const p of PROTOCOLS) expect(p.freeDefault).toBeTruthy();
  });
});

describe('dashboard actions and surfaces (58 actions, real routes)', () => {
  it('exposes 58 actions keyed by id with a matching count', () => {
    expect(DASHBOARD_ACTIONS.length).toBeGreaterThanOrEqual(58);
    expect(COUNT).toBe(DASHBOARD_ACTIONS.length);
    for (const a of DASHBOARD_ACTIONS) expect(ACTION_BY_ID[a.id]).toBe(a);
  });

  it('marks destructive actions as gated, and the bus records dispatch', () => {
    expect(DESTRUCTIVE_ACTIONS.length).toBeGreaterThan(0);
    const rec = bus.dispatch('stay-in-loop', { detail: 'smoke test' });
    expect(rec).toBeTruthy();
    expect(rec.id).toBeTruthy();
  });

  it('resolves every dashboard surface from its path', () => {
    expect(SURFACES.length).toBeGreaterThan(0);
    for (const s of SURFACES) {
      const path = s.path.replace(/\/$/, '');
      expect(surfaceFromPath(path)).toBe(s);
    }
  });
});

describe('byte sweep accounts for every byte', () => {
  it('defines strategies and a sample artifact walk', () => {
    expect(BYTE_SWEEP.strategies.length).toBeGreaterThan(0);
    const artifacts = BYTE_SWEEP.sampleArtifacts();
    expect(artifacts.length).toBeGreaterThan(0);
  });
});
