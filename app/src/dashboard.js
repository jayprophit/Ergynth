/* Polsia Free v1 — dashboard surfaces (sections 5e / 5f / 5g).
   One real route per surface, a working local state model, the sixteen social
   connections and every captured control dispatched through the team bus. */

import './styles.css';
import './bridge-client.js'; // optional real-connection bridge
import './dashboard.css';
import './chat.js'; // section 5h — floating team chat on every dashboard page
import { initDashboardHome } from './dashhome.js'; // authenticated dashboard home
import {
  SURFACES, SURFACE_BY_SLUG, surfaceFromPath, SOCIAL_CONNECTIONS,
  ACTION_BY_ID, DASHBOARD_ACTIONS
} from './dash-data.js';
import { bus, readState, writeState, subscribe, postMessage } from './actions.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const nowText = () => new Date().toLocaleString();

let current = null;

/* ---------------------------------------------------------------- shell */
function navMarkup(surface) {
  const groups = [...new Set(SURFACES.map(s => s.group))];
  return '<nav class="dash-nav" aria-label="Dashboard sections">' +
    groups.map(g => '<div class="dash-nav__group"><h3>' + esc(g) + '</h3>' +
      SURFACES.filter(s => s.group === g).map(s =>
        '<a href="' + esc(s.path) + '" class="dash-nav__link' + (s.slug === surface.slug ? ' is-active' : '') + '">' + esc(s.label) + '</a>'
      ).join('') + '</div>').join('') +
    '<div class="dash-nav__group"><h3>Your team</h3>' +
      '<a href="/studio/" class="dash-nav__link">Open workspace</a>' +
      '<a href="/" class="dash-nav__link">Home</a>' +
    '</div></nav>';
}

function controlsMarkup(ids = []) {
  return '<div class="dash-controls">' + ids.map(id => {
    const a = ACTION_BY_ID[id];
    if (!a) return '';
    return '<button type="button" class="dash-btn' + (a.mode === 'destructive' ? ' is-danger' : '') + '" data-action="' + esc(id) + '"' +
      (a.note ? ' title="' + esc(a.note) + '"' : '') + '>' + esc(a.label) +
      (a.mode === 'destructive' ? ' <span class="dash-lock" aria-label="needs approval">◆</span>' : '') + '</button>';
  }).join('') + '</div>';
}

function linksMarkup(links = []) {
  return '<div class="dash-links">' + links.map(l => {
    const s = typeof l === 'string' ? SURFACE_BY_SLUG[l] : null;
    const href = s ? s.path : (l.href || '#');
    const label = s ? s.label : (l.label || href);
    return '<a href="' + esc(href) + '">' + esc(label) + '</a>';
  }).join('') + '</div>';
}

function fieldMarkup(fields = [], state, prefix) {
  if (!fields.length) return '';
  const d = state.dashboard || {};
  return '<div class="dash-fields">' + fields.map(([key, label, type]) => {
    let value = '';
    if (key === 'name' || key === 'email') value = (state.account || {})[key] || '';
    else if (key === 'refer') value = location.origin + '/new?ref=' + d.refer;
    else if (key === 'company') value = (d.companies || [])[0] ? d.companies[0].name : '';
    else if (key === 'feedback') value = '';
    else if (key === 'address') value = d.address || '';
    else if (key === 'tweetText') value = '';
    else value = (d.settings || {})[key] ? 'checked' : '';
    const id = 'dash-field-' + prefix + '-' + key;
    if (type === 'checkbox') {
      return '<label class="dash-check"><input id="' + esc(id) + '" type="checkbox" data-field="' + esc(key) + '"' + (value ? ' checked' : '') + '> ' + esc(label) + '</label>';
    }
    return '<div class="field"><label for="' + esc(id) + '">' + esc(label) + '</label>' +
      '<input id="' + esc(id) + '" type="' + esc(type || 'text') + '" data-field="' + esc(key) + '" value="' + esc(value) + '"' + (key === 'refer' ? ' readonly' : '') + '></div>';
  }).join('') + '</div>';
}

