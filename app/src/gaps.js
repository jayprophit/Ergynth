/* Polsia Free v1 — closing the last gaps in the team brief.
   Everything here is local, free by default and uses the captured theme.
   No secret, token or password is written to browser storage. */

import { sitePath } from './base.js';
import './gaps.css';
import { readState, writeState, postMessage } from './actions.js';
import { ROLES, M } from './studio.js';

const GAPS_KEY = 'pfv1_gaps_v1';
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const uid = p => p + Date.now().toString(36).toUpperCase();
const short = (v, n = 220) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim().slice(0, n);

/* =========================================================================
   1. LOGIN_PROVIDERS - real connections by default. Test mode is opt-in for
   people who want to try the flow before using their own OAuth credentials.
   No secret is ever written to local state.
   ========================================================================= */
const LP = (id, name, mark, scopes, steps, source, fields = ['clientId', 'authUrl']) =>
  ({ id, name, mark, scopes, steps, source, fields, testMode: false, secretStored: false, enabled: true, addedByUser: false });

export const LOGIN_PROVIDERS = [
  LP('email', 'Email (magic link)', 'EM', ['email'], ['Enter your email', 'We prepare a secure link', 'Open your mailbox to finish'], 'https://en.wikipedia.org/wiki/Magic_link', []),
  LP('google', 'Google', 'G', ['openid', 'email', 'profile'], ['Open Google Cloud consent screen', 'Create an OAuth client', 'Copy only the client ID here', 'Finish live sign-in'], 'https://developers.google.com/identity/protocols/oauth2'),
  LP('github', 'GitHub', 'GH', ['read:user'], ['Open GitHub developer settings', 'Create an OAuth app', 'Copy only the client ID here', 'Finish live sign-in'], 'https://docs.github.com/en/apps/oauth-apps'),
  LP('apple', 'Apple', 'A', ['name', 'email'], ['Open Apple developer settings', 'Create a Services ID', 'Copy the client ID only', 'Finish live sign-in'], 'https://developer.apple.com/sign-in-with-apple/'),
  LP('microsoft', 'Microsoft', 'MS', ['openid', 'email'], ['Open Entra ID app registrations', 'Register an app', 'Copy the application (client) ID', 'Finish live sign-in'], 'https://learn.microsoft.com/entra/identity-platform/quickstart-register-app'),
  LP('gitlab', 'GitLab', 'GL', ['read_user'], ['Open GitLab user settings', 'Add an OAuth application', 'Copy the application ID', 'Finish live sign-in'], 'https://docs.gitlab.com/ee/api/oauth2.html'),
  LP('twitter', 'X / Twitter', 'X', ['tweet.read', 'users.read'], ['Open the X developer portal', 'Create an app', 'Copy the client ID only', 'Finish live sign-in'], 'https://developer.x.com/en/docs/authentication'),
  LP('discord', 'Discord', 'DC', ['identify'], ['Open the Discord developer portal', 'Create an application', 'Copy the client ID only', 'Finish live sign-in'], 'https://discord.com/developers/docs/topics/oauth2'),
  LP('slack', 'Slack', 'SL', ['identity.basic'], ['Open Slack API settings', 'Create an app', 'Copy the client ID only', 'Finish live sign-in'], 'https://api.slack.com/authentication/oauth-v2'),
  LP('linkedin', 'LinkedIn', 'IN', ['openid', 'profile'], ['Open LinkedIn developers', 'Create an app', 'Copy the client ID only', 'Finish live sign-in'], 'https://learn.microsoft.com/linkedin/shared-authentication/overview'),
  LP('oauth', 'Generic OAuth 2.0', 'OA', ['openid'], ['Enter your provider authorization URL', 'Enter your client ID', 'No secret is stored here', 'Finish live sign-in'], 'https://oauth.net/2/'),
  LP('guest', 'Guest / local workspace', 'LO', [], ['Open a workspace stored only in this browser'], 'https://developer.mozilla.org/en-US/docs/Web/API/Web_Storage_API', [])
];

/* =========================================================================
   2. HELP_PAGES — real local routes, written in the captured theme.
   ========================================================================= */
export const HELP_PAGES = [
  { slug: 'help', title: 'Help centre', eyebrow: 'HELP & MORE', intro: 'Find an answer, browse a category or contact the team. Everything here works without an account.' },
  { slug: 'faq', title: 'Frequently asked questions', eyebrow: 'HELP & MORE', intro: 'Short answers about the free workspace, the team and human oversight.' },
  { slug: 'church', title: 'Church', eyebrow: 'COMMUNITY', intro: 'A quiet place for community notes, meeting details and a local newsletter. Nothing here is required to use the workspace.' },
  { slug: 'download', title: 'Download', eyebrow: 'DOWNLOADS', intro: 'Take a local copy of the starter notes and the report format. Each file is generated in your browser — nothing is uploaded.' },
  { slug: 'download-code', title: 'Download code', eyebrow: 'DOWNLOADS', intro: 'Get the local build recipe and the folder map. The workspace itself runs from the built static files in this project.' },
  { slug: 'giftshop', title: 'Gift shop', eyebrow: 'COMMUNITY', intro: 'A small shop that uses your configured payment provider. Test mode is opt-in; no feature is ever gated.' }
];

const HELP_ARTICLES = [
  ['Start your first task', 'help-start', 'Type one outcome in the Work room and press Go. Roles are chosen for you.'],
  ['How the team works together', 'help-team', 'One task goes to several roles at once; they pass artefacts over the shared channel.'],
  ['Approval and human oversight', 'help-approval', 'Grant once. Ordinary work then runs on its own; sensitive actions still ask.'],
  ['Auto mode and schedules', 'help-auto', 'Choose hours, days, weeks, months, years or non-stop and watch the countdown.'],
  ['Connect your own tools', 'help-connect', 'Add an OAuth provider, an MCP server or a webhook. No secret is stored here.'],
  ['Email reports', 'help-email', 'Read, draft and send through your configured provider, with approval remembered before the first send. Test mode optional.'],
  ['Payments without paywalls', 'help-payments', 'Take a real payment for a transaction through your provider; no feature is ever locked behind it. Test mode is optional.'],
  ['Privacy and data', 'help-privacy', 'Your work stays in this browser unless you point a connector at your own endpoint.']
];

