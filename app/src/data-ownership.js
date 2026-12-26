/* Polsia Free v1 — user-owned data and portability.
   The person owns their data: local by default, with user-chosen export to
   their own GitHub repo and/or cloud storage. No vendor lock-in, no silent
   upload, GDPR-aligned rights. Nothing here is legal advice. */

import { bus, readState } from './actions.js';

const KEY = 'pfv1_data_ownership_v1';

export const DATA_CLASSES = [
  { id: 'state', name: 'Workspace state', source: 'localStorage pfv1_state_v2', containsPersonal: true },
  { id: 'company', name: 'Company record', source: 'pfv1_company_v1', containsPersonal: true },
  { id: 'orders', name: 'Orders and complaints', source: 'pfv1_operations_v1', containsPersonal: true },
  { id: 'vault', name: 'Obsidian vault + DBs', source: 'repo + Documents\\ObsidianVault', containsPersonal: true },
  { id: 'bridge-records', name: 'Payments / invoices / trades', source: 'bridge/records on your machine', containsPersonal: true }
];

export const GDR_RIGHTS = [
  { id: 'access', name: 'Access', note: 'Export all your data in JSON/Markdown' },
  { id: 'rectification', name: 'Rectification', note: 'Edit records locally' },
  { id: 'erasure', name: 'Erasure', note: 'Delete local records; user controls backups' },
  { id: 'portability', name: 'Portability', note: 'Machine-readable export to your own repo/storage' },
  { id: 'objection', name: 'Objection', note: 'Disable optional connectors at any time' },
  { id: 'restriction', name: 'Restriction', note: 'Local-only mode; no external calls' }
];

export const BACKUP_TARGETS = [
  { id: 'local', name: 'Local export', default: true, note: 'JSON/Markdown download, no network' },
  { id: 'own-github', name: 'Your GitHub repo', default: false, note: 'Private repo you own; token in bridge env' },
  { id: 'own-cloud', name: 'Your cloud storage', default: false, note: 'S3/R2/Drive you own; keys in bridge env' },
  { id: 'obsidian-vault', name: 'Your Obsidian vault', default: true, note: 'Local mirror + repo sync already implemented' }
];

export const PRIVACY_CONTROLS = {
  localFirst: true,
  noSilentUpload: true,
  secretsOnlyInBridgeEnv: true,
  redactedPublicFeed: true,
  userOwnsBackups: true,
  perConnectorChoice: true,
  rightToErasure: true
};

function read() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && typeof raw === 'object' ? raw : { targets: { local: true, 'obsidian-vault': true }, consent: {} };
  } catch { return { targets: { local: true, 'obsidian-vault': true }, consent: {} }; }
}
function write(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* ignore */ }
}

export function setTarget(id, enabled) {
  const model = read();
  model.targets[id] = !!enabled;
  write(model);
  bus.dispatch('data-target-choice', { detail: id + ' ' + (enabled ? 'on' : 'off') });
  return model.targets[id];
}

export function targets() { return read().targets; }

/* Export a portable snapshot the person can place in their own repo/storage. */
export function exportSnapshot() {
  const state = readState();
  const snapshot = {
    exportedAt: new Date().toISOString(),
    version: 1,
    company: state.company || null,
    actions: state.actions || [],
    messages: state.messages || [],
    decisions: (state.decisions || []),
    accounts: state.account || null,
    note: 'User-owned data. Keep your own backup under your own access control.'
  };
  return snapshot;
}

export function eraseLocal() {
  const keys = ['pfv1_state_v2', 'pfv1_company_v1', 'pfv1_operations_v1', 'pfv1_connectors_v1', KEY];
  for (const k of keys) {
    try { localStorage.removeItem(k); } catch { /* ignore */ }
  }
  bus.dispatch('local-data-erased', { detail: 'user requested erasure' });
  return { ok: true, output: 'Local app records removed. Backups you own are your responsibility.' };
}

export const PRINCIPLES = [
  'Your data is yours: local by default, export always available',
  'No upload happens without your chosen target and authorisation',
  'Secrets stay in your bridge environment, never in exports',
  'You can erase local records at any time',
  'This is a technical aid, not legal advice or a certification'
];

if (typeof window !== 'undefined') {
  window.PFV1_DATA = {
    DATA_CLASSES, GDR_RIGHTS, BACKUP_TARGETS, PRIVACY_CONTROLS,
    setTarget, targets, exportSnapshot, eraseLocal, PRINCIPLES
  };
}
