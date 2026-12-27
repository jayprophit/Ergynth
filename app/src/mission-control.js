import { mountField } from './mission-field.js';
import { mountKnowledge } from './mission-knowledge.js';
/* Ergynth Mission Control — functional client wired to the Ergynth backend API.
 * Token is kept in sessionStorage (never localStorage); provider secrets never
 * enter the browser. API base URL is configurable for self-hosted backends. */

export function escapeHtml(value) {
  return String(value == null ? '' : value).replace(/[&<>"']/g, ch =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[ch]));
}

export function formatCents(cents, currency = 'USD') {
  const n = Number(cents || 0) / 100;
  return n.toLocaleString(undefined, { style: 'currency', currency: currency || 'USD' });
}

export function parseJsonObject(text) {
  let value;
  try { value = JSON.parse(text); } catch (e) { throw new Error('Invalid JSON'); }
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new Error('JSON object required');
  return value;
}

export class MissionAPI {
  constructor(base, token = '') {
    this.base = String(base || '').replace(/\/+$/, '');
    this.token = token;
  }
  async request(method, path, body) {
    if (!this.base) throw new Error('API base URL is required');
    const headers = { 'Content-Type': 'application/json' };
    if (this.token) headers.Authorization = 'Bearer ' + this.token;
    let response;
    try {
      response = await fetch(this.base + '/api/v1' + path, {
        method,
        headers,
        body: body === undefined ? undefined : JSON.stringify(body)
      });
    } catch (e) {
      throw new Error('Network error: backend unreachable at ' + this.base);
    }
    let payload = null;
    try { payload = await response.json(); } catch (e) { payload = null; }
    if (!response.ok) {
      const message = payload && payload.error && payload.error.message
        ? payload.error.message : 'HTTP ' + response.status;
      const err = new Error(message);
      err.status = response.status;
      throw err;
    }
    return payload && Object.prototype.hasOwnProperty.call(payload, 'data') ? payload.data : payload;
  }
  get(path) { return this.request('GET', path); }
  post(path, body) { return this.request('POST', path, body === undefined ? {} : body); }
}

const SECTIONS = [
  ['overview', 'Overview'],
  ['creation', 'Create'],
  ['knowledge', 'Knowledge'],
  ['businesses', 'Businesses'],
  ['equipment', 'Equipment'],
  ['dependencies', 'Dependencies'],
  ['hive', 'Hive Mind'],
  ['providers', 'Providers'],
  ['workers', 'Workers'],
  ['approvals', 'Approvals'],
  ['ecosystem', 'Ecosystem & MAT'],
  ['operations', 'Operations']
];

const state = {
  base: '',
  token: '',
  email: '',
  tab: 'overview',
  busy: false,
  message: '',
  error: '',
  overview: null,
  businesses: [],
  selectedBusinessId: '',
  businessReport: null,
  hive: null,
  readiness: null,
  remoteWorkers: [],
  localWorkers: [],
  approvals: [],
  approvalDetail: null,
  approvalEvents: [],
  approvalFilter: 'pending',
  ecosystem: null,
  requirements: null,
  matQuery: '',
  matResults: null,
  lastWorkerToken: '',
  creationProjects: [],
  selectedCreation: null,
  creationExport: null,
  creationMessages: [],
  creationVersions: [],
  creationProgress: null,
  providerConnections: []
};

function api() { return new MissionAPI(state.base, state.token); }

function setMessage(msg) { state.message = msg || ''; state.error = ''; }
function setError(err) { state.error = err && err.message ? err.message : String(err); state.message = ''; }

export function mountMissionControl(root = document.getElementById('app')) {
  if (!root) throw new Error('mount root missing');
  state.base = localStorage.getItem('ergynth.apiBase') || window.location.origin;
  state.token = sessionStorage.getItem('ergynth.token') || '';
  if (state.token) state.email = sessionStorage.getItem('ergynth.email') || '';
  root.innerHTML = shellHtml();
  bind(root);
  if (state.token) { state.tab = 'overview'; refreshActive(root); }
  else render(root);
  return { state, refresh: () => refreshActive(root) };
}

function shellHtml() {
  return `
  <header class="mc-top">
    <div class="mc-brand"><span class="dot"></span><strong>Ergynth</strong><span class="sub">Mission Control</span></div>
    <div class="mc-conn">
      <label>API <input id="mc-base" data-testid="api-base" size="30" value="${escapeHtml(state.base)}" aria-label="API base URL"></label>
      <button data-action="save-base" data-testid="save-base">Save</button>
      <span id="mc-session" class="pill">${state.token ? 'Signed in' : 'Signed out'}</span>
      ${state.token ? '<button data-action="logout" data-testid="logout">Sign out</button>' : ''}
    </div>
  </header>
  <div id="mc-auth">${authHtml()}</div>
  <nav class="mc-nav" aria-label="Mission Control sections">
    ${SECTIONS.map(([id, label]) => `<button data-action="tab" data-tab="${id}" class="${state.tab === id ? 'active' : ''}">${escapeHtml(label)}</button>`).join('')}
  </nav>
  <div id="mc-status" role="status" aria-live="polite"></div>
  <main id="mc-main"></main>`;
}

function authHtml() {
  if (state.token) return '';
  return `
  <section class="card auth" data-testid="login-panel">
    <h2>Sign in to Mission Control</h2>
    <p class="muted">Use your Ergynth account. The session token is kept only in sessionStorage.</p>
    <form data-form="login" class="row">
      <input name="email" data-testid="login-email" type="email" placeholder="Email" required value="${escapeHtml(state.email)}">
      <input name="password" data-testid="login-password" type="password" placeholder="Password" required minlength="8">
      <button type="submit" class="primary" data-testid="login-submit">Sign in</button>
    </form>
    <form data-form="register" class="row">
      <input name="tenant_name" placeholder="Workspace name" maxlength="120">
      <button type="submit">Create account</button>
    </form>
  </section>`;
}

function bind(root) {
  root.addEventListener('click', async event => {
    const draft = event.target.closest('[data-local-draft]');
    if (draft) return generateDraft(draft);
    if (event.target.closest('[data-use-draft]')) {
      const form = event.target.form;
      const candidate = form.querySelector('[data-candidate]');
      if (candidate.value.trim().length >= 10 && candidate.value.length <= 4000) {
        form.elements.idea.value = candidate.value.trim();
        form.querySelector('[data-draft-status]').textContent = 'Draft copied. Review before generating files.';
      } else form.querySelector('[data-draft-status]').textContent = 'Draft must be 10–4000 characters.';
      return;
    }
    const btn = event.target.closest('[data-action]');
    if (!btn) return;
    event.preventDefault();
    if (btn.dataset.action === 'biz-select') {
      // Loading a report must never replace an in-progress project form.
      const panel = root.querySelector('[data-report-panel]');
      const id = btn.dataset.id;
      state.selectedBusinessId = id;
      panel.textContent = 'Loading report…';
      try {
        const report = await api().get('/business/' + encodeURIComponent(id));
        if (root.contains(panel) && state.selectedBusinessId === id) {
          state.businessReport = report;
          panel.innerHTML = renderBusinessReport(report);
        }
      } catch {
        if (root.contains(panel) && state.selectedBusinessId === id) panel.textContent = 'Report unavailable. Try again.';
      }
      return;
    }
    try {
      await handleAction(btn.dataset, root);
    } catch (err) { setError(err); }
    render(root);
  });
  root.addEventListener('submit', async event => {
    const form = event.target.closest('form[data-form]');
    if (!form) return;
    event.preventDefault();
    try {
      await handleForm(form, root);
    } catch (err) { setError(err); }
    render(root);
  });
  root.addEventListener('change', async event => {
    const el = event.target;
    if (el.id === 'mc-approval-filter') {
      state.approvalFilter = el.value; state.approvalDetail = null; state.approvalEvents = [];
      try { await loadApprovals(); } catch (err) { setError(err); }
      render(root);
    }
  });
}

async function generateDraft(button) {
  const form = button.form;
  const status = form.querySelector('[data-draft-status]');
  const idea = form.elements.idea.value.trim();
  if (!idea) { status.textContent = 'Enter an idea first.'; return; }
  if (button.cancelDraft) { button.cancelDraft(); return; }
  form.querySelector('[data-draft-review]').hidden = true;
  const controller = new AbortController();
  const { signal } = controller;
  const timer = setTimeout(() => controller.abort(), 45000);
  button.cancelDraft = () => controller.abort();
  button.textContent = 'Cancel draft';
  status.textContent = 'Checking on-device model…';
  let session;
  try {
    const model = globalThis.LanguageModel;
    if (!model || await model.availability() !== 'available') {
      status.textContent = 'No ready browser model. You can still generate files from your idea.';
      return;
    }
    signal.throwIfAborted();
    status.textContent = 'Drafting locally…';
    session = await model.create({ signal });
    const instruction = 'Write an actionable plain-text project brief under 3000 characters. Include audience, key features and testable outcomes. No code or invented facts. Idea: ' + idea;
    const result = await session.prompt(instruction, { signal });
    if (typeof result === 'string' && (result.includes(instruction) || result.trim() === idea ||
        /just echoing back the input/i.test(result))) {
      status.textContent = 'Model echoed the prompt. No usable draft generated.';
      return;
    }
    signal.throwIfAborted();
    if (typeof result !== 'string' || result.trim().length < 10 || result.length > 4000) throw new Error();
    if (!form.isConnected || form.elements.idea.value.trim() !== idea) {
      status.textContent = 'Idea changed. Generate a fresh draft.';
      return;
    }
    form.querySelector('[data-candidate]').value = result.trim();
    form.querySelector('[data-draft-review]').hidden = false;
    status.textContent = 'On-device draft ready. Your original idea is unchanged.';
  } catch {
    status.textContent = signal.aborted ? 'Draft cancelled or timed out.' : 'Local generation failed. Your idea is unchanged.';
  } finally {
    clearTimeout(timer);
    button.cancelDraft = null;
    button.textContent = 'Draft with on-device AI';
    session?.destroy();
  }
}

async function handleForm(form, root) {
  const name = form.dataset.form;
  const data = Object.fromEntries(new FormData(form).entries());
  if (name === 'login') {
    state.email = data.email;
    const out = await api().post('/auth/login', { email: data.email, password: data.password });
    adoptSession(out);
    setMessage('Signed in.');
    state.tab = 'overview';
    await refreshActive(root);
    return;
  }
  if (name === 'register') {
    state.email = data.email;
    const out = await api().post('/auth/register', { email: data.email, password: data.password, tenant_name: data.tenant_name });
    adoptSession(out);
    setMessage('Account created and signed in.');
    state.tab = 'overview';
    await refreshActive(root);
    return;
  }
  if (name === 'business-create') {
    await api().post('/business', { name: data.name, purpose: data.purpose });
    setMessage('Business created.');
    await loadBusinesses();
    await refreshActive(root);
    return;
  }
  if (name === 'project-create') {
    const out = await api().post(`/business/${encodeURIComponent(data.business_id)}/projects`, {
      customer_name: data.customer_name, brief: data.brief, amount_cents: Number(data.amount_cents),
      idempotency_key: data.idempotency_key || ('brief-' + Date.now())
    });
    setMessage(out.duplicate ? 'Existing project loaded (idempotent).' : 'Project created.');
    await loadBusinessReport(data.business_id);
    return;
  }
  if (name === 'invoice-issue') {
    const out = await api().post(`/business/${encodeURIComponent(data.business_id)}/projects/${encodeURIComponent(data.project_id)}/step`, {
      step: 'invoice', approval_id: data.approval_id, idempotency_key: data.idempotency_key
    });
    setMessage('Invoice issued: ' + ((out.result && out.result.invoice_number) || 'duplicate/issued'));
    await loadBusinessReport(data.business_id);
    return;
  }
  if (name === 'hive-agent-create') {
    const caps = String(data.capabilities || '').split(',').map(s => s.trim()).filter(Boolean);
    await api().post('/hive/agents', { name: data.name, specialist: data.specialist, capabilities: caps, model: data.model || '' });
    setMessage('Agent registered.');
    await loadHive();
    return;
  }
  if (name === 'hive-task-create') {
    const payload = parseJsonObject(data.payload || '{}');
    await api().post('/hive/tasks', { capability: data.capability, payload, estimated_tokens: Number(data.estimated_tokens || 0) });
    setMessage('Hive task dispatched.');
    await loadHive();
    return;
  }
  if (name === 'worker-register') {
    const caps = String(data.capabilities || '').split(',').map(s => s.trim()).filter(Boolean);
    const out = await api().post('/workers/remote', { name: data.name, capabilities: caps });
    state.lastWorkerToken = out.token;
    setMessage('Worker registered. Copy its token now; it is shown once.');
    await loadWorkers();
    return;
  }
  if (name === 'creation-create') {
    const out = await api().post('/creation/projects', {
      name: data.name, idea: data.idea, kind: data.kind || 'website',
      autonomy: Number(data.autonomy || 3), idempotency_key: data.idempotency_key || ('idea-' + Date.now()),
      use_ai: data.use_ai === '1', allow_fallback: true
    });
    state.selectedCreation = out;
    setMessage('Creation project generated with editable files (' + (out.provenance && out.provenance.engine || 'deterministic') + ').');
    await loadCreationProjects();
    return;
  }
  if (name === 'creation-converse') {
    if (!state.selectedCreation) throw new Error('Select a creation project first');
    const out = await api().post(`/creation/projects/${encodeURIComponent(state.selectedCreation.id)}/conversation`,
      { message: data.message, use_ai: data.use_ai === '1' });
    setMessage(out.applied ? ('Applied change in version ' + out.version + ' [' + (out.engine || '') + ']: ' + out.summary) : ('No change: ' + out.reason));
    await loadCreationProject(state.selectedCreation.id);
    return;
  }
  if (name === 'creation-save') {
    if (!state.selectedCreation) throw new Error('Select a creation project first');
    const out = await api().post(`/creation/projects/${encodeURIComponent(state.selectedCreation.id)}/files`,
      { path: data.path, content: data.content });
    await loadCreationProject(state.selectedCreation.id);
    setMessage('Saved ' + data.path + ' (checkpoint ' + out.checkpoint + ').');
    return;
  }
  if (name === 'provider-connection-create') {
    await api().post('/providers/connections', {
      name: data.name, kind: data.kind, model: data.model, key_env: data.key_env || '',
      url: data.url || '', local: data.local === '1', priority: Number(data.priority || 0)
    });
    setMessage('Provider connection saved (credential reference only).');
    await loadProviderConnections();
    return;
  }
  if (name === 'mat-search') {
    state.matQuery = data.query || '';
    state.matResults = await api().get('/mat/records?q=' + encodeURIComponent(state.matQuery) + '&limit=20');
    setMessage('MAT search complete.');
    return;
  }
}

function adoptSession(out) {
  state.token = out.token || '';
  state.email = (out.user && out.user.email) || state.email;
  state.user = out.user || null;
  sessionStorage.setItem('ergynth.token', state.token);
  sessionStorage.setItem('ergynth.email', state.email);
}

async function handleAction(dataset, root) {
  const action = dataset.action;
  if (action === 'save-base') {
    const input = root.querySelector('#mc-base');
    state.base = String(input.value || '').trim().replace(/\/+$/, '');
    localStorage.setItem('ergynth.apiBase', state.base);
    setMessage('API base saved.');
    if (state.token) await refreshActive(root);
    return;
  }
  if (action === 'logout') {
    try { if (state.token) await api().post('/auth/logout', {}); } catch (e) { /* ignore */ }
    state.token = ''; state.user = null;
    sessionStorage.removeItem('ergynth.token');
    setMessage('Signed out.');
    return;
  }
  if (action === 'tab') {
    state.tab = dataset.tab || 'overview';
    state.error = ''; state.message = '';
    await refreshActive(root);
    return;
  }
  if (action === 'refresh') { await refreshActive(root); return; }
  if (action === 'creation-select') {
    await loadCreationProject(dataset.id);
    state.creationExport = null;
    return;
  }
  if (action === 'creation-restore') {
    const out = await api().post(`/creation/projects/${encodeURIComponent(state.selectedCreation.id)}/restore`,
      { version: Number(dataset.version) });
    setMessage('Restored version ' + out.restored_from + ' as new version ' + out.version + '.');
    await loadCreationProject(state.selectedCreation.id);
    return;
  }
  if (action === 'provider-conn-action') {
    const out = await api().post(`/providers/connections/${encodeURIComponent(dataset.id)}/${dataset.act}`, {});
    let extra = '';
    if (dataset.act === 'probe') extra = out.ok ? ' · genuine inference verified (' + out.model + ')' : ' · ' + (out.error || 'not verified');
    if (dataset.act === 'models') extra = out.ok ? ' · ' + out.count + ' models discovered' : ' · ' + (out.error || 'unavailable');
    setMessage('Provider connection ' + (out.status || dataset.act) + extra + '.');
    state.providerProbe = out;
    await loadProviderConnections();
    return;
  }
  if (action === 'creation-test') {
    const out = await api().post(`/creation/projects/${encodeURIComponent(dataset.id)}/test`, {});
    setMessage('Creation tests: ' + (out.passed ? 'passed' : 'failed') + ' (' + out.checks.length + ' checks).');
    await loadCreationProject(dataset.id);
    return;
  }
  if (action === 'creation-export') {
    state.creationExport = await api().get(`/creation/projects/${encodeURIComponent(dataset.id)}/export`);
    setMessage('Export archive ready (' + state.creationExport.bytes + ' bytes).');
    return;
  }
  if (action === 'step') {
    const out = await api().post(`/business/${encodeURIComponent(dataset.id)}/projects/${encodeURIComponent(dataset.pid)}/step`, { step: dataset.step });
    setMessage('Step "' + dataset.step + '" completed' + (out.duplicate ? ' (existing result reused).' : '.'));
    await loadBusinessReport(dataset.id);
    return;
  }
  if (action === 'hive-init') {
    await api().post('/hive/init', { name: 'Ergynth Hive Mind' });
    setMessage('Hive Mind initialised.');
    await loadHive();
    return;
  }
  if (action === 'agent-lifecycle') {
    await api().post(`/hive/agents/${encodeURIComponent(dataset.id)}/lifecycle`, { status: dataset.status });
    setMessage('Agent lifecycle updated to ' + dataset.status + '.');
    await loadHive();
    return;
  }
  if (action === 'worker-revoke') {
    await api().post(`/workers/remote/${encodeURIComponent(dataset.id)}/revoke`, {});
    setMessage('Worker revoked.');
    await loadWorkers();
    return;
  }
  if (action === 'approval-inspect') {
    const id = dataset.id;
    state.approvalDetail = await api().get('/approvals/' + encodeURIComponent(id));
    state.approvalEvents = await api().get('/approvals/' + encodeURIComponent(id) + '/events');
    setMessage('Loaded approval ' + id + '.');
    return;
  }
  if (action === 'approval-decide') {
    const out = await api().post(`/approvals/${encodeURIComponent(dataset.id)}/decide`, { approve: dataset.approve === '1', reason: 'Mission Control decision' });
    setMessage('Approval ' + out.status + '.');
    state.approvalDetail = null; state.approvalEvents = [];
    await loadApprovals();
    return;
  }
  if (action === 'approval-revoke') {
    await api().post(`/approvals/${encodeURIComponent(dataset.id)}/revoke`, { reason: 'Mission Control revoke' });
    setMessage('Approval revoked.');
    state.approvalDetail = null; state.approvalEvents = [];
    await loadApprovals();
    return;
  }
  if (action === 'mat-search-btn') {
    const input = root.querySelector('#mc-mat-query');
    state.matQuery = input ? input.value : '';
    state.matResults = await api().get('/mat/records?q=' + encodeURIComponent(state.matQuery) + '&limit=20');
    return;
  }
  if (action === 'notif-read') {
    await api().post(`/notifications/${encodeURIComponent(dataset.id)}/read`, {});
    setMessage('Notification marked read.');
    await loadOverview();
    return;
  }
}

async function refreshActive(root) {
  if (!state.token) { render(root); return; }
  state.busy = true; render(root);
  try {
    if (state.tab === 'overview') await loadOverview();
    else if (state.tab === 'creation') await loadCreationProjects();
    else if (state.tab === 'businesses') { await loadBusinesses(); if (state.selectedBusinessId) await loadBusinessReport(state.selectedBusinessId); }
    else if (state.tab === 'hive') await loadHive();
    else if (state.tab === 'providers') await loadReadiness();
    else if (state.tab === 'workers') await loadWorkers();
    else if (state.tab === 'approvals') await loadApprovals();
    else if (state.tab === 'ecosystem') await loadEcosystem();
    else if (state.tab === 'operations') await loadOperations();
  } catch (err) { setError(err); }
  state.busy = false;
  render(root);
}

async function loadOverview() {
  const [businesses, hive, approvals, readiness, workers, requirements] = await Promise.all([
    api().get('/business'),
    api().get('/hive'),
    api().get('/approvals?status=pending'),
    api().get('/providers/readiness'),
    api().get('/workers/remote'),
    api().get('/requirements/summary')
  ]);
  let notifications = [];
  try { notifications = await api().get('/notifications?unread=1'); } catch (e) { notifications = []; }
  state.overview = { businesses, hive, approvals, readiness, workers, requirements, notifications };
}
async function loadCreationProjects() { state.creationProjects = await api().get('/creation/projects'); }
async function loadCreationProject(id) {
  state.selectedCreation = await api().get('/creation/projects/' + encodeURIComponent(id));
  const [messages, versions, progress] = await Promise.all([
    api().get(`/creation/projects/${encodeURIComponent(id)}/conversation`),
    api().get(`/creation/projects/${encodeURIComponent(id)}/versions`),
    api().get(`/creation/projects/${encodeURIComponent(id)}/progress`)
  ]);
  state.creationMessages = messages || [];
  state.creationVersions = versions || [];
  state.creationProgress = progress || null;
}
async function loadBusinesses() { state.businesses = await api().get('/business'); }
async function loadBusinessReport(id) { state.businessReport = await api().get('/business/' + encodeURIComponent(id)); }
async function loadHive() { state.hive = await api().get('/hive'); }
async function loadReadiness() { state.readiness = await api().get('/providers/readiness'); await loadProviderConnections(); }
async function loadProviderConnections() { state.providerConnections = await api().get('/providers/connections'); }
async function loadWorkers() {
  state.remoteWorkers = await api().get('/workers/remote');
  try { state.localWorkers = (await api().get('/workers')) || []; } catch (e) { state.localWorkers = []; }
}
async function loadApprovals() { state.approvals = await api().get('/approvals?status=' + encodeURIComponent(state.approvalFilter)); }
async function loadEcosystem() { state.ecosystem = await api().get('/ecosystem/capabilities'); }
async function loadOperations() {
  state.requirements = await api().get('/requirements/summary');
  try { state.health = await api().get('/health'); state.ready = await api().get('/ready'); } catch (e) { state.health = null; state.ready = null; }
}

function render(root) {
  const auth = root.querySelector('#mc-auth');
  if (auth) auth.innerHTML = authHtml();
  const session = root.querySelector('#mc-session');
  if (session) session.textContent = state.token ? ('Signed in' + (state.email ? ': ' + state.email : '')) : 'Signed out';
  root.querySelectorAll('.mc-nav button').forEach(b => b.classList.toggle('active', b.dataset.tab === state.tab));
  const status = root.querySelector('#mc-status');
  if (status) status.innerHTML = state.error
    ? `<div class="banner error" data-testid="error">${escapeHtml(state.error)}</div>`
    : (state.message ? `<div class="banner ok" data-testid="message">${escapeHtml(state.message)}</div>` : '');
  const main = root.querySelector('#mc-main');
  if (!main) return;
  if (!state.token) { main.innerHTML = '<section class="card"><h2>Connect</h2><p class="muted">Sign in to manage businesses, Hive agents, approvals, providers and workers.</p></section>'; return; }
  if (state.busy) { main.innerHTML = '<div class="loading" data-testid="loading">Loading…</div>'; return; }
  if (state.tab === 'overview') main.innerHTML = renderOverview();
  else if (state.tab === 'creation') main.innerHTML = renderCreation();
  else if (state.tab === 'knowledge') mountKnowledge(main, api(), escapeHtml);
  else if (state.tab === 'businesses') main.innerHTML = renderBusinesses();
  else if (['equipment', 'dependencies'].includes(state.tab)) mountField(main, api(), escapeHtml, state.tab);
  else if (state.tab === 'hive') main.innerHTML = renderHive();
  else if (state.tab === 'providers') main.innerHTML = renderProviders();
  else if (state.tab === 'workers') main.innerHTML = renderWorkers();
  else if (state.tab === 'approvals') main.innerHTML = renderApprovals();
  else if (state.tab === 'ecosystem') main.innerHTML = renderEcosystem();
  else main.innerHTML = renderOperations();
}

function card(title, body, testid = '') {
  return `<section class="card"${testid ? ` data-testid="${escapeHtml(testid)}"` : ''}><h2>${escapeHtml(title)}</h2>${body}</section>`;
}

function renderOverview() {
  const o = state.overview;
  if (!o) return card('Overview', '<p class="muted">No data yet.</p>');
  const cards = `
    <div class="grid">
      <div class="metric"><span>Businesses</span><strong data-testid="metric-businesses">${o.businesses.length}</strong></div>
      <div class="metric"><span>Pending approvals</span><strong data-testid="metric-approvals">${o.approvals.length}</strong></div>
      <div class="metric"><span>Hive agents</span><strong>${o.hive && o.hive.exists ? (o.hive.agents || []).length : 0}</strong></div>
      <div class="metric"><span>Remote workers</span><strong>${o.workers.length}</strong></div>
      <div class="metric"><span>Requirements</span><strong data-testid="metric-requirements">${o.requirements.total}</strong></div>
      <div class="metric"><span>Live provider</span><strong data-testid="metric-live-provider">${o.readiness.genuine_live_provider_configured ? 'configured' : 'blocked'}</strong></div>
    </div>`;
  const notes = (o.notifications || []).map(n => `<li>${escapeHtml(n.kind)} — ${escapeHtml(n.message)} <button data-action="notif-read" data-id="${escapeHtml(n.id)}">Mark read</button></li>`).join('') || '<li class="muted">No unread notifications.</li>';
  return `<div data-testid="overview">
    ${card('Operational summary', cards + '<div class="row"><button data-action="refresh" data-testid="refresh">Refresh</button></div>')}
    ${card('Notifications', '<ul class="list">' + notes + '</ul>')}
  </div>`;
}

function renderCreation() {
  const list = (state.creationProjects || []).map(p => `<li><strong>${escapeHtml(p.name)}</strong> <span class="pill">${escapeHtml(p.status)}</span> · ${escapeHtml(p.kind)} · checkpoint ${escapeHtml(p.checkpoint)} <button data-action="creation-select" data-id="${escapeHtml(p.id)}" data-testid="open-creation-${escapeHtml(p.id)}">Open</button></li>`).join('') || '<li class="muted">No creation projects yet.</li>';
  const form = `<form data-form="creation-create" class="stack" data-testid="creation-form">
      <input name="name" placeholder="Project name" required maxlength="120">
      <textarea name="idea" placeholder="Describe what you want to create (at least 10 characters)" required minlength="10" maxlength="4000"></textarea>
      <div class="row">
        <select name="kind"><option value="website">Website</option><option value="webapp">Web application</option><option value="fullstack">Full-stack reference</option><option value="api">API</option><option value="document">Document</option></select>
        <select name="use_ai" data-testid="creation-use-ai"><option value="0">Deterministic generator</option><option value="1">Live AI provider (genuine)</option></select>
        <label>Autonomy <input name="autonomy" type="number" min="0" max="5" value="3" style="width:80px"></label>
        <input name="idempotency_key" placeholder="Idempotency key (optional)">
      </div>
      <div>
        <button type="button" data-local-draft>Draft with on-device AI</button>
        <span role="status" data-draft-status>Uses an installed browser model only. No cloud fallback.</span>
        <div hidden data-draft-review>
          <label>Review AI draft<textarea maxlength="4000" data-candidate></textarea></label>
          <button type="button" data-use-draft>Replace idea with draft</button>
        </div>
      </div>
      <button class="primary" type="submit" data-testid="create-creation">Generate creation</button>
      <p class="muted">Deterministic generation is clearly labelled; live AI uses a configured zero-spend provider connection and falls back honestly if unavailable. Optional on-device draft only drafts the brief.</p>
    </form>`;
  let detail = '';
  const p = state.selectedCreation;
  if (p) {
    const files = Object.entries(p.files || {}).map(([path, content]) => `<form data-form="creation-save" class="subcard">
      <input type="hidden" name="path" value="${escapeHtml(path)}">
      <h4 class="mono">${escapeHtml(path)}</h4>
      <textarea name="content" rows="6">${escapeHtml(content)}</textarea>
      <button type="submit">Save ${escapeHtml(path)}</button></form>`).join('');
    const htmlFile = (p.files || {})['index.html'] || '';
    const css = ((p.files || {})['styles.css'] || '');
    const js = ((p.files || {})['app.js'] || '').replace(/<\/script/gi, '<\\/script');
    const srcDoc = htmlFile
      .replace('<link rel="stylesheet" href="styles.css">', '<style>' + css + '</style>')
      .replace('<script src="app.js"></script>', '<script>' + js + '</script>');
    const messages = (state.creationMessages || []).map(m => `<li><span class="pill">${escapeHtml(m.role)}</span> ${escapeHtml(m.content)} <span class="muted mono">${escapeHtml(m.engine || '')}</span></li>`).join('') || '<li class="muted">No conversation yet.</li>';
    const versions = (state.creationVersions || []).map(v => `<li><span class="pill">v${escapeHtml(v.version)}</span> ${escapeHtml(v.summary)} <span class="mono">${escapeHtml(v.digest.slice(0, 20))}</span> ${Number(v.version) !== Number(p.checkpoint) ? `<button data-action="creation-restore" data-version="${escapeHtml(v.version)}">Restore</button>` : '<span class="pill">current</span>'}</li>`).join('');
    const prog = state.creationProgress;
    const progressHtml = prog ? `<div class="row wrap" data-testid="creation-progress">${Object.entries(prog.percentages || {}).map(([k, v]) => `<span class="pill">${escapeHtml(k)}: ${escapeHtml(v)}% (${prog.numerators[k]}/${prog.denominator})</span>`).join('')}</div><p class="muted">${escapeHtml(prog.calculation)}</p>` : '';
    detail = card('Creation: ' + p.name, `<div data-testid="creation-detail">
      <div class="row wrap"><span class="pill">${escapeHtml(p.status)}</span><span class="pill">checkpoint ${escapeHtml(p.checkpoint)}</span><span class="pill mono">${escapeHtml(p.digest)}</span></div>
      <p class="muted">${escapeHtml(p.idea)}</p>
      ${progressHtml}
      <div class="row wrap"><button data-action="creation-test" data-id="${escapeHtml(p.id)}" data-testid="test-creation">Run deterministic tests</button>
      <button data-action="creation-export" data-id="${escapeHtml(p.id)}" data-testid="export-creation">Prepare export archive</button></div>
      ${state.creationExport ? `<div class="banner ok" data-testid="creation-export">${escapeHtml(state.creationExport.filename)} · ${state.creationExport.bytes} bytes · sha256 ${escapeHtml(state.creationExport.sha256)}</div>` : ''}
      <h3>Live preview</h3>
      <iframe data-testid="creation-preview" sandbox="allow-scripts" style="width:100%;height:320px;border:1px solid var(--line);border-radius:10px;background:#fff" srcdoc="${escapeHtml(srcDoc)}"></iframe>
      <h3>Conversation</h3>
      <ul class="list" data-testid="creation-messages">${messages}</ul>
      <form data-form="creation-converse" class="row" data-testid="creation-converse-form">
        <input name="message" placeholder="Request a change (e.g. make it dark mode, change title to...)" required maxlength="4000" style="flex:1">
        <select name="use_ai" aria-label="Conversation engine" data-testid="converse-use-ai"><option value="0">Deterministic</option><option value="1">Live AI provider</option></select>
        <button type="submit" data-testid="send-conversation">Send</button></form>
      <h3>Version history</h3>
      <ul class="list" data-testid="creation-versions">${versions}</ul>
      <h3>Editable source files</h3>${files}
    </div>`);
  }
  return `<div data-testid="creation-view">
    ${card('Create from an idea', '<ul class="list">' + list + '</ul>' + form)}
    ${detail}
  </div>`;
}

function renderBusinesses() {
  const bizOptions = state.businesses.map(b => `<option value="${escapeHtml(b.id)}">${escapeHtml(b.name)}</option>`).join('');
  const list = state.businesses.length
    ? '<ul class="list">' + state.businesses.map(b => `<li><strong>${escapeHtml(b.name)}</strong> <span class="muted">${escapeHtml(b.purpose)}</span> <button data-action="biz-select" data-id="${escapeHtml(b.id)}" data-testid="select-business-${escapeHtml(b.id)}">Open</button></li>`).join('') + '</ul>'
    : '<p class="muted">No businesses yet. Create one below.</p>';
  const createForm = `<form data-form="business-create" class="stack" data-testid="business-form">
      <input name="name" placeholder="Business name" required maxlength="120">
      <textarea name="purpose" placeholder="Purpose" required maxlength="1000"></textarea>
      <button class="primary" type="submit" data-testid="create-business">Create business</button>
    </form>`;
  const projForm = state.businesses.length ? `<form data-form="project-create" class="stack" data-testid="project-form">
      <h3>New synthetic project</h3>
      <select name="business_id" data-testid="project-business">${bizOptions}</select>
      <input name="customer_name" placeholder="Synthetic customer" required maxlength="120">
      <textarea name="brief" placeholder="Customer brief" required minlength="20"></textarea>
      <input name="amount_cents" type="number" min="1" value="25000" required>
      <input name="idempotency_key" placeholder="Idempotency key (optional)">
      <button class="primary" type="submit" data-testid="create-project">Create project</button>
    </form>` : '';
  return `<div data-testid="businesses-view">
    ${card('Businesses', list + createForm)}
    ${projForm ? card('Projects', projForm) : ''}
    <div data-report-panel>${state.businessReport ? renderBusinessReport(state.businessReport) : ''}</div>
  </div>`;
}

function renderBusinessReport(rep) {
  const b = rep.business;
  const projects = (rep.projects || []).map(p => {
    const pid = escapeHtml(p.id), bid = escapeHtml(b.id);
    const steps = ['research', 'analysis', 'verification', 'quote', 'request_invoice_approval'];
    const buttons = steps.map(s => `<button data-action="step" data-id="${bid}" data-pid="${pid}" data-step="${s}">${escapeHtml(s.replace(/_/g, ' '))}</button>`).join('');
    const inv = p.invoice ? `<div class="muted">Invoice ${escapeHtml(p.invoice.invoice_number)} · ${formatCents(p.invoice.amount_cents, p.invoice.currency)} · ${escapeHtml(p.invoice.status)}</div>` : '';
    const invoiceForm = p.quote_id && !p.invoice ? `<form data-form="invoice-issue" class="row">
        <input type="hidden" name="business_id" value="${bid}"><input type="hidden" name="project_id" value="${pid}">
        <input name="approval_id" placeholder="Approved approval id" required>
        <input name="idempotency_key" placeholder="Idempotency key (optional)">
        <button type="submit">Issue invoice</button></form>` : '';
    return `<article class="subcard" data-testid="project-${pid}">
      <h3>${escapeHtml(p.customer_name)} <span class="pill">${escapeHtml(p.stage)}</span></h3>
      <p>${escapeHtml(p.brief)}</p>
      ${inv}
      <div class="row wrap">${buttons}<button data-action="step" data-id="${bid}" data-pid="${pid}" data-step="delivery">delivery</button></div>
      ${invoiceForm}
    </article>`;
  }).join('') || '<p class="muted">No projects.</p>';
  return card('Business: ' + b.name,
    `<div data-testid="business-report"><p class="muted">${escapeHtml(b.purpose)}</p>
      <div class="row wrap"><span class="pill">Hive ${escapeHtml(b.hive_id)}</span><span class="pill">Projects ${rep.totals.projects}</span>
      <span class="pill">Delivered ${rep.totals.delivered_projects}</span><span class="pill">Synthetic</span></div>
      ${projects}</div>`);
}

function renderHive() {
  const h = state.hive;
  if (!h || !h.exists) {
    return card('Hive Mind', `<p class="muted">This workspace has no Hive Mind yet.</p><button class="primary" data-action="hive-init" data-testid="hive-init">Initialise Hive Mind</button>`,
      'hive-uninitialised');
  }
  const agents = (h.agents || []).map(a => `<li><strong>${escapeHtml(a.agent_id)}</strong> ${escapeHtml(a.specialist)} · ${escapeHtml((a.capabilities || []).join(', '))} · ${escapeHtml(a.status)} ${escapeHtml(a.reputation)} <button data-action="agent-lifecycle" data-id="${escapeHtml(a.agent_id)}" data-status="paused">Pause</button><button data-action="agent-lifecycle" data-id="${escapeHtml(a.agent_id)}" data-status="active">Activate</button></li>`).join('') || '<li class="muted">No agents.</li>';
  const tasks = (h.tasks || []).map(t => `<li><span class="pill">${escapeHtml(t.status)}</span> ${escapeHtml(t.capability)} · ${escapeHtml(t.id)} ${t.verified_by ? '· verified' : ''}</li>`).join('') || '<li class="muted">No tasks.</li>';
  const memory = (h.memory || []).map(m => `<li><span class="pill">${escapeHtml(m.kind)}</span> ${escapeHtml(m.key)} — ${escapeHtml(String(m.content).slice(0, 160))}</li>`).join('') || '<li class="muted">No memory entries.</li>';
  const agentForm = `<form data-form="hive-agent-create" class="stack">
      <input name="name" placeholder="Agent name" required><input name="specialist" placeholder="Specialist role" required>
      <input name="capabilities" placeholder="Capabilities (comma separated)" required><input name="model" placeholder="Model label">
      <button type="submit" data-testid="register-agent">Register agent</button></form>`;
  const taskForm = `<form data-form="hive-task-create" class="stack">
      <input name="capability" placeholder="Capability (e.g. research)" required>
      <textarea name="payload" placeholder='JSON payload (e.g. {"q":"aluminium"})'>{"q":"aluminium"}</textarea>
      <input name="estimated_tokens" type="number" min="0" value="0">
      <button type="submit" data-testid="dispatch-task">Dispatch Hive task</button></form>`;
  return `<div data-testid="hive-view">
    ${card('Hive Mind status', `<div class="row wrap"><span class="pill">${escapeHtml(h.hive_id)}</span><span class="pill">${escapeHtml(h.name)}</span><span class="pill">agents ${(h.agents || []).length}</span><span class="pill">tasks ${(h.tasks || []).length}</span><span class="pill">memory ${(h.memory || []).length}</span></div><p class="mono">${escapeHtml(h.fingerprint)}</p>`)}
    ${card('Specialist agents', '<ul class="list">' + agents + '</ul>' + agentForm)}
    ${card('Tasks', '<ul class="list">' + tasks + '</ul>' + taskForm)}
    ${card('Persistent memory', '<ul class="list">' + memory + '</ul>')}
  </div>`;
}

function renderProviders() {
  const r = state.readiness;
  if (!r) return card('Providers', '<p class="muted">No readiness data.</p>');
  const rows = (r.providers || []).map(p => `<tr><td>${escapeHtml(p.kind)}</td><td>${escapeHtml(p.model)}</td><td>${escapeHtml(p.status)}</td><td class="mono">${escapeHtml(p.key_ref || '—')}</td></tr>`).join('');
  const refs = Object.entries(r.credential_refs || {}).map(([k, v]) => `<li>${escapeHtml(k)}: ${v.configured ? 'configured' : 'missing'} <span class="mono">${escapeHtml(v.ref)}</span></li>`).join('');
  const conns = (state.providerConnections || []).map(c => `<li><strong>${escapeHtml(c.name)}</strong> <span class="pill">${escapeHtml(c.status)}</span> · ${escapeHtml(c.kind)}/${escapeHtml(c.model)} · <span class="mono">${escapeHtml(c.key_ref || 'local')}</span> <button data-action="provider-conn-action" data-id="${escapeHtml(c.id)}" data-act="test">Test config</button><button data-action="provider-conn-action" data-id="${escapeHtml(c.id)}" data-act="models">Models</button><button data-action="provider-conn-action" data-id="${escapeHtml(c.id)}" data-act="probe">Live probe</button><button data-action="provider-conn-action" data-id="${escapeHtml(c.id)}" data-act="${c.enabled ? 'disable' : 'enable'}">${c.enabled ? 'Disable' : 'Enable'}</button><button data-action="provider-conn-action" data-id="${escapeHtml(c.id)}" data-act="revoke">Revoke</button></li>`).join('') || '<li class="muted">No configured provider connections.</li>';
  const connForm = `<form data-form="provider-connection-create" class="stack" data-testid="provider-connection-form">
      <h3>Add provider connection (reference only)</h3>
      <div class="row"><input name="name" placeholder="Connection name" required><select name="kind">${['opencode_go','openrouter','ollama','openai','anthropic','gemini','groq','mistral','huggingface','mock'].map(k => `<option>${k}</option>`).join('')}</select><input name="model" placeholder="Model" required></div>
      <div class="row"><input name="key_env" placeholder="Credential env NAME e.g. OPENROUTER_API_KEY"><input name="url" placeholder="Local loopback URL (ollama only)"><select name="local"><option value="0">Remote</option><option value="1">Local loopback</option></select><input name="priority" type="number" value="0" style="width:90px"></div>
      <button type="submit" data-testid="create-provider-connection">Save connection</button>
      <p class="muted">Raw secrets are rejected. Values remain in server environment storage only; states never claim authentication without a live probe.</p>
    </form>`;
  return `<div data-testid="providers-view">
    ${card('Provider connections', '<ul class="list" data-testid="provider-connections">' + conns + '</ul>' + (state.providerProbe ? '<p class="muted" data-testid="provider-probe-result">' + escapeHtml(JSON.stringify({status: state.providerProbe.status, ok: state.providerProbe.ok, model: state.providerProbe.model, inference_verified: state.providerProbe.inference_verified, count: state.providerProbe.count}).slice(0, 300)) + '</p>' : '') + connForm)}
    ${card('Provider readiness', `<div class="row wrap"><span class="pill" data-testid="provider-status">${escapeHtml(r.status)}</span><span class="pill">${r.genuine_live_provider_configured ? 'live configured' : 'live blocked'}</span></div>
      <p class="muted">${escapeHtml(r.note)}</p>
      <table><thead><tr><th>Kind</th><th>Model</th><th>Status</th><th>Credential reference</th></tr></thead><tbody>${rows || '<tr><td colspan="4" class="muted">No providers configured.</td></tr>'}</tbody></table>
      ${(r.blockers || []).length ? '<div class="banner warn">' + r.blockers.map(escapeHtml).join('; ') + '</div>' : ''}
      <button data-action="refresh">Refresh readiness</button>`)}
    ${card('Credential references (names only)', '<ul class="list">' + (refs || '<li class="muted">None</li>') + '</ul><p class="muted">Configure credentials on the server as environment variables; values never enter Mission Control.</p>')}
  </div>`;
}

function renderWorkers() {
  const remote = (state.remoteWorkers || []).map(w => `<li><strong>${escapeHtml(w.name)}</strong> <span class="pill">${escapeHtml(w.status)}</span> <span class="mono">${escapeHtml(w.worker_id)}</span> · ${escapeHtml((w.capabilities || []).join(', '))} <button data-action="worker-revoke" data-id="${escapeHtml(w.worker_id)}">Revoke</button></li>`).join('') || '<li class="muted">No remote workers.</li>';
  const local = (state.localWorkers || []).map(w => `<li><span class="mono">${escapeHtml(w.worker_id)}</span> <span class="pill">${escapeHtml(w.status)}</span> processed ${escapeHtml(w.processed)}</li>`).join('') || '<li class="muted">No local workers.</li>';
  return `<div data-testid="workers-view">
    ${card('Remote workers', `<ul class="list">${remote}</ul>
      <form data-form="worker-register" class="stack">
        <input name="name" placeholder="Worker name" required><input name="capabilities" placeholder="Capabilities (comma separated, e.g. report.render)" required>
        <button type="submit" data-testid="register-worker">Register worker</button></form>
      ${state.lastWorkerToken ? `<div class="banner warn" data-testid="worker-token">Worker token (shown once): <span class="mono">${escapeHtml(state.lastWorkerToken)}</span></div>` : ''}
      <p class="muted">Remote-worker APIs require the issued worker token; user session tokens cannot claim tasks.</p>`)}
    ${card('Local workers', '<ul class="list">' + local + '</ul>')}
  </div>`;
}

function renderApprovals() {
  const opts = ['pending', 'approved', 'rejected', 'revoked', 'expired', 'consumed'].map(s => `<option value="${s}"${state.approvalFilter === s ? ' selected' : ''}>${s}</option>`).join('');
  const list = (state.approvals || []).map(a => `<li><span class="pill">${escapeHtml(a.risk)}</span> <strong>${escapeHtml(a.action)}</strong> · ${escapeHtml(a.status)} · requester ${escapeHtml(a.requester)} <span class="mono">${escapeHtml(a.id)}</span> <button data-action="approval-inspect" data-id="${escapeHtml(a.id)}" data-testid="inspect-${escapeHtml(a.id)}">Inspect</button></li>`).join('') || '<li class="muted">No approvals in this state.</li>';
  let detail = '';
  if (state.approvalDetail) {
    const a = state.approvalDetail;
    const canDecide = a.status === 'pending' || a.status === 'approved';
    detail = `<div class="subcard" data-testid="approval-detail">
      <h3>${escapeHtml(a.action)} <span class="pill">${escapeHtml(a.status)}</span></h3>
      <p class="mono">${escapeHtml(a.id)} · risk ${escapeHtml(a.risk)} · requester ${escapeHtml(a.requester)}</p>
      <pre>${escapeHtml(JSON.stringify(a.payload, null, 2))}</pre>
      ${a.status === 'pending' ? `<button class="primary" data-action="approval-decide" data-id="${escapeHtml(a.id)}" data-approve="1" data-testid="approve-approval">Approve</button><button class="no" data-action="approval-decide" data-id="${escapeHtml(a.id)}" data-approve="0" data-testid="reject-approval">Reject</button>` : ''}
      ${canDecide ? `<button class="warn" data-action="approval-revoke" data-id="${escapeHtml(a.id)}" data-testid="revoke-approval">Revoke</button>` : ''}
      <h4>Events</h4><ul class="list">${(state.approvalEvents || []).map(e => `<li>${escapeHtml(e.at)} · ${escapeHtml(e.event)} · ${escapeHtml(e.actor || '')}</li>`).join('')}</ul>
    </div>`;
  }
  return `<div data-testid="approvals-view">
    ${card('Approval centre', `<label>Status <select id="mc-approval-filter" data-testid="approval-filter">${opts}</select></label>
      <ul class="list">${list}</ul>${detail}`)}
  </div>`;
}

function renderEcosystem() {
  const e = state.ecosystem;
  const manifests = e ? Object.entries(e.manifests.upstreams || {}).map(([name, m]) => `<li><strong>${escapeHtml(name)}</strong> <span class="pill">${escapeHtml(m.state)}</span> ${escapeHtml(m.version)} — ${escapeHtml(m.note || '')}</li>`).join('') : '';
  const results = state.matResults ? '<ul class="list">' + state.matResults.data.map(r => `<li>${escapeHtml(r.mat_id)} · ${escapeHtml(r.record_name)} (${escapeHtml(r.record_class)})</li>`).join('') + '</ul>' : '';
  return `<div data-testid="ecosystem-view">
    ${card('Ecosystem capability manifests', `<ul class="list">${manifests || '<li class="muted">No data.</li>'}</ul>
      ${e ? `<p class="muted">MAT ${escapeHtml(e.mat.repository)} @ ${escapeHtml(e.mat.revision.slice(0, 12))} · ${e.mat.records} records read-only. Federation: ${e.federation ? escapeHtml(e.federation.peers + ' peers') : 'not configured'}.</p>` : ''}
      <button data-action="refresh">Refresh capabilities</button>`)}
    ${card('MAT scientific search', `<div class="row"><input id="mc-mat-query" name="query" placeholder="Search canonical MAT records" value="${escapeHtml(state.matQuery)}"><button data-action="mat-search-btn" data-testid="mat-search">Search</button></div>${results}`)}
  </div>`;
}

function renderOperations() {
  const r = state.requirements;
  const rows = r ? Object.entries(r.statuses || {}).map(([k, v]) => `<tr><td>${escapeHtml(k)}</td><td>${v}</td></tr>`).join('') : '';
  const health = state.health ? `<p>Health: <span class="pill">${state.health.ok ? 'ok' : 'error'}</span></p>` : '';
  const ready = state.ready ? `<p>Readiness: <span class="pill">${state.ready.ok ? 'ready' : 'not ready'}</span></p>` : '';
  return `<div data-testid="operations-view">
    ${card('Requirements', `<p>Total <strong>${r ? r.total : '—'}</strong> · ${r ? r.work_packages : '—'} work packages</p>
      <table><thead><tr><th>Status</th><th>Count</th></tr></thead><tbody>${rows}</tbody></table>`)}
    ${card('System health', health + ready + '<button data-action="refresh">Refresh health</button>')}
  </div>`;
}