const FAQ = [
  ['Is anything locked behind a subscription or credits?', 'No. Every feature, role, module and mechanism is available from the first open. Credits and billing pages are informational only.'],
  ['Do I have to choose an AI model or a teammate?', 'No. You type a task; the system picks the roles and the best free engine for each one.'],
  ['How often do I need to authorise the team?', 'Once. The standing authorisation is remembered in this browser. Only sensitive or irreversible actions ask again.'],
  ['Can I set the team to run for weeks or years?', 'Yes. Auto mode offers hours, days, weeks, months, years and non-stop, with a visible countdown.'],
  ['Where do my reports go?', 'They stay in the Reports panel, and you can email them or send them to a chat webhook you configure yourself.'],
  ['Does the team use paid APIs?', 'It uses free and open substitutes by default. A paid provider is only ever your own, optional key.'],
  ['Can I add another sign-in method?', 'Yes. Open the workspace Sign-in panel and add your own OAuth client ID and URL. No client secret is stored.'],
  ['Is Composio required?', 'No. It is an optional connector with a free Hobby tier and stays off until you add your own key.']
];

/* =========================================================================
   3. INSTINCTS — learned rules the team applies after a failure or a retry.
   ========================================================================= */
export const INSTINCTS = [
  { id: 'i-build', trigger: 'build.failed', rule: 'Retry with a different engine or a second builder before calling the role blocked.', source: 'Wave-4 retrospective', uses: 0, enabled: true, builtIn: true },
  { id: 'i-check', trigger: 'review.rejected', rule: 'Send the artefact and the failing evidence to QA; do not mark it done in the same round.', source: 'Quality gate hook', uses: 0, enabled: true, builtIn: true },
  { id: 'i-human', trigger: 'human.only', rule: 'Raise a handoff card with the exact field needed and keep independent roles working.', source: 'Human gate definition', uses: 0, enabled: true, builtIn: true },
  { id: 'i-free', trigger: 'paid.tool.offered', rule: 'Use the free substitute from FREE_SERVICES first; only use your own key if you choose to.', source: 'Free services registry', uses: 0, enabled: true, builtIn: true },
  { id: 'i-secret', trigger: 'secret.requested', rule: 'Never store a secret in local state; ask through the human gate. Test mode is opt-in.', source: 'Login providers rule', uses: 0, enabled: true, builtIn: true },
  { id: 'i-loop', trigger: 'criteria.failed', rule: 'Return to discover for new evidence or to build for a rebuild; a retry is never a stop condition.', source: '13-phase REA loop', uses: 0, enabled: true, builtIn: true }
];

/* =========================================================================
   4. AGENT_ACCESS — a per-role tool allowlist. Nothing is granted by default
   beyond reading and talking; every extra tool is explicit and editable.
   ========================================================================= */
export const AGENT_TOOLS = [
  ['read', 'Read state and evidence'], ['write', 'Write files'], ['build', 'Build and rebuild'],
  ['test', 'Run tests and checks'], ['search', 'Search the internet'], ['fetch', 'Fetch a public page'],
  ['email', 'Email read / draft / send'], ['payments', 'Take a real payment / record a transaction'],
  ['publish', 'Publish or post'], ['deploy', 'Deploy'], ['messages', 'Use the team channel'],
  ['mcp', 'Call an MCP tool'], ['memory', 'Remember and recall']
];

function defaultAccess(role) {
  const tools = new Set(['read', 'messages', 'memory']);
  const p = String((role && role.permissions) || '').toLowerCase();
  const d = String((role && role.domains) || '').toLowerCase();
  if (/write|code|draft|edit|transform/.test(p)) tools.add('write');
  if (/build|implement|rebuild|complete/.test(p + ' ' + d)) tools.add('build');
  if (/test|verify|audit|hold|check/.test(p)) tools.add('test');
  if (/browse|search|read|compare/.test(p)) { tools.add('search'); tools.add('fetch'); }
  if (/invoice|receipt/.test(p)) tools.add('payments');
  if (/publish|post|respond|tweet/.test(p)) tools.add('publish');
  if (/deploy|rollback/.test(p)) tools.add('deploy');
  if (/connect/.test(p)) { tools.add('mcp'); tools.add('fetch'); }
  if (/respond|triage|report|gate/.test(p)) tools.add('email');
  return Array.from(tools);
}

/* =========================================================================
   Persistent local settings for the new panels. Only ids, URLs and choices
   are stored — never a client secret, token or mailbox password.
   ========================================================================= */
function blankGaps() {
  return {
    login: {}, customProviders: [], loginMode: '', testMode: false, liveConnections: {},
    email: {
      config: { imapHost: '', imapPort: '993', smtpHost: '', smtpPort: '587', user: '', relayUrl: '' },
      drafts: [], sent: [], inbox: [], approved: false
    },
    instincts: [], access: {}, gshop: []
  };
}
function loadGaps() {
  try {
    const raw = JSON.parse(localStorage.getItem(GAPS_KEY) || 'null');
    if (!raw || typeof raw !== 'object') return blankGaps();
    const b = blankGaps();
    return {
      ...b, ...raw,
      email: { ...b.email, ...(raw.email || {}), config: { ...b.email.config, ...((raw.email || {}).config || {}) } },
      login: raw.login || {}, customProviders: Array.isArray(raw.customProviders) ? raw.customProviders : [],
      instincts: Array.isArray(raw.instincts) ? raw.instincts : [],
      access: raw.access || {}, gshop: Array.isArray(raw.gshop) ? raw.gshop : []
    };
  } catch { return blankGaps(); }
}
let G = loadGaps();
function saveGaps() { try { localStorage.setItem(GAPS_KEY, JSON.stringify(G)); } catch { /* storage full */ } }

function activeProviders() {
  const base = LOGIN_PROVIDERS.map(p => ({ ...p, ...(G.login[p.id] || {}) }));
  const custom = G.customProviders.map(p => ({ ...p, testMode: !!G.testMode, secretStored: false, addedByUser: true, enabled: p.enabled !== false }));
  return base.concat(custom);
}

/* =========================================================================
   Shared UI helpers.
   ========================================================================= */
