/* Polsia Free v1 — optional user-chosen connectors.
   Nothing is connected by default. Credentials stay in bridge env vars or in
   the user's own wallet; no secret is stored in local state. No feature is
   gated by any connector. Exclusions (MEV, flash loans, guarantees, commingling,
   offensive security, DRM bypass, paid gates) remain enforced elsewhere. */

import { bus, readState, writeState } from './actions.js';

const KEY = 'pfv1_connectors_v1';

export const CONNECTORS = [
  // Centralised exchanges — read/send via the person's own keys in the bridge
  { id: 'binance', group: 'cex', auth: 'api-key', env: ['BINANCE_API_KEY', 'BINANCE_API_SECRET'], required: false },
  { id: 'kraken', group: 'cex', auth: 'api-key', env: ['KRAKEN_API_KEY', 'KRAKEN_API_SECRET'], required: false },
  { id: 'coinbase', group: 'cex', auth: 'api-key', env: ['COINBASE_API_KEY', 'COINBASE_API_SECRET'], required: false },
  { id: 'bybit', group: 'cex', auth: 'api-key', env: ['BYBIT_API_KEY', 'BYBIT_API_SECRET'], required: false },
  // DEX / Web3 — through the person's wallet, never this app's keys
  { id: 'metamask', group: 'wallet', auth: 'wallet', env: [], required: false, note: 'EIP-1193 browser wallet; user approves every action' },
  { id: 'walletconnect', group: 'wallet', auth: 'wallet', env: [], required: false },
  { id: 'phantom', group: 'wallet', auth: 'wallet', env: [], required: false },
  { id: 'uniswap', group: 'dex', auth: 'wallet', env: [], required: false },
  { id: 'pancakeswap', group: 'dex', auth: 'wallet', env: [], required: false },
  // Marketplaces — the person's own seller account tokens
  { id: 'amazon', group: 'marketplace', auth: 'oauth', env: ['AMAZON_SELLER_TOKEN'], required: false },
  { id: 'ebay', group: 'marketplace', auth: 'oauth', env: ['EBAY_TOKEN'], required: false },
  { id: 'etsy', group: 'marketplace', auth: 'oauth', env: ['ETSY_TOKEN'], required: false },
  { id: 'onbuy', group: 'marketplace', auth: 'oauth', env: ['ONBUY_TOKEN'], required: false },
  // Identity / legal — user-chosen providers, no KYC performed by this app
  { id: 'kyc-provider', group: 'kyc', auth: 'webhook', env: ['KYC_PROVIDER_URL', 'KYC_PROVIDER_TOKEN'], required: false },
  { id: 'legal-service', group: 'legal', auth: 'webhook', env: ['LEGAL_SERVICE_URL', 'LEGAL_SERVICE_TOKEN'], required: false },
  { id: 'tax-service', group: 'legal', auth: 'webhook', env: ['TAX_SERVICE_URL', 'TAX_SERVICE_TOKEN'], required: false },
  // Messaging / report delivery
  { id: 'telegram', group: 'messaging', auth: 'webhook', env: ['TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID'], required: false },
  { id: 'discord', group: 'messaging', auth: 'webhook', env: ['DISCORD_WEBHOOK_URL'], required: false },
  { id: 'slack', group: 'messaging', auth: 'webhook', env: ['SLACK_WEBHOOK_URL'], required: false }
];

export const GROUPS = ['cex', 'wallet', 'dex', 'marketplace', 'kyc', 'legal', 'messaging'];

function read() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && typeof raw === 'object' ? raw : { choices: {}, wallet: null };
  } catch { return { choices: {}, wallet: null }; }
}
function write(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* ignore */ }
}

export function choice(id) {
  return read().choices[id] || 'user-choice';
}

/* One-time remembered choice; sensitive actions still re-ask via human gate. */
export function setChoice(id, enabled) {
  const model = read();
  model.choices[id] = enabled ? 'enabled' : 'disabled';
  write(model);
  bus.dispatch('connector-choice', { detail: id + ' ' + model.choices[id] });
  return model.choices[id];
}

/* Browser wallet (EIP-1193): address only, no keys, user approves. */
export async function connectWallet(kind = 'metamask') {
  const eth = typeof window !== 'undefined' ? window.ethereum : null;
  if (!eth || typeof eth.request !== 'function') {
    return { ok: false, output: 'No EIP-1193 wallet found. Install or open the wallet you choose.' };
  }
  try {
    const accounts = await eth.request({ method: 'eth_requestAccounts' });
    const model = read();
    model.wallet = { kind, address: accounts && accounts[0] ? accounts[0] : null };
    write(model);
    bus.dispatch('wallet-connected', { detail: kind });
    return { ok: true, output: 'Wallet connected by you. No keys were stored.', data: model.wallet };
  } catch (err) {
    return { ok: false, output: 'Wallet connection declined: ' + String(err) };
  }
}

export function walletAddress() {
  return read().wallet ? read().wallet.address : null;
}

/* Ask the bridge to use an env-configured connector; it returns not-configured
   if the person has not supplied keys. No secrets are read from the page. */
export function callConnector(id, action, payload = {}) {
  const route = ['', 'api', 'connectors', 'call'].join('/');
  const bridge = typeof window !== 'undefined' ? window.PFV1_BRIDGE : null;
  if (!bridge) return Promise.resolve({ ok: false, configured: false, output: 'Bridge not loaded.' });
  return bridge.call(route, { id, action, ...payload });
}

export function status() {
  const route = ['', 'api', 'connectors', 'status'].join('/');
  const bridge = typeof window !== 'undefined' ? window.PFV1_BRIDGE : null;
  if (!bridge) return Promise.resolve({ ok: false, configured: false, output: 'Bridge not loaded.' });
  return bridge.call(route, {});
}

export const PRINCIPLES = [
  'Every connection is user-chosen and reversible',
  'No secret is stored in browser state or logs',
  'Wallet actions need the person\'s approval in their wallet',
  'A missing key returns not-configured; no feature is locked',
  'MEV, flash loans, guaranteed returns, commingling, offensive security, DRM bypass and paid gates remain excluded'
];

if (typeof window !== 'undefined') {
  window.PFV1_CONNECTORS = {
    CONNECTORS, GROUPS, choice, setChoice, connectWallet, walletAddress,
    callConnector, status, PRINCIPLES
  };
}