function panelMarkup(panel, state, index) {
  let body = '';
  switch (panel.kind) {
    case 'info':
      body = (panel.text ? '<p class="dash-panel__text">' + esc(panel.text) + '</p>' : '') +
        fieldMarkup(panel.fields || [], state, 'i' + index) +
        (panel.field ? fieldMarkup([[panel.field, panel.field.replace(/^./, c => c.toUpperCase()), 'text']], state, 'i' + index) : '') +
        (panel.links ? linksMarkup(panel.links) : '') + controlsMarkup(panel.controls);
      break;
    case 'controls':
      body = controlsMarkup(panel.controls);
      break;
    case 'links':
      body = linksMarkup(panel.links) + controlsMarkup(panel.controls);
      break;
    case 'settings':
      body = fieldMarkup(panel.fields || [], state, 's' + index) + controlsMarkup(panel.controls);
      break;
    case 'metrics':
      body = '<div class="dash-metrics" data-metrics></div>' + controlsMarkup(panel.controls);
      break;
    case 'board':
      body = '<div class="dash-board" data-board></div>' + controlsMarkup(panel.controls);
      break;
    case 'list':
      body = '<div class="dash-list" data-list="' + esc(panel.list) + '"></div>' + controlsMarkup(panel.controls);
      break;
    case 'social':
      body = '<div class="dash-social" data-social></div>';
      break;
    default:
      body = controlsMarkup(panel.controls);
  }
  return '<section class="dash-panel"><div class="dash-panel__head"><h2>' + esc(panel.title) + '</h2></div>' + body + '</section>';
}

function shellMarkup(surface, state) {
  return '<header class="dash-topbar">' +
      '<a class="dash-brand" href="/"><img src="/brand.svg" alt="Polsia Free v1"><span>Polsia Free v1 <small>free workspace</small></span></a>' +
      '<div class="dash-topbar__actions">' +
        '<a href="/dashboard/social/" class="dash-top">SOCIAL</a>' +
        '<a href="/studio/" class="dash-top">TEAM WORKSPACE</a>' +
        '<button type="button" class="dash-top" data-action="logout">LOG OUT</button>' +
      '</div>' +
    '</header>' +
    '<div class="dash-layout">' + navMarkup(surface) +
      '<main class="dash-main">' +
        '<p class="dash-crumb">Dashboard / ' + esc(surface.label) + '</p>' +
        '<h1>' + esc(surface.title) + '</h1>' +
        '<p class="dash-intro">' + esc(surface.intro) + '</p>' +
        '<span class="dash-free">NO SUBSCRIPTION · NO CREDITS · ALL FEATURES UNLOCKED</span>' +
        surface.panels.map((p, i) => panelMarkup(p, state, i)).join('') +
        '<section class="dash-panel dash-audit"><div class="dash-panel__head"><h2>Action audit log</h2>' +
          '<span class="dash-hint">Every control dispatches through the team bus. Sensitive actions remember your approval.</span></div>' +
          '<div id="dash-audit"></div>' +
        '</section>' +
      '</main>' +
    '</div>' +
    '<footer class="dash-footer"><a href="/about">ABOUT</a><a href="/terms">TERMS</a><a href="/privacy">PRIVACY</a>' +
      '<a href="/changelog">CHANGELOG</a><a href="/studio/">WORKSPACE</a></footer>' +
    '<div id="dash-toast" class="dash-toast" role="status" aria-live="polite" hidden></div>';
}

/* -------------------------------------------------------- dynamic regions */
function actionBadge(a) {
  const map = {
    queued: 'queued', running: 'running', paused: 'paused', 'awaiting-approval': 'needs approval',
    done: 'done', failed: 'failed', undone: 'undone'
  };
  return '<span class="dash-state is-' + esc(a.status) + '">' + esc(map[a.status] || a.status) + '</span>';
}

function renderAudit() {
  const box = $('#dash-audit');
  if (!box) return;
  const actions = bus.all().slice(0, 40);
  if (!actions.length) {
    box.innerHTML = '<p class="dash-empty">No actions yet. Press any button on this page and it will be recorded here with its owner, status, timing and result.</p>';
    return;
  }
  box.innerHTML = '<div class="dash-table"><div class="dash-tr dash-th">' +
    '<span>Action</span><span>Owner</span><span>Status</span><span>Timing</span><span>Result</span><span>Control</span></div>' +
    actions.map(a => {
      const controls = [];
      if (a.status === 'awaiting-approval') controls.push('<button data-approve="' + esc(a.id) + '">Approve &amp; remember</button>');
      if (a.status === 'running') controls.push('<button data-pause="' + esc(a.id) + '">Pause</button>');
      if (a.status === 'paused') controls.push('<button data-resume="' + esc(a.id) + '">Resume</button>');
      if (a.status === 'failed') controls.push('<button data-retry="' + esc(a.id) + '">Try again</button>');
      if (a.undo) controls.push('<button data-undo="' + esc(a.id) + '">Undo</button>');
      return '<div class="dash-tr">' +
        '<span><b>' + esc(a.label) + '</b><em>' + esc(a.id) + '</em>' +
          (a.retryCount ? '<em>' + a.retryCount + ' retr' + (a.retryCount === 1 ? 'y' : 'ies') + '</em>' : '') + '</span>' +
        '<span>' + esc(a.owner) + '</span>' +
        '<span>' + actionBadge(a) + '<i class="dash-progress"><i style="width:' + (a.progress || 0) + '%"></i></i></span>' +
        '<span>' + esc(a.started) + (a.finished ? '<br>→ ' + esc(a.finished) : '') + '</span>' +
        '<span>' + esc(a.result || '') + '</span>' +
        '<span class="dash-row-actions">' + (controls.join('') || '—') + '</span>' +
      '</div>';
    }).join('') + '</div>';
}

