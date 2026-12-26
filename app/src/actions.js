/* Polsia Free v1 — dashboard action bus.
   Every captured control dispatches here. Each action is a real record with
   id / owner / status / started / finished / result / retryCount, shows
   progress, can be paused and retried, can be undone where possible, and asks
   for remembered human approval on destructive or irreversible actions.
   Records and bus messages live in the same localStorage state as the studio,
   so they appear in the shared team channel and the round report. */

import { ACTION_BY_ID, DASHBOARD_ACTIONS } from './dash-data.js';

export const STATE_KEY = 'pfv1_state_v2';

const uid = (p) => p + Date.now().toString(36).toUpperCase() + Math.floor(Math.random() * 1296).toString(36).toUpperCase();
const nowText = () => new Date().toLocaleString();
const timeText = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const hash = (s) => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) | 0; return Math.abs(h); };

function blankDashboard() {
  return {
    tweets: [], emails: [], tasks: [], media: [], capabilities: [], companies: [],
    subscribers: [], feedback: [], notifications: [], refer: uid('REF'), address: '',
    settings: { updates: true, compact: false },
    social: {}, payments: { status: 'not-configured' }, integrations: {},
    lastRefresh: ''
  };
}

function defaults() {
  return {
    actions: [], actionApprovals: {},
    dashboard: blankDashboard(),
    messages: [], handoffs: [], channelFilter: 'all',
    // Section 5h — floating chat history and remembered gate authorisation.
    chat: { history: [], unread: 0, filter: 'all' }, chatAuth: {},
    authorisation: null, scopes: {}, integrations: {}, payments: {},
    metrics: { attempted: 0, done: 0, retries: 0, blocked: 0, rounds: 0, loops: 0 },
    account: { name: '', email: '', settings: {}, companies: [], feedback: [] }
  };
}

export function readState() {
  try {
    const raw = JSON.parse(localStorage.getItem(STATE_KEY) || 'null');
    if (!raw || typeof raw !== 'object') return defaults();
    const base = defaults();
    return {
      ...base, ...raw,
      dashboard: { ...base.dashboard, ...(raw.dashboard || {}), settings: { ...base.dashboard.settings, ...((raw.dashboard || {}).settings || {}) } },
      actions: Array.isArray(raw.actions) ? raw.actions : [],
      actionApprovals: raw.actionApprovals || {},
      messages: Array.isArray(raw.messages) ? raw.messages : []
    };
  } catch { return defaults(); }
}

export function writeState(state) {
  try { localStorage.setItem(STATE_KEY, JSON.stringify(state)); } catch { /* storage full */ }
}

/* A message in the same wire format the studio's shared channel reads. */
export function postMessage(from, to, type, body, language = 'prose', taskId = '') {
  const state = readState();
  const msg = { id: uid('M'), from, to, taskId, type, body, time: timeText(), priority: 'normal', language };
  msg.payload = language === 'json'
    ? JSON.stringify({ from, to, taskId, type, body, time: msg.time, priority: 'normal', language })
    : language === 'dsl' ? 'TASK - ' + body
      : language === 'event' ? 'EVENT action.dispatched :: ' + body
        : language === 'a2a' ? JSON.stringify({ protocol: 'a2a', method: 'message/send', params: { from, to, taskId, parts: [{ kind: 'text', text: body }] } })
          : body;
  state.messages.push(msg);
  if (state.messages.length > 250) state.messages = state.messages.slice(-250);
  writeState(state);
  notify();
  return msg;
}

const listeners = new Set();
export function subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn); }
export function notify() { listeners.forEach(fn => { try { fn(); } catch { /* ignore a bad listener */ } }); }

const DEFAULT_STEPS = ['Prepare', 'Work', 'Review', 'Record result'];

/* The action engine. One instance per page; state is always read fresh so
   the studio and dashboard cannot overwrite each other's work. */
class ActionBus {
  constructor() {
    this.timer = null;
    this.onUpdate = null;
  }

  setUpdateHandler(fn) { this.onUpdate = fn; }
  changed() { notify(); if (this.onUpdate) this.onUpdate(); }

  all() { return readState().actions || []; }
  get(id) { return (readState().actions || []).find(a => a.id === id) || null; }
  approvals() { return readState().actionApprovals || {}; }