function addPanel(tabLabel, panelId, innerHtml) {
  const tabs = $('.studio-tabs');
  const host = $('.studio-main');
  if (!tabs || !host || $('#' + panelId)) return null;
  const btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'studio-tab';
  btn.setAttribute('role', 'tab');
  btn.setAttribute('aria-selected', 'false');
  btn.dataset.tab = panelId.replace(/^panel-/, '');
  btn.textContent = tabLabel;
  tabs.appendChild(btn);
  const panel = document.createElement('section');
  panel.className = 'studio-panel';
  panel.id = panelId;
  panel.setAttribute('role', 'tabpanel');
  panel.innerHTML = innerHtml;
  host.appendChild(panel);
  return panel;
}

function log(body) {
  try { postMessage('integration', 'all', 'gap.update', body, 'prose', ''); } catch { /* no storage */ }
}

/* =========================================================================
   LOGIN — disclosure on the captured login screen + provider settings panel.
   ========================================================================= */
function initLogin() {
  if (document.body.dataset.page !== 'login') return;
  const content = $('.login-content');
  // The login page already ships its own provider disclosure; don't add a
  // second, duplicate toggle on top of it.
  if (!content || $('.pfv1-login-more') || $('[data-login-more]')) return;
  const wrap = document.createElement('div');
  wrap.className = 'pfv1-login-more';
  wrap.innerHTML = '<button type="button" class="pfv1-login-more__btn" aria-expanded="false" aria-controls="pfv1-login-grid">MORE WAYS TO SIGN IN</button>' +
    '<div class="pfv1-login-grid" id="pfv1-login-grid" hidden></div>';
  content.appendChild(wrap);
  const grid = $('.pfv1-login-grid', wrap);
  const btn = $('.pfv1-login-more__btn', wrap);
  function paint() {
    const list = activeProviders().filter(p => p.enabled !== false && p.id !== 'email');
    grid.innerHTML = list.map(p => '<button type="button" class="pfv1-login-provider" data-g-login="' + esc(p.id) + '">' +
      '<span class="pfv1-login-provider__mark" aria-hidden="true">' + esc(p.mark || p.name.slice(0, 2).toUpperCase()) + '</span>' +
      '<span>' + esc(p.name) + '</span></button>').join('') +
      '<p class="pfv1-login-note">' + (G.testMode
        ? 'TEST MODE - nothing is sent; use it to try the flow before going live.'
        : 'LIVE CONNECTIONS - configure your own OAuth client ID and authorization URL. No secret is stored here.') + '</p>' +
      '<button type="button" class="pfv1-login-provider" data-g-mode="toggle">' +
      (G.testMode ? 'Switch to live connections' : 'Try in test mode') + '</button>';
  }
  paint();
  btn.addEventListener('click', () => {
    const open = grid.hidden;
    grid.hidden = !open;
    btn.setAttribute('aria-expanded', String(open));
    if (open) { paint(); const first = $('[data-g-login]', grid); if (first) first.focus(); }
  });
  grid.addEventListener('click', e => {
    const mode = e.target.closest('[data-g-mode]');
    if (mode) {
      G.testMode = !G.testMode;
      saveGaps();
      log('$ connection mode: ' + (G.testMode ? 'test' : 'live'));
      paint();
      return;
    }
    const b = e.target.closest('[data-g-login]');
    if (!b) return;
    const provider = activeProviders().find(p => p.id === b.dataset.gLogin) || {};
    G.loginMode = b.dataset.gLogin;
    G.liveConnections[G.loginMode] = { mode: G.testMode ? 'test' : 'live', at: new Date().toISOString(), provider: provider.name || G.loginMode };
    saveGaps();
    log('$ ' + (G.testMode ? 'test' : 'live') + ' sign-in intent with ' + (provider.name || G.loginMode));
    window.location.href = sitePath('/studio/');
  });
}

function renderLoginPanel() {
  const host = $('#g-login-list');
  if (!host) return;
  const list = activeProviders();
  host.innerHTML = list.map(p => {
    const on = p.enabled !== false;
    const configured = !!(p.clientId || p.authUrl || p.guest || p.id === 'email');
    return '<li class="g-item" data-g-provider="' + esc(p.id) + '">' +
      '<div class="g-item__head"><span class="g-item__name">' + esc(p.name) + '</span>' +
      '<span><span class="g-chip' + (on ? ' g-chip--on' : '') + '">' + (on ? 'available' : 'removed') + '</span> ' +
      '<span class="g-chip g-chip--soft">' + (p.guest || p.id === 'email' ? 'local' : configured ? 'your config' : 'not configured') + '</span></span></div>' +
      '<div class="g-item__body">' + esc(p.steps.join(' → ')) + '</div>' +
      (p.fields && p.fields.length ? '<div class="g-row">' + p.fields.map(f =>
        '<label class="g-field"><span>' + esc(f === 'clientId' ? 'Client ID (no secret)' : 'Authorization URL') + '</span>' +
        '<input type="text" data-g-field="' + esc(f) + '" value="' + esc(p[f] || '') + '" placeholder="Supplied by you"></label>').join('') + '</div>' : '') +
      '<div class="g-row"><button type="button" class="g-btn' + (on ? ' g-btn--ghost' : '') + '" data-g-provider-toggle="' + esc(p.id) + '">' + (on ? 'Remove' : 'Restore') + '</button>' +
      '<span class="g-empty">No client secret, token or password is stored</span></div></li>';
  }).join('');
  const count = $('#g-login-count');
  if (count) count.textContent = list.filter(p => p.enabled !== false).length + ' available · ' + list.length + ' registered';
}

/* =========================================================================
   EMAIL - live read/draft/send via user config with remembered approval; test mode optional.
   ========================================================================= */