function renderList(el) {
  const key = el.dataset.list;
  const d = readState().dashboard || {};
  const items = d[key] || [];
  if (!items.length) {
    el.innerHTML = '<p class="dash-empty">' + (key === 'portfolio' ? 'No finished work yet — completed tasks appear here automatically.' : 'Nothing here yet. Use the buttons above to create the first entry in test mode.') + '</p>';
    return;
  }
  el.innerHTML = items.slice(0, 20).map(item => {
    if (key === 'notifications') return '<div class="dash-item' + (item.read ? ' is-read' : '') + '"><b>' + esc(item.kind || 'event') + '</b><span>' + esc(item.text) + '</span><time>' + esc(item.at) + '</time></div>';
    if (key === 'tweets') return '<div class="dash-item"><b>POST · test mode</b><span>' + esc(item.text) + '</span><time>' + esc(item.at) + '</time></div>';
    if (key === 'emails') return '<div class="dash-item"><b>' + esc(item.subject) + '</b><span>To ' + esc(item.to) + ' · ' + esc(item.mode || 'test') + '</span><time>' + esc(item.at) + '</time></div>';
    if (key === 'media') return '<div class="dash-item dash-item--media"><span class="dash-thumb">' + esc(item.kind === 'video' ? '▶' : '▧') + '</span><b>' + esc(item.label) + '</b><span>' + esc(item.mode || 'test') + '</span><time>' + esc(item.at) + '</time></div>';
    if (key === 'portfolio') return '<div class="dash-item"><b>' + esc(item.title) + '</b><span>' + esc(item.status || 'done') + '</span><time>' + esc(item.at) + '</time></div>';
    return '<div class="dash-item"><b>' + esc(item.label || item.name || item.title || 'Entry') + '</b><span>' + esc(item.text || item.status || '') + '</span><time>' + esc(item.at || '') + '</time></div>';
  }).join('');
}

function renderMetrics(el) {
  const state = readState();
  const m = state.metrics || {};
  const d = state.dashboard || {};
  const rows = [
    ['Tasks attempted', m.attempted || 0], ['Tasks done', m.done || 0],
    ['Retries', m.retries || 0], ['Rounds', m.rounds || 0],
    ['Test checkouts', (state.transactions || []).length],
    ['Posts (test)', (d.tweets || []).length], ['Media (test)', (d.media || []).length],
    ['Connections', Object.values(d.social || {}).filter(s => s.status === 'connected').length + ' / ' + SOCIAL_CONNECTIONS.length]
  ];
  el.innerHTML = '<div class="dash-statgrid">' + rows.map(([k, v]) => '<div><span>' + esc(k) + '</span><b>' + esc(v) + '</b></div>').join('') + '</div>';
}

function renderBoard(el) {
  const d = readState().dashboard || {};
  const tasks = d.tasks || [];
  const cols = { todo: [], working: [], review: [], done: [] };
  tasks.forEach(t => { (cols[t.status] || cols.todo).push(t); });
  el.innerHTML = '<div class="dash-boardgrid">' + Object.keys(cols).map(k =>
    '<div><h3>' + esc(k) + ' <span>' + cols[k].length + '</span></h3>' +
    (cols[k].length ? cols[k].map(t => '<div class="dash-boardcard">' + esc(t.title) + '</div>').join('') : '<p class="dash-empty">Nothing here</p>') +
    '</div>').join('') + '</div>';
}

function renderSocial(el) {
  const state = readState();
  const d = state.dashboard || {};
  el.innerHTML = '<div class="dash-socialgrid">' + SOCIAL_CONNECTIONS.map(c => {
    const rec = (d.social || {})[c.id] || {};
    const status = rec.status || c.status;
    return '<article class="dash-connection" data-connection="' + esc(c.id) + '">' +
      '<div class="dash-connection__top"><b>' + esc(c.name) + '</b><span class="dash-state is-' + esc(status) + '">' + esc(status) + '</span></div>' +
      '<p class="dash-cat">' + esc(c.category) + (c.readOnly ? ' · read-only by default' : '') + '</p>' +
      '<p class="dash-scopes"><b>Scopes:</b> ' + c.scopes.map(esc).join(', ') + '</p>' +
      '<ol class="dash-steps">' + c.connectSteps.map(s => '<li>' + esc(s) + '</li>').join('') + '</ol>' +
      '<p class="dash-preview"><b>Test preview:</b> ' + esc(c.preview) + (rec.previewSent ? ' · preview sent ' + esc(rec.previewSent) : '') + '</p>' +
      '<div class="dash-row-actions">' +
        '<button data-action="connect-social" data-platform="' + esc(c.id) + '">Connect (test mode)</button>' +
        '<button data-action="test-social" data-platform="' + esc(c.id) + '">Preview report</button>' +
        '<button data-action="disconnect-social" data-platform="' + esc(c.id) + '">Disconnect</button>' +
      '</div>' +
      '<p class="dash-nosecret">No secret is stored — credentials stay in your own OAuth flow.</p>' +
    '</article>';
  }).join('') + '</div>';
}