  /* Record a notification so the Notifications surface has live content. */
  notice(text, kind = 'action') {
    const state = readState();
    state.dashboard.notifications.unshift({ id: uid('N'), text, kind, at: nowText(), read: false });
    state.dashboard.notifications = state.dashboard.notifications.slice(0, 60);
    writeState(state);
  }

  dispatch(defId, ctx = {}) {
    const def = ACTION_BY_ID[defId];
    if (!def) return null;
    const state = readState();
    state.actions = state.actions || [];
    const record = {
      id: uid('A'), defId, label: def.label, surface: def.surface, owner: def.owner,
      mode: def.mode, status: 'queued', started: nowText(), startedMs: Date.now(),
      finished: null, result: '', retryCount: 0, progress: 0, undo: null,
      steps: (def.steps && def.steps.length ? def.steps : DEFAULT_STEPS).slice(),
      currentStep: 0, note: def.note || '', gate: def.gate || '', ctx: { ...ctx }
    };
    state.actions.unshift(record);
    state.actions = state.actions.slice(0, 200);
    state.metrics = state.metrics || {};
    state.metrics.attempted = (state.metrics.attempted || 0) + 1;
    writeState(state);

    postMessage('human', def.owner, def.mode === 'destructive' ? 'blocker' : 'task',
      'ACTION ' + record.id + ' · ' + def.label + ' → ' + def.owner + (ctx.detail ? ' · ' + ctx.detail : ''),
      def.mode === 'destructive' ? 'a2a' : 'dsl');

    const needsApproval = (def.mode === 'destructive' || !!def.gate) && !state.actionApprovals[defId];
    if (needsApproval) {
      this.set(record.id, { status: 'awaiting-approval', result: 'Waiting for remembered human approval.', needsApproval: true });
      this.notice('Approval needed: ' + def.label, 'approval');
      postMessage(def.owner, 'human', 'handoff', 'APPROVAL needed for ' + def.label + ' (' + record.id + '). Approve once and it will be remembered.', 'markdown');
      this.changed();
      return this.get(record.id);
    }
    return this.begin(record.id);
  }

  begin(id) {
    const rec = this.get(id);
    if (!rec) return null;
    const def = ACTION_BY_ID[rec.defId] || {};
    this.set(id, { status: 'running', needsApproval: false, currentStep: 0, progress: 0, result: 'Working…' });
    postMessage(rec.owner, 'all', 'update', 'START ' + rec.label + ' (' + rec.id + ') — owner ' + rec.owner, 'prose');
    this.notice('Started: ' + rec.label, 'action');
    if (def.mode !== 'long') this.finish(id, 'Done: ' + rec.label + (def.note ? ' · ' + def.note : ''), true);
    else this.ensureTimer();
    this.changed();
    return this.get(id);
  }

  approve(id) {
    const rec = this.get(id);
    if (!rec || rec.status !== 'awaiting-approval') return rec;
    const state = readState();
    state.actionApprovals[rec.defId] = { at: nowText(), by: 'human', record: rec.id };
    writeState(state);
    postMessage('human', rec.owner, 'answer', 'APPROVED ' + rec.label + ' — authorisation remembered for this action.', 'a2a');
    this.notice('Approved & remembered: ' + rec.label, 'approval');
    return this.begin(id);
  }

  set(id, patch) {
    const state = readState();
    const rec = (state.actions || []).find(a => a.id === id);
    if (!rec) return null;
    Object.assign(rec, patch);
    writeState(state);
    return rec;
  }

  pause(id) {
    const rec = this.get(id);
    if (!rec || rec.status !== 'running') return rec;
    this.set(id, { status: 'paused', result: 'Paused at ' + (rec.steps[rec.currentStep] || 'work') + '.' });
    postMessage(rec.owner, 'human', 'update', 'PAUSED ' + rec.label + ' (' + id + ')', 'dsl');
    this.notice('Paused: ' + rec.label, 'action');
    this.changed();
    return this.get(id);
  }

  resume(id) {
    const rec = this.get(id);
    if (!rec || rec.status !== 'paused') return rec;
    this.set(id, { status: 'running', result: 'Working…' });
    this.ensureTimer();
    this.changed();
    return this.get(id);
  }

