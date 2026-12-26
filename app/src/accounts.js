/* Polsia Free v1 - local multi-user accounts and role-based permissions.
   No cloud identity provider is required: accounts live in this browser's
   local state, each with a role from the team's role vocabulary and a set of
   permissions. The active account decides which actions are allowed; sensitive
   actions still go through the human gate. */
import { bus } from './actions.js';

const KEY = 'pfv1_accounts_v1';

export const ROLE_PERMISSIONS = {
  owner: ['task', 'gate', 'payment', 'publish', 'delete', 'manage-accounts', 'settings'],
  lead: ['task', 'gate', 'settings', 'report'],
  researcher: ['task', 'report', 'browse'],
  developer: ['task', 'build', 'browse', 'report'],
  coder: ['task', 'build', 'report'],
  designer: ['task', 'design', 'report'],
  tester: ['task', 'test', 'report'],
  reviewer: ['task', 'review', 'gate', 'report'],
  ops: ['task', 'build', 'deploy', 'report'],
  integration: ['task', 'connect', 'report'],
  support: ['task', 'report', 'chat'],
  finance: ['task', 'payment', 'report'],
  viewer: ['read']
};

export const ROLES = Object.keys(ROLE_PERMISSIONS);

function defaults() {
  return {
    active: 'guest',
    accounts: [{
      id: 'guest', name: 'Local workspace', email: '', role: 'owner',
      createdAt: new Date().toISOString()
    }]
  };
}

export function readAccounts() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    if (!raw || !Array.isArray(raw.accounts) || !raw.accounts.length) return defaults();
    const base = defaults();
    return { active: raw.active || base.active, accounts: raw.accounts };
  } catch {
    return defaults();
  }
}

export function writeAccounts(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* storage may be full */ }
  return model;
}

export function currentAccount() {
  const m = readAccounts();
  return m.accounts.find(a => a.id === m.active) || m.accounts[0];
}

export function can(permission, account) {
  const a = account || currentAccount();
  if (!a) return false;
  return (ROLE_PERMISSIONS[a.role] || ROLE_PERMISSIONS.viewer).includes(permission);
}

export function createAccount({ name, email = '', role = 'viewer' }) {
  const m = readAccounts();
  const clean = String(name || '').trim();
  if (!clean) return null;
  const safeRole = ROLES.includes(role) ? role : 'viewer';
  const account = {
    id: 'acct-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2, 7),
    name: clean.slice(0, 80), email: String(email || '').trim().slice(0, 160),
    role: safeRole, createdAt: new Date().toISOString()
  };
  m.accounts.push(account);
  writeAccounts(m);
  bus.dispatch('account-created', { detail: account.name });
  return account;
}

export function switchAccount(id) {
  const m = readAccounts();
  if (!m.accounts.some(a => a.id === id)) return false;
  m.active = id;
  writeAccounts(m);
  bus.dispatch('account-switched', { detail: id });
  return true;
}

export function removeAccount(id) {
  const m = readAccounts();
  if (id === 'guest' || m.accounts.length <= 1) return false;
  m.accounts = m.accounts.filter(a => a.id !== id);
  if (m.active === id) m.active = m.accounts[0].id;
  writeAccounts(m);
  bus.dispatch('account-removed', { detail: id });
  return true;
}

export function listAccounts() {
  const m = readAccounts();
  return { accounts: m.accounts, active: m.active };
}

export function permissionsFor(role) {
  return (ROLE_PERMISSIONS[role] || ROLE_PERMISSIONS.viewer).slice();
}

if (typeof window !== 'undefined') {
  window.PFV1_ACCOUNTS = {
    listAccounts, createAccount, switchAccount, removeAccount,
    currentAccount, can, permissionsFor, roles: ROLES
  };
}