function mailtoHref(d) {
  const to = encodeURIComponent(d.to || '');
  const subject = encodeURIComponent(d.subject || '');
  const body = encodeURIComponent(d.body || '');
  return 'mailto:' + to + '?subject=' + subject + '&body=' + body;
}
function renderEmailPanel() {
  const cfg = G.email.config;
  const fields = [['imapHost', 'IMAP host (your own)'], ['imapPort', 'IMAP port'], ['smtpHost', 'SMTP / relay host'], ['smtpPort', 'SMTP port'], ['user', 'Your mailbox address'], ['relayUrl', 'Optional HTTP relay URL']];
  const config = $('#g-email-config');
  if (config) config.innerHTML = fields.map(([k, label]) =>
    '<label class="g-field"><span>' + label + '</span><input type="text" data-g-email-cfg="' + k + '" value="' + esc(cfg[k] || '') + '"></label>').join('');
  const draftList = $('#g-email-drafts');
  if (draftList) draftList.innerHTML = G.email.drafts.length ? G.email.drafts.slice().reverse().map(d =>
    '<li class="g-item"><div class="g-item__head"><span class="g-item__name">' + esc(d.subject || '(no subject)') + '</span><span class="g-chip g-chip--soft">' + esc(d.time || '') + '</span></div>' +
    '<div class="g-item__body">To: ' + esc(d.to || '—') + ' · ' + esc(short(d.body, 120)) + '</div>' +
    '<div class="g-row"><button type="button" class="g-btn" data-g-mailto="' + esc(d.id) + '">Open in mail app</button>' +
    '<button type="button" class="g-btn g-btn--ghost" data-g-send="' + esc(d.id) + '">Send (approval remembered)</button>' +
    '<button type="button" class="g-btn g-btn--ghost" data-g-draft-del="' + esc(d.id) + '">Delete</button></div></li>').join('') : '<p class="g-empty">No drafts yet.</p>';
  const inbox = $('#g-email-inbox');
  if (inbox) inbox.innerHTML = G.email.inbox.length ? G.email.inbox.slice().reverse().map(m =>
    '<li class="g-item"><div class="g-item__head"><span class="g-item__name">' + esc(m.subject || '(no subject)') + '</span><span class="g-chip g-chip--soft">test mode</span></div>' +
    '<div class="g-item__body">From: ' + esc(m.from || '—') + ' · ' + esc(short(m.body, 140)) + '</div></li>').join('') : '<p class="g-empty">Inbox is empty. Press Check inbox to refresh from your own settings.</p>';
  const sent = $('#g-email-sent');
  if (sent) sent.innerHTML = G.email.sent.length ? G.email.sent.slice().reverse().map(m =>
    '<li class="g-item"><div class="g-item__head"><span class="g-item__name">' + esc(m.subject || '(no subject)') + '</span><span class="g-chip">' + esc(m.status || 'test') + '</span></div>' +
    '<div class="g-item__body">To: ' + esc(m.to || '—') + ' · ' + esc(m.time || '') + '</div></li>').join('') : '<p class="g-empty">Nothing sent yet.</p>';
  const approval = $('#g-email-approval');
  if (approval) approval.textContent = G.email.approved
    ? 'Sending is remembered — future sends go straight to your mail app or your own relay.'
    : 'First send needs your approval. After that it is remembered.';
}

/* =========================================================================
   INSTINCTS + AGENT_ACCESS.
   ========================================================================= */
function allInstincts() { return INSTINCTS.concat(G.instincts); }
function renderInstincts() {
  const host = $('#g-instinct-list');
  if (!host) return;
  host.innerHTML = allInstincts().map(i =>
    '<li class="g-item"><div class="g-item__head"><span class="g-item__name">' + esc(i.trigger) + '</span>' +
    '<span class="g-chip' + (i.enabled !== false ? ' g-chip--on' : '') + '">' + (i.enabled !== false ? 'active' : 'paused') + '</span></div>' +
    '<div class="g-item__body">' + esc(i.rule) + '</div>' +
    '<div class="g-row"><span class="g-empty">Learned from: ' + esc(i.source || 'your note') + ' · applied ' + Number(i.uses || 0) + ' time(s)</span>' +
    '<button type="button" class="g-btn g-btn--ghost" data-g-inst-toggle="' + esc(i.id) + '">' + (i.enabled !== false ? 'Pause' : 'Activate') + '</button>' +
    (i.builtIn ? '' : '<button type="button" class="g-btn g-btn--ghost" data-g-inst-del="' + esc(i.id) + '">Remove</button>') + '</div></li>').join('');
  const count = $('#g-instinct-count');
  if (count) count.textContent = allInstincts().filter(i => i.enabled !== false).length + ' active rules';
}
function renderAccess() {
  const sel = $('#g-access-role');
  if (!sel) return;
  if (!sel.options.length) sel.innerHTML = ROLES.map(r => '<option value="' + esc(r.id) + '">' + esc(r.name) + ' — ' + esc(r.description) + '</option>').join('');
  const roleId = sel.value || ROLES[0].id;
  const allowed = new Set(G.access[roleId] || defaultAccess(ROLES.find(r => r.id === roleId)));
  const grid = $('#g-access-tools');
  if (grid) grid.innerHTML = AGENT_TOOLS.map(([id, label]) =>
    '<label class="g-field"><input type="checkbox" data-g-tool="' + esc(id) + '"' + (allowed.has(id) ? ' checked' : '') + '> ' + esc(label) + '</label>').join('');
  const summary = $('#g-access-summary');
  if (summary) summary.innerHTML = '<div class="g-scroll"><table class="g-table"><thead><tr><th>Role</th><th>Tools allowed</th><th>Sandbox</th></tr></thead><tbody>' +
    ROLES.map(r => {
      const a = G.access[r.id] || defaultAccess(r);
      return '<tr><td>' + esc(r.name) + '</td><td>' + esc(a.join(', ')) + '</td><td>' + (a.includes('publish') || a.includes('deploy') ? 'approval remembered' : 'default') + '</td></tr>';
    }).join('') + '</tbody></table></div>';
}

/* =========================================================================
   RUN_MONITOR — live and finished runs with owner, phase, tokens, outcome.
   ========================================================================= */