function renderDynamic() {
  renderAudit();
  $$('[data-list]').forEach(renderList);
  $$('[data-metrics]').forEach(renderMetrics);
  $$('[data-board]').forEach(renderBoard);
  $$('[data-social]').forEach(renderSocial);
}

/* -------------------------------------------------------------- actions */
function toast(text) {
  const el = $('#dash-toast');
  if (!el) return;
  el.textContent = text;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.hidden = true; }, 4200);
}

function nearestValue(button) {
  const panel = button.closest('.dash-panel');
  if (!panel) return '';
  const input = $('[data-action-input]', panel) || $('input[data-field]', panel);
  return input ? String(input.value || '').trim() : '';
}

function saveForm(surface) {
  const state = readState();
  const values = {};
  $$('input[data-field]').forEach(i => { values[i.dataset.field] = i.type === 'checkbox' ? i.checked : i.value.trim(); });
  if (surface.slug === 'settings') {
    state.dashboard.settings = { updates: !!values.updates, compact: !!values.compact };
    state.dashboard.address = values.address || '';
    document.body.classList.toggle('compact-layout', !!values.compact);
  } else if (surface.slug === 'personal-account') {
    state.account.name = values.name || '';
    state.account.email = values.email || '';
  }
  writeState(state);
  return values;
}

function wireActions() {
  document.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;

    if (b.dataset.approve) { bus.approve(b.dataset.approve); toast('Approved — authorisation remembered for this action.'); return; }
    if (b.dataset.pause) { bus.pause(b.dataset.pause); return; }
    if (b.dataset.resume) { bus.resume(b.dataset.resume); return; }
    if (b.dataset.retry) { bus.retry(b.dataset.retry); toast('Retrying with an alternate approach.'); return; }
    if (b.dataset.undo) { bus.undo(b.dataset.undo); toast('Local change reversed.'); return; }

    const id = b.dataset.action;
    if (!id) return;
    const detail = nearestValue(b);
    const ctx = { detail, platform: b.dataset.platform || '' };
    if (['save-settings', 'save-address', 'save-account'].includes(id)) {
      const values = saveForm(current);
      ctx.detail = JSON.stringify(values);
    }
    const rec = bus.dispatch(id, ctx);
    if (!rec) return;
    if (rec.status === 'awaiting-approval') toast('This action needs your approval once — it will be remembered afterwards.');
    else if (rec.status === 'running') toast(rec.label + ' → ' + rec.owner + ' (working)');
    else if (rec.status === 'done') toast(rec.label + ' → done');
  });

  /* Keep form field edits in memory for the next report without re-rendering. */
  document.addEventListener('change', e => {
    if (!e.target.matches('input[data-field]')) return;
    const state = readState();
    const key = e.target.dataset.field;
    if (key === 'updates' || key === 'compact') {
      state.dashboard.settings[key] = e.target.checked;
      if (key === 'compact') document.body.classList.toggle('compact-layout', e.target.checked);
    } else if (key === 'address') state.dashboard.address = e.target.value.trim();
    else if (key === 'name' || key === 'email') state.account[key] = e.target.value.trim();
    writeState(state);
  });
}

/* ------------------------------------------------------------------ init */
export function initDashboard() {
  if (!document.body.classList.contains('dashboard-page')) return;
  const root = $('#dash-app');
  if (!root) return;
  current = surfaceFromPath(location.pathname);
  /* The real visual target is the authenticated company dashboard. Company
     links (/dashboard/<company>/) resolve to the same home as /dashboard/. */
  if (!current || current.slug === 'overview') {
    initDashboardHome(root);
    return;
  }
  const state = readState();
  bus.reconcile();
  bus.setUpdateHandler(renderDynamic);
  root.innerHTML = shellMarkup(current, state);
  renderDynamic();
  wireActions();
  subscribe(renderDynamic);
  postMessage('human', current.slug === 'overview' ? 'atlas' : 'relay', 'event',
    'Opened dashboard surface: ' + current.label, 'event');
}

/* Module entry — Vite keeps the module only because this call is a side effect. */
initDashboard();

