/* Polsia Free v1 — contract intelligence (reference capability).
   A local, deterministic pipeline for public procurement opportunities.
   No proprietary data, no live calls by default, no legal conclusions.
   Every output keeps official source links and separates confirmed facts from
   estimates. A go/no-go decision always needs human confirmation. */

import { bus } from './actions.js';

export const STATUS = 'REFERENCE';

export const SOURCES = [
  {
    id: 'ted',
    name: 'EU TED / Official Journal',
    url: 'https://ted.europa.eu/',
    note: 'Public procurement notices; commercial reuse is documented by the research. No credential is required for a public page.'
  },
  {
    id: 'find-a-tender',
    name: 'UK Find a Tender',
    url: 'https://www.find-tender.service.gov.uk/',
    note: 'UK public procurement notices. Fetching is user-chosen and can be left off.'
  }
];

export const PIPELINE = [
  { id: 'collect', name: 'Collect notices', mode: 'user-chosen source', risk: 'low' },
  { id: 'dedupe', name: 'Deduplicate', mode: 'deterministic local', risk: 'low' },
  { id: 'match', name: 'Match to capabilities and geography', mode: 'deterministic local', risk: 'low' },
  { id: 'qualify', name: 'Flag eligibility and missing evidence', mode: 'deterministic local', risk: 'medium' },
  { id: 'report', name: 'Source-linked bid-readiness report', mode: 'local', risk: 'medium' },
  { id: 'monitor', name: 'Deadline and renewal watch', mode: 'local reminder', risk: 'low' }
];

const REQUIRED_DOCUMENTS = [
  'company registration', 'tax and VAT status', 'insurance certificate',
  'financial turnover evidence', 'relevant references', 'health and safety policy'
];

export const HUMAN_GATE = {
  goNoGo: 'human-confirm',
  legalConclusion: 'never',
  notes: 'An AI eligibility assessment is not a verified legal conclusion. Keep the official source, flag uncertainty, and let a qualified person decide.'
};

function text(value) {
  return String(value == null ? '' : value).toLowerCase().trim();
}

/* Normalise a notice without inventing fields. Unknown values stay unknown. */
export function normaliseNotice(raw = {}) {
  return {
    id: String(raw.id || raw.noticeId || '').slice(0, 120),
    title: String(raw.title || '').slice(0, 300),
    buyer: String(raw.buyer || raw.authority || '').slice(0, 200),
    country: String(raw.country || raw.region || '').slice(0, 80),
    value: String(raw.value || '').slice(0, 80),
    deadline: String(raw.deadline || '').slice(0, 40),
    sourceUrl: String(raw.sourceUrl || raw.url || '').slice(0, 500),
    requirements: Array.isArray(raw.requirements) ? raw.requirements.map(r => String(r).slice(0, 200)) : [],
    keywords: Array.isArray(raw.keywords) ? raw.keywords.map(k => String(k).slice(0, 120)) : [],
    confirmed: raw.confirmed === true,
    at: raw.at || null
  };
}

/* Deduplicate by official source URL first, then by id, then by buyer+title. */
export function dedupe(notices = []) {
  const seen = new Set();
  const out = [];
  for (const raw of notices) {
    const n = normaliseNotice(raw);
    const key = n.sourceUrl ? 'url:' + n.sourceUrl : n.id ? 'id:' + n.id : n.buyer + '|' + n.title;
    if (seen.has(key)) continue;
    seen.add(key);
    out.push(n);
  }
  return out;
}

/* Deterministic match: capability overlap plus geography. No LLM required. */
export function matchScore(notice, profile = {}) {
  const n = normaliseNotice(notice);
  const capabilities = (profile.capabilities || []).map(text).filter(Boolean);
  const regions = (profile.regions || []).map(text).filter(Boolean);
  const haystack = text(n.title + ' ' + n.keywords.join(' ') + ' ' + n.requirements.join(' '));
  const hits = capabilities.filter(c => haystack.includes(c));
  const capabilityScore = capabilities.length ? hits.length / capabilities.length : 0;
  const geoMatch = !regions.length || regions.some(r => text(n.country).includes(r));
  const score = Math.round((capabilityScore * 0.8 + (geoMatch ? 0.2 : 0)) * 100) / 100;
  return { score, capabilityScore, geoMatch, matchedCapabilities: hits, unknown: capabilities.length === 0 };
}

/* Qualify without guessing. Missing evidence is flagged, never filled in. */
export function qualify(notice, profile = {}) {
  const n = normaliseNotice(notice);
  const match = matchScore(n, profile);
  const have = (profile.documents || []).map(text);
  const missing = REQUIRED_DOCUMENTS.filter(d => !have.some(h => h.includes(text(d))));
  const uncertain = [];
  if (!n.sourceUrl) uncertain.push('No official source link recorded');
  if (!n.deadline) uncertain.push('Deadline not confirmed');
  if (!n.confirmed) uncertain.push('Notice not confirmed against the original publication');
  if (!n.value) uncertain.push('Contract value not stated');
  if (match.unknown) uncertain.push('Customer capabilities not defined');
  return {
    notice: n,
    match,
    missingDocuments: missing,
    uncertain,
    eligibility: 'unassessed',
    recommendation: 'human-decision-required',
    note: 'Eligibility is not assessed here. A qualified person must check the official notice.'
  };
}

/* A source-linked report. Estimates are labelled and never presented as facts. */
export function buildReport(notices = [], profile = {}) {
  const unique = dedupe(notices);
  const items = unique.map(n => qualify(n, profile))
    .sort((a, b) => b.match.score - a.match.score);
  const report = {
    generatedAt: new Date().toISOString(),
    status: STATUS,
    profile: {
      capabilities: profile.capabilities || [],
      regions: profile.regions || [],
      name: String(profile.name || '').slice(0, 120)
    },
    sourceCount: SOURCES.length,
    noticeCount: unique.length,
    shortlisted: items.filter(i => i.match.score >= 0.6).length,
    items,
    caveat: 'Opportunity matching is an estimate from supplied fields. Check the official source; no legal conclusion is given.',
    humanGate: HUMAN_GATE
  };
  bus.dispatch('contract-intel-report', { detail: unique.length + ' notices, ' + report.shortlisted + ' shortlisted' });
  return report;
}

export const EXCLUSIONS = [
  'no automated bid submission without human confirmation',
  'no legal or eligibility conclusion',
  'no invented notices, buyers, deadlines or values',
  'no bulk unsolicited messaging',
  'no paid gate or credit requirement'
];

if (typeof window !== 'undefined') {
  window.PFV1_CONTRACT_INTEL = {
    STATUS, SOURCES, PIPELINE, HUMAN_GATE, EXCLUSIONS,
    normaliseNotice, dedupe, matchScore, qualify, buildReport
  };
}