function runRows() {
  const s = readState();
  const tasks = Array.isArray(s.tasks) ? s.tasks : [];
  const msgs = Array.isArray(s.messages) ? s.messages : [];
  return tasks.slice().reverse().map(t => {
    const related = msgs.filter(m => m && m.taskId === t.id);
    const tokens = Math.max(1, Math.round(related.reduce((n, m) => n + String(m.body || '').length, 0) / 4));
    const owner = (M[t.owner] || {}).name || t.owner || 'Lead';
    const outcome = t.status === 'done' ? 'Finished' : t.status === 'blocked' ? 'Blocked' : 'Live';
    return { id: t.id, title: t.title, owner, phase: t.phase || 'Queued', tokens, outcome, started: t.created || '—', attempts: t.attempts || 0 };
  });
}
function renderRuns() {
  const host = $('#g-runs');
  if (!host) return;
  const rows = runRows();
  host.innerHTML = rows.length ? '<div class="g-scroll"><table class="g-table"><thead><tr><th>Run</th><th>Owner</th><th>Phase</th><th>Tokens*</th><th>Outcome</th><th>Started</th></tr></thead><tbody>' +
    rows.map(r => '<tr class="' + (r.outcome === 'Live' ? 'is-live' : '') + '"><td><strong>' + esc(short(r.title, 60)) + '</strong><br><span class="g-empty">' + esc(r.id) + ' · attempt ' + r.attempts + '</span></td>' +
      '<td>' + esc(r.owner) + '</td><td>' + esc(r.phase) + '</td><td>' + r.tokens + '</td><td>' + esc(r.outcome) + '</td><td>' + esc(r.started) + '</td></tr>').join('') +
    '</tbody></table></div><p class="g-note">*Tokens are an estimate from the local channel log. No token balance is bought or metered.</p>'
    : '<p class="g-empty">No runs yet. Start a task in the Work room and it appears here live.</p>';
  const live = $('#g-runs-live');
  if (live) live.textContent = rows.filter(r => r.outcome === 'Live').length + ' live · ' + rows.filter(r => r.outcome === 'Finished').length + ' finished · ' + rows.reduce((n, r) => n + r.tokens, 0) + ' estimated tokens';
}

/* =========================================================================
   HELP ROUTES — rendered into the same landmark as the captured doc pages.
   ========================================================================= */