  retry(id) {
    const rec = this.get(id);
    if (!rec) return rec;
    this.set(id, { status: 'running', retryCount: (rec.retryCount || 0) + 1, progress: 0, currentStep: 0, result: 'Retrying with an alternate approach…', finished: null });
    const state = readState();
    state.metrics = state.metrics || {};
    state.metrics.retries = (state.metrics.retries || 0) + 1;
    writeState(state);
    postMessage(rec.owner, 'all', 'blocker', 'RETRY ' + rec.label + ' (' + id + ') attempt ' + (rec.retryCount + 1), 'dsl');
    this.notice('Retried: ' + rec.label, 'action');
    this.ensureTimer();
    this.changed();
    return this.get(id);
  }

  finish(id, result, success) {
    const rec = this.get(id);
    if (!rec) return rec;
    const def = ACTION_BY_ID[rec.defId] || {};
    const now = nowText();
    this.set(id, {
      status: success ? 'done' : 'failed', finished: now, progress: success ? 100 : rec.progress,
      result, undo: success && def.undoKind ? { kind: def.undoKind, at: now } : null
    });
    if (success) this.applyEffect(rec, def);
    const state = readState();
    state.metrics = state.metrics || {};
    if (success) state.metrics.done = (state.metrics.done || 0) + 1;
    else state.metrics.blocked = (state.metrics.blocked || 0) + 1;
    writeState(state);
    postMessage(rec.owner, 'all', success ? 'done' : 'blocker',
      (success ? 'DONE ' : 'FAILED ') + rec.label + ' (' + id + ') — ' + result, success ? 'digest' : 'dsl');
    this.notice((success ? 'Done: ' : 'Failed: ') + rec.label + ' — ' + result, success ? 'done' : 'failure');
    this.changed();
    return this.get(id);
  }

  /* Local, free effects. Nothing here charges, buys or publishes live. */
  applyEffect(rec, def) {
    const state = readState();
    const d = state.dashboard;
    const detail = (rec.ctx && rec.ctx.detail) || '';
    const stamp = nowText();
    switch (rec.defId) {
      case 'tweet':
        d.tweets.unshift({ id: uid('TW'), text: detail || 'Competitor price and stock changes are easy to miss until they matter. your company tracks public product pages.', at: stamp, mode: 'test' });
        break;
      case 'cold-outreach':
        d.emails.unshift({ id: uid('EM'), subject: 'Cold outreach (test mode)', to: detail || 'recipient@example.com', at: stamp, mode: 'test' });
        break;
      case 'image': case 'video':
        d.media.unshift({ id: uid('MD'), kind: rec.defId, label: (rec.defId === 'image' ? 'Image' : 'Video') + ' placeholder', at: stamp, mode: 'test' });
        break;
      case 'new-capability':
        d.capabilities.unshift({ id: uid('CP'), label: detail || 'New capability', at: stamp });
        break;
      case 'new-company': case 'create-company':
        d.companies.unshift({ id: uid('CO'), name: detail || 'My company', at: stamp });
        break;
      case 'send-feedback':
        d.feedback.unshift({ id: uid('FB'), text: detail || 'No comment', at: stamp });
        break;
      case 'stay-in-loop': {
        // Test mode only: the address is recorded locally. Nothing is sent to
        // any service, and approval is remembered by the shared action bus.
        d.subscribers = d.subscribers || [];
        d.subscribers.unshift({ id: uid('SUB'), email: detail || '', at: stamp, mode: 'test', page: (rec.ctx && rec.ctx.page) || '' });
        break;
      }
      case 'new-tasks':
        d.tasks.unshift({ id: uid('DT'), title: detail || 'New task from the team', status: 'todo', at: stamp });
        break;
      case 'connect-x-account':
        d.social.x = { status: 'connected', at: stamp, mode: 'test' };
        break;
      case 'connect-social': {
        const pid = (rec.ctx && rec.ctx.platform) || 'x';
        d.social[pid] = { status: 'connected', at: stamp, mode: 'test' };
        break;
      }
      case 'test-social': {
        const pid = (rec.ctx && rec.ctx.platform) || 'x';
        if (d.social[pid]) d.social[pid].previewSent = stamp;
        break;
      }
      case 'disconnect-social': {
        const pid = (rec.ctx && rec.ctx.platform) || 'x';
        d.social[pid] = { status: 'disconnected', at: stamp };
        break;
      }
      case 'setup-payments':
        d.payments.status = 'test-mode';
        break;
      case 'refresh': case 'refresh-email':
        d.lastRefresh = stamp;
        break;
      case 'mark-all-read':
        d.notifications.forEach(n => { n.read = true; });
        break;
      case 'notifications':
        d.notifications.unshift({ id: uid('N'), text: 'Inbox opened', at: stamp, read: true });
        break;
      case 'meta-ads':
        d.integrations['meta-ads'] = d.integrations['meta-ads'] === 'running' ? 'not-running' : 'running';
        break;
      case 'auto-mode':
        d.integrations['auto-mode'] = d.integrations['auto-mode'] === 'on' ? 'off' : 'on';
        break;
      case 'night-task':
        d.integrations['night-task'] = 'queued';
        break;
      case 'logout':
        d.integrations['logout'] = 'local-session-ended';
        break;
      default: break;
    }
    d.notifications = (d.notifications || []).slice(0, 60);
    writeState(state);
  }

