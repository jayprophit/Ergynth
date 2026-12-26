/* Real frontend ↔ backend integration (POL-F012), vertical slice: register,
 * sign in, create a company and a task against /api/v1 (server/).
 *
 * The API base is import.meta.env.VITE_API_BASE (default same-origin /api/v1).
 * The session token is kept in sessionStorage only (cleared when the tab
 * closes) — never in localStorage. If the backend is unreachable the page says
 * so and stays in offline demonstration mode; it never pretends a failed call
 * succeeded. This is the reference module other pages follow.
 */
import './styles.css';

const API = String((import.meta.env && import.meta.env.VITE_API_BASE) || '/api/v1').replace(/\/$/, '');
const TOKEN_KEY = 'pfv1_api_token';
const $ = (s) => document.querySelector(s);

const state = { me: null, companies: [], tasks: [], status: 'idle', message: '' };

function token() { try { return sessionStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; } }
function setToken(t) { try { t ? sessionStorage.setItem(TOKEN_KEY, t) : sessionStorage.removeItem(TOKEN_KEY); } catch { /* private mode */ } }
function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c])); }

async function api(method, path, body, auth = true) {
  const headers = { Accept: 'application/json' };
  if (body !== undefined) headers['Content-Type'] = 'application/json';
  if (auth && token()) headers.Authorization = 'Bearer ' + token();
  let res;
  try {
    res = await fetch(API + path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  } catch (err) {
    setStatus('offline', 'Backend unreachable at ' + API + ' — offline demonstration mode (nothing here is simulated).');
    return { ok: false, offline: true };
  }
  let payload = {};
  try { payload = await res.json(); } catch { /* empty body (204) */ }
  if (res.status === 401) { setToken(''); state.me = null; }
  if (!res.ok) {
    const msg = (payload && payload.error && payload.error.message) || ('HTTP ' + res.status);
    return { ok: false, status: res.status, error: msg };
  }
  return { ok: true, status: res.status, data: payload.data };
}

function setStatus(kind, text, detail) {
  state.status = kind; state.message = text; state.detail = detail || '';
  const el = $('#acct-status');
  if (el) {
    el.dataset.kind = kind;
    el.textContent = text;
    el.title = detail || '';
  }
}

function render() {
  const root = $('#acct-root');
  if (!root) return;
  if (!state.me) {
    root.innerHTML =
      '<section class="acct-card"><h2>Create an account</h2>' +
      '<form id="acct-register" novalidate>' +
      '<label class="polsia-label" for="acct-email">EMAIL</label>' +
      '<input class="polsia-labeled-input" id="acct-email" type="email" autocomplete="email" required>' +
      '<label class="polsia-label" for="acct-password">PASSWORD (10+ CHARACTERS)</label>' +
      '<input class="polsia-labeled-input" id="acct-password" type="password" autocomplete="new-password" required>' +
      '<label class="polsia-label" for="acct-tenant">WORKSPACE NAME</label>' +
      '<input class="polsia-labeled-input" id="acct-tenant" type="text" placeholder="Acme">' +
      '<button class="polsia-button polsia-button--primary" id="acct-register-btn" type="submit">CREATE ACCOUNT</button>' +
      '</form>' +
      '<form id="acct-login" novalidate>' +
      '<label class="polsia-label" for="acct-login-email">EMAIL</label>' +
      '<input class="polsia-labeled-input" id="acct-login-email" type="email" autocomplete="email" required>' +
      '<label class="polsia-label" for="acct-login-password">PASSWORD</label>' +
      '<input class="polsia-labeled-input" id="acct-login-password" type="password" autocomplete="current-password" required>' +
      '<button class="polsia-button polsia-button--secondary" id="acct-login-btn" type="submit">SIGN IN</button>' +
      '</form></section>';
    $('#acct-register').addEventListener('submit', onRegister);
    $('#acct-login').addEventListener('submit', onLogin);
    return;
  }
  root.innerHTML =
    '<section class="acct-card"><h2>Signed in</h2>' +
    '<p id="acct-me">' + esc(state.me.email) + ' · role ' + esc(state.me.role) + '</p>' +
    '<button class="polsia-button polsia-button--secondary" id="acct-logout" type="button">SIGN OUT</button></section>' +
    '<section class="acct-card"><h2>Companies</h2>' +
    '<ul id="acct-companies">' + (state.companies.map((c) => '<li>' + esc(c.name) + ' <small>' + esc(c.id) + '</small></li>').join('') || '<li class="acct-empty">None yet</li>') + '</ul>' +
    '<form id="acct-company" novalidate><label class="polsia-label" for="acct-company-name">NEW COMPANY</label>' +
    '<input class="polsia-labeled-input" id="acct-company-name" type="text" required>' +
    '<button class="polsia-button polsia-button--primary" id="acct-company-btn" type="submit">CREATE COMPANY</button></form></section>' +
    '<section class="acct-card"><h2>Tasks</h2>' +
    '<ul id="acct-tasks">' + (state.tasks.map((t) => '<li>' + esc(t.title) + ' <small>' + esc(t.status) + ' · ' + esc(t.id) + '</small></li>').join('') || '<li class="acct-empty">None yet</li>') + '</ul>' +
    '<form id="acct-task" novalidate><label class="polsia-label" for="acct-task-title">NEW TASK</label>' +
    '<input class="polsia-labeled-input" id="acct-task-title" type="text" required>' +
    '<button class="polsia-button polsia-button--primary" id="acct-task-btn" type="submit">CREATE TASK</button></form></section>';
  $('#acct-logout').addEventListener('click', onLogout);
  $('#acct-company').addEventListener('submit', onCompany);
  $('#acct-task').addEventListener('submit', onTask);
}

async function refresh() {
  if (!token()) { state.me = null; render(); return; }
  const me = await api('GET', '/me');
  if (!me.ok) { state.me = null; render(); if (!me.offline) setStatus('error', 'Session ended — sign in again.'); return; }
  state.me = me.data;
  const [co, tk] = await Promise.all([api('GET', '/companies?limit=200'), api('GET', '/tasks?limit=200')]);
  state.companies = co.ok ? co.data : [];
  state.tasks = tk.ok ? tk.data : [];
  setStatus('online', 'Connected to ' + API + ' · tenant ' + state.me.tenant_id, API);
  render();
}

async function onRegister(e) {
  e.preventDefault();
  const email = $('#acct-email').value.trim();
  const password = $('#acct-password').value;
  const tenant_name = $('#acct-tenant').value.trim();
  if (!email || !password) { setStatus('error', 'Email and password are required.'); return; }
  setStatus('busy', 'Creating account…');
  const r = await api('POST', '/auth/register', { email, password, tenant_name: tenant_name || undefined }, false);
  if (!r.ok) { if (!r.offline) setStatus('error', r.error); return; }
  setToken(r.data.token);
  await refresh();
}

async function onLogin(e) {
  e.preventDefault();
  const email = $('#acct-login-email').value.trim();
  const password = $('#acct-login-password').value;
  setStatus('busy', 'Signing in…');
  const r = await api('POST', '/auth/login', { email, password }, false);
  if (!r.ok) { if (!r.offline) setStatus('error', r.error); return; }
  setToken(r.data.token);
  await refresh();
}

async function onLogout() {
  await api('POST', '/auth/logout', {}, true);
  setToken('');
  state.me = null; state.companies = []; state.tasks = [];
  setStatus('idle', 'Signed out.');
  render();
}

async function onCompany(e) {
  e.preventDefault();
  const name = $('#acct-company-name').value.trim();
  if (!name) return;
  const r = await api('POST', '/companies', { name });
  if (!r.ok) { if (!r.offline) setStatus('error', r.error); return; }
  await refresh();
  setStatus('online', 'Company created: ' + r.data.name);
}

async function onTask(e) {
  e.preventDefault();
  const title = $('#acct-task-title').value.trim();
  if (!title) return;
  const company_id = state.companies.length ? state.companies[state.companies.length - 1].id : undefined;
  const r = await api('POST', '/tasks', { title, company_id });
  if (!r.ok) { if (!r.offline) setStatus('error', r.error); return; }
  await refresh();
  setStatus('online', 'Task created: ' + r.data.title);
}

if (typeof document !== 'undefined') {
  setStatus('busy', 'Checking connection to ' + API + '…');
  refresh();
}
export { api, API };