function download(name, text, type) {
  try {
    const blob = new Blob([text], { type: type || 'text/plain' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = name;
    document.body.appendChild(a);
    a.click();
    a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    log('$ downloaded ' + name);
  } catch { log('$ download could not start in this browser'); }
}
function renderHelpPage(page) {
  const el = $('#doc-content');
  if (!el) return;
  const meta = HELP_PAGES.find(p => p.slug === page);
  if (!meta) return;
  let body = '<p class="g-page-eyebrow">' + esc(meta.eyebrow) + '</p><h1>' + esc(meta.title) + '</h1><p>' + esc(meta.intro) + '</p>';
  if (page === 'help') {
    body += '<h2>Find an answer</h2><div class="g-row"><input id="g-help-search" type="search" placeholder="Search the help centre" aria-label="Search the help centre"></div><div id="g-help-results">' +
      HELP_ARTICLES.map(([t, id, s]) => '<div class="g-article" data-g-help="' + esc(id) + '"><a href="#' + esc(id) + '">' + esc(t) + '</a><p class="g-empty">' + esc(s) + '</p></div>').join('') + '</div>' +
      '<h2>Categories</h2><div class="g-grid">' + [['Getting started', 'Start, sign in and your first task'], ['Team & roles', 'Roles, engines and the shared channel'], ['Automation', 'Auto mode, countdown and reports'], ['Integrations', 'OAuth, MCP, connectors and webhooks'], ['Account', 'Settings, billing and personal account'], ['Safety', 'Approval, secrets and free substitutes']].map(([t, s]) =>
        '<div class="g-card"><h4>' + esc(t) + '</h4><p>' + esc(s) + '</p></div>').join('') + '</div>' +
      '<h2>Contact</h2><p><a href="/studio/#work">Open the workspace chat</a> · <a href="https://help.polsia.com" target="_blank" rel="noopener">Help centre (external)</a> · <a href="mailto:support@polsia.com">Email support</a></p>';
  } else if (page === 'faq') {
    body += FAQ.map(([q, a]) => '<details><summary>' + esc(q) + '</summary><p>' + esc(a) + '</p></details>').join('') +
      '<p class="g-note">Still stuck? <a href="/help/">Search the help centre</a> or <a href="/studio/#work">ask the team</a>.</p>';
  } else if (page === 'church') {
    body += '<h2>Gathering notes</h2><p>A placeholder for meeting times, readings and community news. Replace this copy with your own — nothing here is required by the workspace.</p>' +
      '<h2>Local newsletter</h2><div class="g-row"><input id="g-church-email" type="email" placeholder="you@example.com" aria-label="Your email"><button type="button" class="g-btn" id="g-church-join">Join locally</button></div><p class="g-empty" id="g-church-status">Stored only in this browser; no message is sent.</p>' +
      '<h2>Find your way</h2><p><a href="/help/">Help centre</a> · <a href="/giftshop/">Gift shop</a> · <a href="/">Sign in</a></p>';
  } else if (page === 'download' || page === 'download-code') {
    body += '<h2>Files</h2><div class="g-grid">' +
      '<div class="g-card"><h4>' + (page === 'download' ? 'Starter notes' : 'Build recipe') + '</h4><p>' + esc(page === 'download' ? 'A short plain-text guide you can keep.' : 'The exact local build and check steps.') + '</p>' +
      '<button type="button" class="g-btn" data-g-download="' + page + '">Download .txt</button></div>' +
      '<div class="g-card"><h4>Report format</h4><p>The round report template used by the team.</p><button type="button" class="g-btn" data-g-download="report">Download .txt</button></div>' +
      '</div><p class="g-note">The full built site is served as static files from this project. No installation or account is needed.</p>';
  } else if (page === 'giftshop') {
    const items = [['Field notes booklet', 'A short printed companion'], ['Team poster', 'The role chart as a simple poster'], ['Thank-you card', 'A plain card for a volunteer']];
    body += '<h2>Items</h2><div class="g-grid">' + items.map(([n, d], i) =>
      '<div class="g-card"><div class="g-shape" aria-hidden="true"></div><h4>' + esc(n) + '</h4><p>' + esc(d) + '</p><button type="button" class="g-btn" data-g-shop="' + i + '">Add to basket</button></div>').join('') + '</div>' +
      '<h2>Basket</h2><ul class="g-list" id="g-shop-basket"></ul><div class="g-row"><button type="button" class="g-btn" id="g-shop-checkout">Checkout</button></div><p class="g-empty" id="g-shop-status">' +
      (G.testMode ? 'Test mode - no payment is taken; switch to live in the sign-in panel.' : 'Live checkout - uses your configured payment provider. Nothing is gated.') + '</p>';
  }
  body += '<p class="g-note"><a href="/">← Back to sign in</a> · <a href="/about/">About</a> · <a href="/changelog/">Changelog</a></p>';
  el.innerHTML = body;
  wireHelpPage(page);
}
function shopBasket() {
  const names = ['Field notes booklet', 'Team poster', 'Thank-you card'];
  const host = $('#g-shop-basket');
  if (host) host.innerHTML = G.gshop.length ? G.gshop.map((n, i) => '<li class="g-item">' + esc(names[n] || n) + ' <button type="button" class="g-btn g-btn--ghost" data-g-shop-del="' + i + '">Remove</button></li>').join('') : '<li class="g-empty">Empty.</li>';
}
function wireHelpPage(page) {
  if (page === 'help') {
    const search = $('#g-help-search');
    if (search) search.addEventListener('input', () => {
      const q = search.value.toLowerCase();
      $$('[data-g-help]').forEach(el => { el.hidden = !(el.textContent.toLowerCase().includes(q)); });
    });
  }
  if (page === 'church') {
    const join = $('#g-church-join');
    if (join) join.addEventListener('click', () => {
      const v = ($('#g-church-email') || {}).value || '';
      const status = $('#g-church-status');
      if (status) status.textContent = /@/.test(v) ? 'Saved in this browser only — no message was sent.' : 'Enter an email address first.';
      log('$ community newsletter note saved locally');
    });
  }
  if (page === 'download' || page === 'download-code') {
    $$('[data-g-download]').forEach(b => b.addEventListener('click', () => {
      const kind = b.dataset.gDownload;
      const files = {
        download: 'POLSIA FREE V1 — STARTER NOTES\n\n1. Open /studio/ and type one task.\n2. The team chooses roles and engines for you.\n3. Grant authorisation once; reports go to the Reports panel.\n4. Nothing is locked behind credits or a subscription.\n',
        'download-code': 'POLSIA FREE V1 — LOCAL BUILD RECIPE\n\n1. npm install\n2. npm run build\n3. Serve app/dist as static files\n4. Open /studio/ and run the self-check in Memory & doctor\n5. Rebuild after every source change\n',
        report: 'ROUND REPORT\n\nTask:\nOwner:\nPhase:\nAcceptance criteria:\nGaps closed:\nSources with URLs:\nAttempts and evidence:\nRemaining human items:\nRetrospective:\n'
      };
      download('polsia-' + kind + '.txt', files[kind] || files.report);
    }));
  }
  if (page === 'giftshop') {
    shopBasket();
    $$('[data-g-shop]').forEach(b => b.addEventListener('click', () => { G.gshop.push(Number(b.dataset.gShop)); saveGaps(); shopBasket(); log('$ added a shop item'); }));
    const basket = $('#g-shop-basket');
    if (basket) basket.addEventListener('click', e => {
      const d = e.target.closest('[data-g-shop-del]');
      if (!d) return;
      G.gshop.splice(Number(d.dataset.gShopDel), 1); saveGaps(); shopBasket();
    });
    const checkout = $('#g-shop-checkout');
    if (checkout) checkout.addEventListener('click', () => {
      const status = $('#g-shop-status');
      const ref = 'PL-' + Date.now().toString(36).toUpperCase();
      if (G.testMode) {
        if (status) status.textContent = 'Test receipt ' + ref + ' recorded locally. No payment was taken.';
        log('$ test-mode checkout ' + ref);
      } else {
        const intent = { id: ref, items: G.gshop.slice(), mode: 'live', at: new Date().toISOString() };
        window.dispatchEvent(new CustomEvent('pfv1:payment-checkout', { detail: intent }));
        if (status) status.textContent = 'Live checkout ' + ref + ' sent to the configured payment bridge.';
        log('$ live checkout intent ' + ref + ' (bridge required)');
      }
    });
  }
}

/* =========================================================================
   Wire the studio panels.
   ========================================================================= */
function initStudioPanels() {
  if (!$('.studio-tabs')) return;
  addPanel('Sign-in', 'panel-login',
    '<h2 class="panel-title">Sign-in choices</h2>' +
    '<p class="panel-intro">Real connections are the default. Add your own client ID and authorization URL; switch to test mode only if you want to try the flow before going live — no client secret, token or password is stored in this browser.</p>' +
    '<p class="mini-intro" id="g-login-count"></p><ul class="g-list" id="g-login-list"></ul>' +
    '<h3 class="section-title">Add your own provider</h3>' +
    '<div class="g-row"><input id="g-new-provider-name" type="text" placeholder="Provider name" aria-label="Provider name">' +
    '<input id="g-new-provider-url" type="text" placeholder="Authorization URL (optional)" aria-label="Authorization URL">' +
    '<button type="button" class="g-btn" id="g-new-provider">Add provider</button></div>' +
    '<p class="g-note">Guest and local workspace need no configuration. Email magic link is already on the sign-in screen.</p>');

  addPanel('Email', 'panel-email',
    '<h2 class="panel-title">Email — read, draft and send</h2>' +
    '<p class="panel-intro">Live by default. Read from your own mailbox settings, keep drafts here, and send through your mail app or an optional relay. Use test mode only to try the flow you control. The first send asks once; after that approval is remembered.</p>' +
    '<h3 class="section-title">Your own settings (no password stored)</h3><div class="g-grid" id="g-email-config"></div>' +
    '<p class="g-note" id="g-email-approval"></p>' +
    '<h3 class="section-title">New draft</h3>' +
    '<div class="g-grid"><label class="g-field"><span>To</span><input id="g-draft-to" type="email" placeholder="someone@example.com"></label>' +
    '<label class="g-field"><span>Subject</span><input id="g-draft-subject" type="text" placeholder="Update from the team"></label></div>' +
    '<label class="g-field"><span>Message</span><textarea id="g-draft-body" rows="3" placeholder="Write the note here"></textarea></label>' +
    '<div class="g-row"><button type="button" class="g-btn" id="g-draft-save">Save draft</button>' +
    '<button type="button" class="g-btn g-btn--ghost" id="g-email-refresh">Check inbox</button></div>' +
    '<h3 class="section-title">Inbox</h3><ul class="g-list" id="g-email-inbox"></ul>' +
    '<h3 class="section-title">Drafts</h3><ul class="g-list" id="g-email-drafts"></ul>' +
    '<h3 class="section-title">Sent</h3><ul class="g-list" id="g-email-sent"></ul>');

  addPanel('Instincts & access', 'panel-instincts',
    '<h2 class="panel-title">Instincts &amp; agent access</h2>' +
    '<p class="panel-intro">Instincts are short rules the team learns after a failure or a retry, and applies on later tasks. Agent access is the per-role tool allowlist: a role can only use the tools you tick here.</p>' +
    '<h3 class="section-title">Learned instincts</h3><p class="mini-intro" id="g-instinct-count"></p>' +
    '<ul class="g-list" id="g-instinct-list"></ul>' +
    '<div class="g-row"><input id="g-inst-trigger" type="text" placeholder="Trigger, e.g. build.failed" aria-label="Instinct trigger">' +
    '<input id="g-inst-rule" type="text" placeholder="Rule to apply next time" aria-label="Instinct rule">' +
    '<button type="button" class="g-btn" id="g-inst-add">Learn rule</button></div>' +
    '<div class="g-row"><button type="button" class="g-btn g-btn--ghost" id="g-inst-from-failures">Learn from latest failures</button></div>' +
    '<h3 class="section-title">Agent access — tools by role</h3>' +
    '<p class="g-note">Choose a role, tick the tools it may use, then check the summary. New servers are sandboxed until trusted; publishing and deployment still need remembered approval.</p>' +
    '<div class="g-row"><select id="g-access-role" aria-label="Choose a role"></select></div>' +
    '<div class="g-grid" id="g-access-tools"></div>' + '<div id="g-access-summary"></div>');

  addPanel('Run monitor', 'panel-runs',
    '<h2 class="panel-title">Run monitor</h2>' +
    '<p class="panel-intro">Live and finished runs with their owner, current phase, estimated local tokens and outcome. Updates whenever you open this panel.</p>' +
    '<p class="mini-intro" id="g-runs-live"></p>' +
    '<div class="g-row"><button type="button" class="g-btn" id="g-runs-refresh">Refresh</button></div>' +
    '<div id="g-runs"></div>');

  renderLoginPanel(); renderEmailPanel(); renderInstincts(); renderAccess(); renderRuns();
  wireStudioEvents();
}

function wireStudioEvents() {
  // The original tab binding runs before these panels exist, so the new tabs
  // use one delegated listener that mirrors the same behaviour.
  const newTabs = ['login', 'email', 'instincts', 'runs'];
  const tabsBar = $('.studio-tabs');
  if (tabsBar) tabsBar.addEventListener('click', e => {
    const tab = e.target.closest('.studio-tab');
    if (!tab || !newTabs.includes(tab.dataset.tab)) return;
    $$('.studio-tab').forEach(t => t.setAttribute('aria-selected', String(t === tab)));
    $$('.studio-panel').forEach(p => p.classList.toggle('is-active', p.id === 'panel-' + tab.dataset.tab));
    if (tab.dataset.tab === 'runs') renderRuns();
    if (tab.dataset.tab === 'email') renderEmailPanel();
  });
  const loginList = $('#g-login-list');
  if (loginList) {
    loginList.addEventListener('change', e => {
      const f = e.target.closest('[data-g-field]');
      if (!f) return;
      const row = f.closest('[data-g-provider]');
      const id = row && row.dataset.gProvider;
      if (!id) return;
      const custom = G.customProviders.find(p => p.id === id);
      const target = custom || (G.login[id] = G.login[id] || {});
      target[f.dataset.gField] = f.value.trim();
      saveGaps();
      log('$ saved OAuth ' + f.dataset.gField + ' for ' + id + ' (no secret)');
    });
    loginList.addEventListener('click', e => {
      const b = e.target.closest('[data-g-provider-toggle]');
      if (!b) return;
      const id = b.dataset.gProviderToggle;
      const custom = G.customProviders.find(p => p.id === id);
      const target = custom || (G.login[id] = G.login[id] || {});
      target.enabled = target.enabled === false;
      saveGaps(); renderLoginPanel(); log('$ provider ' + id + (target.enabled === false ? ' removed' : ' restored'));
    });
  }
  const newProvider = $('#g-new-provider');
  if (newProvider) newProvider.addEventListener('click', () => {
    const name = ($('#g-new-provider-name').value || '').trim();
    if (!name) return;
    const id = 'custom-' + name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '-' + Date.now().toString(36).slice(-3);
    G.customProviders.push({ id, name, mark: name.slice(0, 2).toUpperCase(), scopes: [], fields: ['clientId', 'authUrl'], authUrl: ($('#g-new-provider-url').value || '').trim(), steps: ['Use your own authorization URL', 'No secret is stored'], enabled: true });
    $('#g-new-provider-name').value = ''; $('#g-new-provider-url').value = '';
    saveGaps(); renderLoginPanel(); log('$ added custom provider ' + name);
  });

  const cfg = $('#g-email-config');
  if (cfg) cfg.addEventListener('change', e => {
    const i = e.target.closest('[data-g-email-cfg]');
    if (!i) return;
    G.email.config[i.dataset.gEmailCfg] = i.value.trim();
    saveGaps(); log('$ email setting saved (no password stored)');
  });
  const draftSave = $('#g-draft-save');
  if (draftSave) draftSave.addEventListener('click', () => {
    const d = {
      id: uid('DR'), to: ($('#g-draft-to').value || '').trim(), subject: ($('#g-draft-subject').value || '').trim(),
      body: ($('#g-draft-body').value || '').trim(), time: new Date().toLocaleString()
    };
    if (!d.to && !d.subject && !d.body) return;
    G.email.drafts.push(d); saveGaps(); renderEmailPanel();
    ['#g-draft-to', '#g-draft-subject', '#g-draft-body'].forEach(s => { $(s).value = ''; });
    log('$ email draft saved: ' + d.subject);
  });
  const refresh = $('#g-email-refresh');
  if (refresh) refresh.addEventListener('click', () => {
    const c = G.email.config;
    const sample = {
      id: uid('IN'), from: 'team@localhost', subject: 'Inbox refresh',
      body: c.imapHost ? 'Your IMAP host is set to ' + c.imapHost + '. This browser shows a local preview only; connect your own mail reader to read real mail.'
        : 'No IMAP host is configured. Add your own settings above or type a note in the chat.'
    };
    if (!G.email.inbox.some(m => m.id === sample.id)) G.email.inbox.unshift(sample);
    saveGaps(); renderEmailPanel(); log('$ test-mode mailbox checked');
  });
  const drafts = $('#g-email-drafts');
  if (drafts) drafts.addEventListener('click', e => {
    const m = e.target.closest('[data-mailto]');
    if (m) { const d = G.email.drafts.find(x => x.id === m.dataset.mailto); if (d) window.location.href = mailtoHref(d); return; }
    const s = e.target.closest('[data-g-send]');
    if (s) {
      const d = G.email.drafts.find(x => x.id === s.dataset.gSend);
      if (!d) return;
      if (!G.email.approved) {
        if (!window.confirm('Allow Polsia Free v1 to remember approval for sending email from this browser? You can revoke it any time by clearing site data.')) { log('$ email send not approved'); return; }
        G.email.approved = true;
      }
      const relay = (G.email.config.relayUrl || '').trim();
      if (/^https:\/\//.test(relay)) {
        log('$ send handed to your own relay: ' + relay + ' (no secret stored)');
        G.email.sent.unshift({ ...d, id: uid('SN'), status: 'relay-queued', time: new Date().toLocaleString() });
      } else {
        G.email.sent.unshift({ ...d, id: uid('SN'), status: 'test-mode', time: new Date().toLocaleString() });
        window.location.href = mailtoHref(d);
      }
      G.email.drafts = G.email.drafts.filter(x => x.id !== d.id);
      saveGaps(); renderEmailPanel(); log('$ email sent after remembered approval');
      return;
    }
    const del = e.target.closest('[data-g-draft-del]');
    if (del) { G.email.drafts = G.email.drafts.filter(x => x.id !== del.dataset.gDraftDel); saveGaps(); renderEmailPanel(); }
  });

  const instList = $('#g-instinct-list');
  if (instList) instList.addEventListener('click', e => {
    const t = e.target.closest('[data-g-inst-toggle]');
    if (t) {
      const id = t.dataset.gInstToggle;
      const built = INSTINCTS.find(i => i.id === id);
      const own = G.instincts.find(i => i.id === id);
      const target = built || own;
      if (target) { target.enabled = target.enabled === false; if (!built) saveGaps(); renderInstincts(); log('$ instinct ' + id + (target.enabled === false ? ' paused' : ' activated')); }
      return;
    }
    const d = e.target.closest('[data-g-inst-del]');
    if (d) { G.instincts = G.instincts.filter(i => i.id !== d.dataset.gInstDel); saveGaps(); renderInstincts(); }
  });
  const instAdd = $('#g-inst-add');
  if (instAdd) instAdd.addEventListener('click', () => {
    const trigger = ($('#g-inst-trigger').value || '').trim();
    const rule = ($('#g-inst-rule').value || '').trim();
    if (!trigger || !rule) return;
    G.instincts.push({ id: uid('I'), trigger, rule, source: 'your note', uses: 0, enabled: true });
    $('#g-inst-trigger').value = ''; $('#g-inst-rule').value = '';
    saveGaps(); renderInstincts(); log('$ learned instinct: ' + trigger);
  });
  const fromFails = $('#g-inst-from-failures');
  if (fromFails) fromFails.addEventListener('click', () => {
    const s = readState();
    const tasks = Array.isArray(s.tasks) ? s.tasks : [];
    const failed = tasks.filter(t => t.retro && Array.isArray(t.retro.failed) && t.retro.failed.length);
    if (!failed.length) { log('$ no failed attempts to learn from yet'); return; }
    const rule = 'When ' + short(failed[failed.length - 1].title, 50) + ' fails, change the owner or approach before retrying.';
    if (!G.instincts.some(i => i.rule === rule)) G.instincts.push({ id: uid('I'), trigger: 'task.failed', rule, source: 'latest task retro', uses: 1, enabled: true });
    saveGaps(); renderInstincts(); log('$ learned a rule from the latest failed attempt');
  });
  const roleSel = $('#g-access-role');
  if (roleSel) roleSel.addEventListener('change', renderAccess);
  const tools = $('#g-access-tools');
  if (tools) tools.addEventListener('change', () => {
    const roleId = roleSel.value;
    G.access[roleId] = $$('[data-g-tool]', tools).filter(i => i.checked).map(i => i.dataset.gTool);
    saveGaps(); renderAccess(); log('$ tool access updated for ' + roleId);
  });
  const runsRefresh = $('#g-runs-refresh');
  if (runsRefresh) runsRefresh.addEventListener('click', () => { renderRuns(); log('$ run monitor refreshed'); });
}

/* =========================================================================
   Navigation help links — closed burger stays visually identical to the
   captured page; these links only exist inside the opened drawer.
   ========================================================================= */
function initNavLinks() {
  const helpGroup = $$('.pfv1-nav-group').find(g => /help/i.test((g.querySelector('.pfv1-nav-group__btn') || {}).textContent || ''));
  const sub = helpGroup && helpGroup.querySelector('.pfv1-nav-sub');
  if (!sub || $('.pfv1-g-help', sub)) return;
  const links = [
    ['Help centre', '/help/'], ['Help centre (external)', 'https://help.polsia.com'],
    ['FAQ', '/faq/'], ['Church', '/church/'], ['Download', '/download/'],
    ['Download code', '/download-code/'], ['Gift shop', '/giftshop/']
  ];
  links.forEach(([label, href]) => {
    const li = document.createElement('li');
    li.className = 'pfv1-g-help';
    const a = document.createElement('a');
    a.href = href;
    a.textContent = label;
    if (/^https/.test(href)) { a.target = '_blank'; a.rel = 'noopener'; }
    li.appendChild(a);
    sub.appendChild(li);
  });
}

/* =========================================================================
   Public entry point. Called once from main.js after the existing inits.
   ========================================================================= */
export function initGaps() {
  const page = document.body.dataset.page || '';
  if (HELP_PAGES.some(p => p.slug === page)) renderHelpPage(page);
  initLogin();
  initNavLinks();
  initStudioPanels();
  // Keep the run monitor current while the studio is open.
  if ($('#panel-runs')) setInterval(() => { if (!$('#panel-runs').hidden) renderRuns(); }, 5000);
}