  undo(id) {
    const rec = this.get(id);
    if (!rec || !rec.undo || rec.status === 'undone') return rec;
    const state = readState();
    const d = state.dashboard;
    switch (rec.undo.kind) {
      case 'tweet': if (d.tweets.length) d.tweets.shift(); break;
      case 'email': if (d.emails.length) d.emails.shift(); break;
      case 'media': if (d.media.length) d.media.shift(); break;
      case 'task': if (d.tasks.length) d.tasks.shift(); break;
      case 'capability': if (d.capabilities.length) d.capabilities.shift(); break;
      case 'company': if (d.companies.length) d.companies.shift(); break;
      case 'feedback': if (d.feedback.length) d.feedback.shift(); break;
      case 'payments': d.payments.status = 'not-configured'; break;
      case 'nightTask': d.integrations['night-task'] = 'cancelled'; break;
      default: break;
    }
    writeState(state);
    this.set(id, { status: 'undone', undo: null, result: 'Undone — local change reversed.' });
    postMessage(rec.owner, 'all', 'update', 'UNDO ' + rec.label + ' (' + id + ')', 'dsl');
    this.notice('Undone: ' + rec.label, 'action');
    this.changed();
    return this.get(id);
  }

  /* Reconcile records left running by a page reload as paused, with a note. */
  reconcile() {
    const state = readState();
    let changed = false;
    (state.actions || []).forEach(a => {
      if (a.status === 'running') { a.status = 'paused'; a.result = 'Paused by a page reload — resume or retry.'; changed = true; }
    });
    if (changed) writeState(state);
    return changed;
  }

  ensureTimer() {
    if (this.timer) return;
    this.timer = setInterval(() => this.tick(), 350);
  }

  tick() {
    const state = readState();
    const running = (state.actions || []).filter(a => a.status === 'running');
    if (!running.length) { clearInterval(this.timer); this.timer = null; return; }
    let dirty = false;
    running.forEach(rec => {
      const def = ACTION_BY_ID[rec.defId] || {};
      const failOnce = rec.retryCount === 0 && (def.mode === 'long') && hash(rec.id) % 5 === 0;
      const stepMs = def.mode === 'long' ? 700 : 400;
      const since = Date.now() - (rec.stepStartMs || rec.startedMs || Date.now());
      if (since < stepMs) return;
      rec.stepStartMs = Date.now();
      rec.currentStep = (rec.currentStep || 0) + 1;
      rec.progress = Math.min(100, Math.round(rec.currentStep / rec.steps.length * 100));
      if (rec.currentStep >= rec.steps.length) {
        if (failOnce) this.finish(rec.id, 'Failed at “' + rec.steps[rec.steps.length - 1] + '” — use Try again with an alternate approach.', false);
        else this.finish(rec.id, 'Done — ' + rec.steps.join(' → '), true);
      } else {
        rec.result = 'Working: ' + rec.steps[rec.currentStep];
      }
      dirty = true;
    });
    if (dirty) writeState(state);
    this.changed();
  }
}

export const bus = new ActionBus();
export const COUNT = DASHBOARD_ACTIONS.length;
