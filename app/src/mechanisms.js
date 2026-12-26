/* Polsia Free v1 — mechanisms found in the REA of competing autonomous
   business builders, reimplemented with our own free/role-based design.
   No competitor code or assets are used. */

import { bus } from './actions.js';
import { readCompany, createCompany } from './companies.js';

/* Public, read-only activity feed (Polsia /live, NanoCorp live feed). */
export const LIVE_FEED = {
  enabled: true,
  path: '/live/',
  source: 'local action bus',
  publishes: ['task', 'assignment', 'update', 'handoff', 'digest', 'capability'],
  hides: ['secret', 'credential', 'privateEndpoint'],
  note: 'A static feed of local bus records; no server or tracking is required.'
};

/* Willo Decision Register: every strategic decision carries its reasoning and
   an approval outcome, separate from ordinary task records. */
const DECISION_KEY = 'pfv1_decisions_v1';

export function recordDecision({ title, reasoning, options = [], chosen = '', mode = 'ask' }) {
  const decisions = readDecisions();
  const entry = {
    id: 'DEC-' + Date.now().toString(36),
    title: String(title || '').slice(0, 200),
    reasoning: String(reasoning || '').slice(0, 1200),
    options: options.map(o => String(o).slice(0, 200)),
    chosen: String(chosen || '').slice(0, 200),
    mode, decidedAt: new Date().toISOString(), status: mode === 'auto' ? 'recorded' : 'awaiting-approval'
  };
  decisions.unshift(entry);
  try { localStorage.setItem(DECISION_KEY, JSON.stringify(decisions.slice(0, 200))); } catch { /* ignore */ }
  bus.dispatch('decision-recorded', { detail: entry.title });
  return entry;
}

export function readDecisions() {
  try {
    const raw = JSON.parse(localStorage.getItem(DECISION_KEY) || '[]');
    return Array.isArray(raw) ? raw : [];
  } catch { return []; }
}

/* Approval levels used by Teammates.ai / Sintra / Baljia: plan only, ask first,
   or automatic for pre-approved routine work. Sensitive actions always re-ask. */
export const APPROVAL_LEVELS = [
  { id: 'plan', name: 'Plan only', note: 'Propose work; nothing runs until you say go' },
  { id: 'ask', name: 'Ask first', note: 'Every outward action waits for your approval' },
  { id: 'auto', name: 'Automatic', note: 'Routine work runs; sensitive actions still ask' }
];
const SENSITIVE = new Set(['payment', 'publish', 'delete', 'logout', 'deploy', 'permissions']);

export function approvalFor(actionId, level = 'ask') {
  if (SENSITIVE.has(actionId)) return 'ask';
  if (level === 'plan') return 'plan';
  if (level === 'auto') return 'auto';
  return 'ask';
}

/* Launchyard Policy: a failed action is retried with a different owner and the
   repair is recorded as a free fix, never charged as a new task. */
export const RELIABILITY_POLICY = {
  id: 'free-fix-on-failure',
  refundAttempts: true,
  retryWithDifferentOwner: true,
  maxRetries: 3,
  record: 'free-fix',
  note: 'No credits exist here; repairs are logged as free fixes and the failed task returns to the board.'
};

export function freeFix(recordId) {
  const r = bus.retry ? bus.retry(recordId) : null;
  bus.dispatch('free-fix', { detail: String(recordId) });
  return r || { ok: true, output: 'Free fix recorded for ' + recordId };
}

/* Multi-company fleet (Polsia / NanoCorp unlimited businesses). */
export const FLEET = {
  maxCompanies: 12,
  create: createCompany,
  current: readCompany,
  note: 'Local company records; one team VM, isolated workspaces per company.'
};

/* Vybe-style security posture, honestly scoped. */
export const SECURITY_POSTURE = {
  rbac: true,
  auditLog: true,
  sso: 'optional via LOGIN_PROVIDERS',
  soc2: false,
  isolation: 'per-company local state namespaces',
  note: 'SOC2 is an organisational certification, not a code feature; not claimed.'
};

/* Vybe: agents build custom internal apps that operationalise recurring work. */
export const CUSTOM_APP_TEMPLATES = [
  { id: 'deal-board', name: 'Pipeline board', use: 'Track deals and owners' },
  { id: 'content-calendar', name: 'Content calendar', use: 'Plan posts across channels' },
  { id: 'invoice-list', name: 'Invoice list', use: 'Reuse the bridge payment records' },
  { id: 'task-queue', name: 'Task queue', use: 'Board for to-do / running / review / done' }
];

/* Cofounder / Polsia: Meta Ads with multiple campaigns, budgets and creatives. */
export const AD_CAMPAIGNS = {
  supportsMultiple: true,
  fields: ['name', 'budget', 'audience', 'creative', 'status'],
  status: 'test-mode placeholder',
  note: 'Real delivery needs your own Meta key through the bridge; no feature is gated.'
};

/* Polsia README: an AI co-founder that pushes back on bad ideas. */
export const COFOUNDER_PERSONA = {
  name: 'Lead',
  traits: ['challenges vague goals', 'surfaces evidence gaps', 'keeps the business honest'],
  rules: [
    'Refuse to claim a task done while an acceptance criterion is open',
    'Require proof before closing a failed check',
    'Bring human-only items to the gate instead of guessing'
  ]
};

/* Leaving/export checklist derived from switch guides. */
export const EXPORT_CHECKLIST = [
  'Export local state JSON (tasks, messages, decisions, accounts)',
  'Copy bridge payment records and invoices',
  'Copy the Obsidian vault and project database',
  'Export repository via git clone',
  'Disconnect social accounts and automatic top-ups'
];

if (typeof window !== 'undefined') {
  window.PFV1_MECHANISMS = {
    LIVE_FEED, DECISION_REGISTER: { record: recordDecision, list: readDecisions },
    APPROVAL_LEVELS, approvalFor, RELIABILITY_POLICY, freeFix, FLEET,
    SECURITY_POSTURE, CUSTOM_APP_TEMPLATES, AD_CAMPAIGNS,
    COFOUNDER_PERSONA, EXPORT_CHECKLIST
  };
}
