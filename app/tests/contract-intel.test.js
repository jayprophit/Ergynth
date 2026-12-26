/* Contract intelligence: deterministic, source-linked, human-gated. */
import { describe, it, expect } from 'vitest';
import {
  STATUS, SOURCES, HUMAN_GATE, EXCLUSIONS,
  normaliseNotice, dedupe, matchScore, qualify, buildReport
} from '../src/contract-intel.js';

const profile = {
  name: 'Northwind Facilities',
  capabilities: ['cleaning', 'facilities management'],
  regions: ['uk', 'london'],
  documents: ['company registration', 'insurance certificate']
};

const notices = [
  {
    id: 'A1', title: 'Commercial cleaning and facilities management', buyer: 'Borough Council',
    country: 'UK - London', deadline: '2026-12-01', value: '£250,000',
    sourceUrl: 'https://www.find-tender.service.gov.uk/Notice/A1', confirmed: true,
    requirements: ['cleaning', 'insurance certificate'], keywords: ['facilities management']
  },
  {
    id: 'A1', title: 'Commercial cleaning and facilities management', buyer: 'Borough Council',
    country: 'UK - London', sourceUrl: 'https://www.find-tender.service.gov.uk/Notice/A1'
  },
  {
    id: 'B2', title: 'Software development services', buyer: 'Other Authority',
    country: 'Germany', sourceUrl: 'https://ted.europa.eu/Notice/B2', confirmed: true
  }
];

describe('contract intelligence', () => {
  it('is reference-only and keeps official sources without credentials', () => {
    expect(STATUS).toBe('REFERENCE');
    expect(SOURCES.length).toBeGreaterThanOrEqual(2);
    for (const s of SOURCES) expect(s.url).toMatch(/^https:\/\//);
  });

  it('deduplicates by official source URL', () => {
    expect(dedupe(notices)).toHaveLength(2);
  });

  it('matches capabilities and geography deterministically', () => {
    const first = matchScore(notices[0], profile);
    const other = matchScore(notices[2], profile);
    expect(first.score).toBeGreaterThan(other.score);
    expect(first.geoMatch).toBe(true);
    expect(first.matchedCapabilities).toContain('cleaning');
    expect(matchScore(notices[0], { capabilities: [] }).unknown).toBe(true);
  });

  it('flags missing evidence and uncertainty instead of inventing it', () => {
    const q = qualify(notices[0], profile);
    expect(q.eligibility).toBe('unassessed');
    expect(q.recommendation).toBe('human-decision-required');
    expect(q.missingDocuments.length).toBeGreaterThan(0);
    const sparse = qualify({ id: 'C3' }, {});
    expect(sparse.uncertain.join(' ')).toMatch(/source|deadline/i);
  });

  it('builds a source-linked report with a mandatory human gate', () => {
    const r = buildReport(notices, profile);
    expect(r.noticeCount).toBe(2);
    expect(r.shortlisted).toBeGreaterThanOrEqual(1);
    expect(r.items[0].notice.sourceUrl).toMatch(/^https:\/\//);
    expect(HUMAN_GATE.goNoGo).toBe('human-confirm');
    expect(HUMAN_GATE.legalConclusion).toBe('never');
    expect(EXCLUSIONS).toContain('no legal or eligibility conclusion');
  });

  it('normalises without fabricating fields', () => {
    const n = normaliseNotice({ title: 'Test', sourceUrl: 'https://example.invalid/1' });
    expect(n.deadline).toBe('');
    expect(n.confirmed).toBe(false);
    expect(n.requirements).toEqual([]);
  });
});
