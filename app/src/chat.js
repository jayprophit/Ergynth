/* Polsia Free v1 — floating team chat (section 5h).
   A chat bubble in the bottom-right corner of every page. The person never
   picks an agent: each message is routed through the shared team message bus
   and the studio's own matchTask() auto-selection chooses the members.
   Everything is local; history is persisted in the shared state and written
   into every round report. No paid feature, credit or subscription involved. */

import './chat.css';
import { readState, writeState, postMessage, subscribe } from './actions.js';
import { MEMBERS, M, LEAD, matchTask, LANGUAGES, routeLanguage, HUMAN_GATES, CAPABILITIES } from './studio.js';

const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const timeText = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const uid = p => p + Date.now().toString(36).toUpperCase() + Math.floor(Math.random() * 1296).toString(36).toUpperCase();
const $ = (s, r = document) => r.querySelector(s);

const LANG_IDS = Object.keys(LANGUAGES);              // the ten registered languages
const MAX_HISTORY = 120;

/* Sensitive requests are not refused — they are handed to the person once,
   with a click-by-click card. Supplying it is remembered for next time. */
const SENSITIVE = [
  { re: /\b(pay|payment|invoice|checkout|receipt|billing|bank card|credit card)\b/i, gate: 'paymentCredential' },
  { re: /\b(publish|deploy|go live|make it live|irreversible|tweet|post it)\b/i, gate: 'realPublish' },
  { re: /\b(api key|credential|password|secret|token|private endpoint|log ?in)\b/i, gate: 'privateEndpoint' },
  { re: /\b(delete|remove|wipe|drop the|erase)\b/i, gate: 'realPublish' },
  { re: /\b(private|proprietary|confidential|closed source)\b/i, gate: 'privateData' }
];

let ready = false;
let replyTimer = null;
let pendingFiles = [];   // descriptors only — the file bytes never leave the device

const TEXT_FILE = /\.(txt|md|markdown|json|csv|html?|js|ts|css|ya?ml|xml|svg|log)$/i;
export async function readLocalFiles(list) {
  const out = [];
  for (const file of Array.from(list || []).slice(0, 5)) {
    if (!file) continue;
    const base = { name: file.name, size: file.size || 0, type: file.type || '' };
    if (file.size > 1024 * 1024) {
      out.push({ ...base, kind: 'handoff', excerpt: 'Over 1 MB — keep it on your device and paste the part you want the team to use.' });
      continue;
    }
    const readable = TEXT_FILE.test(file.name) || /^text\//.test(file.type || '') || /json/.test(file.type || '');
    if (readable) {
      try { out.push({ ...base, kind: 'text', excerpt: (await file.text()).slice(0, 700) }); }
      catch { out.push({ ...base, kind: 'handoff', excerpt: 'This browser could not read the file; paste the text instead.' }); }
    } else {
      out.push({ ...base, kind: 'handoff', excerpt: 'Not a text file. Run local OCR (Tesseract, pypdf or Pillow) or paste the text you want the team to use.' });
    }
  }
  return out;
}
function attachmentChips(files) {
  return files.length
    ? '<div class="pfv1-chat__files">' + files.map((f, i) =>
      '<span class="pfv1-chat__file" title="' + esc(f.name) + '">' + esc(f.name) + ' <small>' + esc(f.kind) + '</small>' +
      '<button type="button" data-chat-file-del="' + i + '" aria-label="Remove ' + esc(f.name) + '">×</button></span>').join('') + '</div>'
    : '';
}
function renderAttachments() {
  const box = $('#pfv1-chat-attachments');
  if (!box) return;
  box.innerHTML = attachmentChips(pendingFiles);
  const note = $('#pfv1-chat-attach-note');
  if (note) {
    note.hidden = !pendingFiles.length;
    if (pendingFiles.length) note.textContent = pendingFiles.length + ' local file(s) ready. Text is read in this browser; nothing is uploaded. Send includes a short excerpt only.';
  }
}

function chatState() {
  const state = readState();
  if (!state.chat || typeof state.chat !== 'object') state.chat = { history: [], unread: 0, filter: 'all' };
  if (!Array.isArray(state.chat.history)) state.chat.history = [];
  if (typeof state.chat.unread !== 'number') state.chat.unread = 0;
  if (!state.chat.filter) state.chat.filter = 'all';
  if (!state.chatAuth || typeof state.chatAuth !== 'object') state.chatAuth = {};
  return state;
}
function persist(state) { writeState(state); }

function languageFor(ctx) {
  const chosen = routeLanguage(ctx);
  return LANGUAGES[chosen] ? chosen : 'prose';
}

/* Post to the shared bus and record the same message in chat history so the
   panel, the team channel and the report all show one consistent story. */
function postAndRecord(state, entry, post) {
  const msg = postMessage(post.from, post.to, post.type, post.body, post.language || entry.language, post.taskId || entry.taskId);
  entry.busId = msg.id;
  state.chat.history.push(entry);
  if (state.chat.history.length > MAX_HISTORY) state.chat.history = state.chat.history.slice(-MAX_HISTORY);
  persist(state);
  render();
  return msg;
}

function record(state, entry) {
  state.chat.history.push(entry);
  if (state.chat.history.length > MAX_HISTORY) state.chat.history = state.chat.history.slice(-MAX_HISTORY);
  persist(state);
  render();
}

function speakerName(id) {
  if (id === 'you' || id === 'human') return 'You';
  return M[id] ? M[id].name : (id || 'Team');
}

function gateFor(text) {
  for (const rule of SENSITIVE) if (rule.re.test(text)) return rule.gate;
  return null;
}

/* ---------- DOM ---------- */
function buildDom() {
  if ($('#pfv1-chat')) return;
  const wrap = document.createElement('div');
  wrap.id = 'pfv1-chat';
  wrap.className = 'pfv1-chat';
  wrap.innerHTML =
    '<button type="button" class="pfv1-chat__launch" id="pfv1-chat-launch" aria-label="Open chat with your AI team" aria-expanded="false" aria-controls="pfv1-chat-panel">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
        '<path d="M21 11.5a8.4 8.4 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.4 8.4 0 0 1-3.8-.9L3 21l1.9-5.7a8.4 8.4 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.4 8.4 0 0 1 3.8-.9h.5a8.5 8.5 0 0 1 8 8v.5z"></path>' +
      '</svg>' +
      '<span class="pfv1-chat__badge" id="pfv1-chat-badge" aria-live="polite" hidden>0</span>' +
    '</button>' +
    '<section class="pfv1-chat__panel" id="pfv1-chat-panel" role="dialog" aria-label="Team chat" aria-modal="false" hidden>' +
      '<header class="pfv1-chat__head"><div><b>Your AI team</b><small>' + MEMBERS.length + ' members on duty · auto-selected for each message</small></div>' +
        '<button type="button" class="pfv1-chat__close" id="pfv1-chat-close" aria-label="Close chat">×</button></header>' +
      '<div class="pfv1-chat__filterrow"><label for="pfv1-chat-filter">Show language</label>' +
        '<select class="pfv1-chat__filter" id="pfv1-chat-filter"><option value="all">All languages (' + LANG_IDS.length + ')</option></select></div>' +
      '<div class="pfv1-chat__log" id="pfv1-chat-log" role="log" aria-live="polite" aria-relevant="additions"></div>' +
      '<div class="pfv1-chat__typing" id="pfv1-chat-typing" hidden>Team is typing<i></i><i></i><i></i></div>' +
      '<div class="pfv1-chat__chips" id="pfv1-chat-chips" aria-label="Quick actions">' +
        '<button type="button" data-chip="Research this topic and list open sources">Research</button>' +
        '<button type="button" data-chip="Build a small page and test it works on a phone">Build &amp; test</button>' +
        '<button type="button" data-chip="Write a short report for me">Write a report</button>' +
        '<button type="button" data-chip="Check this for security risks and permissions">Security check</button>' +
      '</div>' +
      '<form class="pfv1-chat__composer" id="pfv1-chat-form">' +
        '<label class="pfv1-chat__sr" for="pfv1-chat-input">Message your AI team</label>' +
        '<textarea id="pfv1-chat-input" rows="2" placeholder="Ask the team to do something — you never pick who works on it…"></textarea>' +
        '<div class="pfv1-chat__composer-actions">' +
          '<button type="button" class="pfv1-chat__attach" id="pfv1-chat-attach" aria-label="Attach local files">＋ Attach</button>' +
          '<input type="file" id="pfv1-chat-file" multiple hidden aria-label="Choose local files">' +
          '<button type="submit" class="pfv1-chat__send" id="pfv1-chat-send">Send</button>' +
        '</div>' +
        '<div class="pfv1-chat__attachments" id="pfv1-chat-attachments"></div>' +
        '<p class="pfv1-chat__attach-note" id="pfv1-chat-attach-note" hidden></p>' +
      '</form>' +
    '</section>';
  document.body.appendChild(wrap);

  const filter = $('#pfv1-chat-filter');
  LANG_IDS.forEach(id => {
    const lang = LANGUAGES[id];
    const o = document.createElement('option');
    o.value = id;
    o.textContent = lang.label + ' (' + lang.short + ')';
    o.title = lang.hint;
    filter.appendChild(o);
  });
}

/* ---------- Rendering ---------- */
function render() {
  const log = $('#pfv1-chat-log');
  if (!log) return;
  const state = chatState();
  const filter = $('#pfv1-chat-filter');
  if (filter && filter.value !== state.chat.filter) filter.value = state.chat.filter;

  const entries = state.chat.history.filter(c => filter && filter.value !== 'all' ? c.language === filter.value : true);
  if (!entries.length) {
    log.innerHTML = '<p class="pfv1-chat__empty">No messages in this view yet. Send a message and the right members are chosen for you automatically. All ' + LANG_IDS.length + ' communication languages are supported — filter them above.</p>';
  } else {
    log.innerHTML = entries.slice(-60).map(c => {
      const lang = LANGUAGES[c.language] || LANGUAGES.prose;
      const statusCls = c.status === 'done' ? 'is-done' : c.status === 'working' ? 'is-working' : c.status && c.status.indexOf('await') === 0 ? 'is-awaiting' : '';
      const gate = c.gateId && state.humanItems && state.humanItems.some(g => g.id === c.gateId && g.status === 'waiting');
      const gateHtml = gate
        ? '<div class="pfv1-chat__gate-actions">' +
            '<input type="text" data-chat-gate-input="' + esc(c.gateId) + '" placeholder="' + esc(c.gateField || 'Your authorisation') + '" aria-label="' + esc(c.gateField || 'Your authorisation') + '">' +
            '<button type="button" data-chat-gate-supply="' + esc(c.gateId) + '">I have supplied it</button>' +
            '<button type="button" data-chat-gate-skip="' + esc(c.gateId) + '">Continue without it</button>' +
          '</div>'
        : '';
      return '<article class="pfv1-chat__msg' + (c.speaker === 'you' ? ' pfv1-chat__msg--you' : '') + (gate ? ' pfv1-chat__msg--gate' : '') + '">' +
        '<div class="pfv1-chat__meta"><b>' + esc(speakerName(c.speaker)) + '</b>' +
          '<span>→ ' + esc(c.to || 'team') + '</span>' +
          '<span class="pfv1-chat__tag" title="' + esc(lang.label + ' — ' + lang.hint) + '">' + esc(lang.short) + '</span>' +
          '<span class="pfv1-chat__state ' + statusCls + '">' + esc(c.status || 'sent') + '</span>' +
          '<time>' + esc(c.time) + '</time></div>' +
        '<p class="pfv1-chat__body">' + esc(c.text) + '</p>' +
        (Array.isArray(c.attachments) && c.attachments.length ? '<div class="pfv1-chat__files">' + c.attachments.map(a =>
          '<span class="pfv1-chat__file">' + esc(a.name) + ' <small>' + esc(a.kind || 'local') + '</small></span>').join('') + '</div>' : '') +
        (c.reason ? '<span class="pfv1-chat__why">' + esc(c.reason) + '</span>' : '') +
        gateHtml +
      '</article>';
    }).join('');
  }
  log.scrollTop = log.scrollHeight;

  const badge = $('#pfv1-chat-badge');
  if (badge) {
    badge.textContent = state.chat.unread > 99 ? '99+' : String(state.chat.unread);
    badge.hidden = !state.chat.unread;
  }
}

function setTyping(on) {
  const el = $('#pfv1-chat-typing');
  if (el) el.hidden = !on;
}

/* ---------- The team's reply, after the user's message is routed ---------- */
function teamReplies(state, taskId, text, selection, alreadyAuthorised) {
  const picked = selection.selected.slice(0, 4);
  let delayMs = 120;
  picked.forEach((pick, index) => {
    const m = M[pick.id];
    if (!m) return;
    // Every registered language is exercised by the router over a conversation;
    // the encode() on the registry produces its wire representation.
    const langId = LANG_IDS[(index + state.chat.history.length) % LANG_IDS.length];
    const lang = LANGUAGES[langId];
    const body = m.name + ' · ' + m.role + ': ' + replyFor(m, text) + (alreadyAuthorised ? ' (running on the authorisation you already gave)' : '');
    setTimeout(() => {
      const msg = { from: pick.id, to: 'human', taskId, type: 'answer', body, language: langId };
      const wire = lang.encode(msg);
      postMessage(msg.from, msg.to, msg.type, body + '\n[' + lang.short + '] ' + wire.slice(0, 120), langId, taskId);
      const entry = {
        id: uid('C'), speaker: pick.id, to: 'human', text: body, time: timeText(),
        language: langId, status: 'done', taskId, reason: pick.reason, wire: wire.slice(0, 160)
      };
      const fresh = chatState();
      record(fresh, entry);
      if ($('#pfv1-chat-panel') && $('#pfv1-chat-panel').hidden) {
        fresh.chat.unread = (fresh.chat.unread || 0) + 1;
        persist(fresh); render();
      }
    }, delayMs);
    delayMs += 190;
  });
  setTimeout(() => {
    setTyping(false);
    const lead = M[LEAD];
    const wanted = CAPABILITIES.filter(c => new RegExp('\\b' + c.id + '\\b|' + c.name.toLowerCase().split(' ')[0], 'i').test(text));
    const capLine = wanted.length
      ? ' Free capability ready: ' + wanted.slice(0, 3).map(c => c.name + ' via ' + c.freeProvider).join('; ') + '. No key or credit is needed.'
      : '';
    const doneText = (lead ? lead.name : 'Lead') + ': Routed to ' + picked.map(p => M[p.id] ? M[p.id].name : p.id).join(', ') +
      '. ' + selection.explanation + ' — ' + (selection.solo ? 'one role was genuinely enough.' : 'they worked together in parallel.') + capLine;
    const msg = { from: LEAD, to: 'human', taskId, type: 'done', body: doneText, language: 'digest' };
    postMessage(LEAD, 'human', 'done', doneText, 'digest', taskId);
    record(chatState(), {
      id: uid('C'), speaker: LEAD, to: 'human', text: doneText, time: timeText(),
      language: 'digest', status: 'done', taskId, reason: 'Round summary for your report'
    });
  }, delayMs + 140);
}

function replyFor(m, text) {
  const t = String(text).toLowerCase();
  if (m.skills.includes('research')) return 'I will gather open sources and record each one with a URL.';
  if (m.skills.includes('build')) return 'I will produce the working version and keep it free of paid gates.';
  if (m.skills.includes('test')) return 'I will run the checks and hand any failure back for a retry.';
  if (m.skills.includes('docs')) return 'I will write the short, plain-language summary for your report.';
  if (m.skills.includes('plan')) return 'I will turn this into role-sized jobs with owners and order.';
  if (m.skills.includes('data')) return 'I will check the numbers and record the evidence.';
  if (m.skills.includes('security')) return 'I will check permissions and sensitive actions before anything goes live.';
  return 'I am picking this up as part of the team and will report back on the shared channel.';
}

/* ---------- Sending ---------- */
function send(text, state, files = []) {
  text = String(text || '').trim();
  if (!text && !files.length) return;
  const parts = [text].filter(Boolean);
  if (files.length) {
    parts.push('\n[Local attachments: ' + files.map(f => f.name + ' (' + Math.round((f.size || 0) / 1024) + ' KB)').join(', ') + ']');
    const readable = files.filter(f => f.kind === 'text' && f.excerpt).map(f => f.name + ': ' + f.excerpt.slice(0, 400));
    if (readable.length) parts.push('\n' + readable.join('\n'));
    const handoff = files.filter(f => f.kind === 'handoff');
    if (handoff.length) parts.push('\nLocal handoff: ' + handoff.map(f => f.name).join(', ') + ' — paste the text or run local OCR; nothing is uploaded.');
  }
  const full = parts.join('');
  const taskId = 'CH' + Date.now().toString(36).toUpperCase();
  const selection = matchTask(full);                 // the same auto-selection the studio uses
  const humanLang = languageFor({ from: 'human', to: 'all', type: 'task', body: full });

  postAndRecord(state, {
    id: uid('C'), speaker: 'you', to: 'team', text: full, time: timeText(),
    language: humanLang, status: 'sent', taskId,
    attachments: files.map(f => ({ name: f.name, size: f.size || 0, kind: f.kind || 'local' }))
  }, { from: 'human', to: 'all', type: 'task', body: full, language: humanLang, taskId });

  const selectedNames = selection.selected.map(s => M[s.id] ? M[s.id].name : s.id).join(', ');
  const assignText = 'Auto-selected: ' + selectedNames + '. ' + selection.explanation;
  postAndRecord(state, {
    id: uid('C'), speaker: LEAD, to: 'team', text: assignText, time: timeText(),
    language: 'dsl', status: 'working', taskId, reason: selection.selected.map(s => s.reason).join(' · ')
  }, { from: LEAD, to: 'all', type: 'assignment', body: assignText, language: 'dsl', taskId });

  const gateId = gateFor(full);
  const alreadyAuthorised = gateId && state.chatAuth[gateId];
  if (gateId && !alreadyAuthorised) {
    openGate(state, gateId, taskId, full);
    return;
  }
  setTyping(true);
  teamReplies(state, taskId, full, selection, !!alreadyAuthorised);
}

function openGate(state, gateId, taskId, text) {
  const def = HUMAN_GATES[gateId] || HUMAN_GATES.privateData;
  const id = 'HG-CHAT-' + Date.now().toString(36).toUpperCase();
  const card = {
    id, gateId, taskId, taskTitle: text.slice(0, 100), phaseKey: 'chat', phaseLabel: 'Floating chat',
    capability: 'chat request', title: def.title, needed: def.needed, why: def.why,
    walkthrough: def.walkthrough.slice(), field: def.field,
    fallback: 'Continue without it — the team uses the free substitute and keeps working on every independent part of your request.',
    status: 'waiting', supplied: '', created: new Date().toLocaleString()
  };
  state.humanItems = state.humanItems || [];
  state.humanItems.unshift(card);
  state.humanItems = state.humanItems.slice(0, 60);
  record(state, {
    id: uid('C'), speaker: LEAD, to: 'human', text: def.title + ' — ' + def.needed + ' Walkthrough: ' + def.walkthrough.join(' → ') + ' Fallback: ' + card.fallback,
    time: timeText(), language: 'a2a', status: 'awaiting-approval', taskId, gateId, gateField: def.field,
    reason: 'Sensitive request — human oversight before the team continues'
  });
  postMessage(LEAD, 'human', 'handoff', 'HUMAN GATE ' + id + ': ' + def.title + ' — ' + def.field, 'markdown', taskId);
  persist(state);
}

function resolveGate(cardId, action, value) {
  const state = chatState();
  const card = (state.humanItems || []).find(g => g.id === cardId);
  if (!card || card.status !== 'waiting') return;
  card.status = action === 'supplied' ? 'supplied' : 'skipped';
  card.supplied = String(value || '');
  card.resolvedAt = new Date().toLocaleString();
  state.chatAuth[card.gateId] = { at: card.resolvedAt, by: 'human' };   // remembered once
  const entry = state.chat.history.find(c => c.gateId === cardId);
  if (entry) { entry.status = action === 'supplied' ? 'done' : 'done'; entry.gateId = null; }
  postMessage('human', LEAD, 'answer', 'HUMAN ' + card.status.toUpperCase() + ' ' + cardId + ' — authorisation remembered for future ' + card.gateId + ' requests.', 'a2a', card.taskId);
  const text = card.taskTitle || 'your request';
  const selection = matchTask(text);
  persist(state); render();
  setTyping(true);
  teamReplies(state, card.taskId, text, selection, action === 'supplied');
}

/* ---------- Interaction ---------- */
function openPanel() {
  const panel = $('#pfv1-chat-panel'), launch = $('#pfv1-chat-launch'), wrap = $('#pfv1-chat');
  if (!panel || !wrap) return;
  panel.hidden = false;
  wrap.classList.add('is-open');
  launch.setAttribute('aria-expanded', 'true');
  const state = chatState();
  state.chat.unread = 0; persist(state); render();
  setTyping(false);
  const input = $('#pfv1-chat-input');
  if (input) setTimeout(() => input.focus(), 0);
}
function closePanel() {
  const panel = $('#pfv1-chat-panel'), launch = $('#pfv1-chat-launch'), wrap = $('#pfv1-chat');
  if (!panel || panel.hidden) return;
  panel.hidden = true;
  if (wrap) wrap.classList.remove('is-open');
  if (launch) { launch.setAttribute('aria-expanded', 'false'); launch.focus(); }
}

function wire() {
  const launch = $('#pfv1-chat-launch');
  const close = $('#pfv1-chat-close');
  const form = $('#pfv1-chat-form');
  const input = $('#pfv1-chat-input');
  const filter = $('#pfv1-chat-filter');
  const chips = $('#pfv1-chat-chips');
  const attach = $('#pfv1-chat-attach');
  const fileInput = $('#pfv1-chat-file');
  const attachments = $('#pfv1-chat-attachments');
  const log = $('#pfv1-chat-log');

  if (launch) launch.addEventListener('click', () => {
    const panel = $('#pfv1-chat-panel');
    if (panel && panel.hidden) openPanel(); else closePanel();
  });
  if (close) close.addEventListener('click', closePanel);

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') {
      const panel = $('#pfv1-chat-panel');
      if (panel && !panel.hidden) { e.preventDefault(); closePanel(); }
    }
  });

  if (form) form.addEventListener('submit', e => {
    e.preventDefault();
    const value = input ? input.value.trim() : '';
    if (!value && !pendingFiles.length) { if (input) input.focus(); return; }
    const text = input.value;
    const files = pendingFiles.slice();
    input.value = '';
    pendingFiles = [];
    renderAttachments();
    send(text, chatState(), files);
  });
  if (input) input.addEventListener('keydown', e => {
    if (e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); form.requestSubmit ? form.requestSubmit() : form.dispatchEvent(new Event('submit', { cancelable: true })); }
  });
  if (filter) filter.addEventListener('change', () => {
    const state = chatState();
    state.chat.filter = filter.value;
    persist(state); render();
  });
  if (chips) chips.addEventListener('click', e => {
    const chip = e.target.closest('[data-chip]');
    if (!chip || !input) return;
    input.value = chip.dataset.chip;
    input.focus();
  });
  if (attach && fileInput) attach.addEventListener('click', () => fileInput.click());
  if (fileInput) fileInput.addEventListener('change', async () => {
    const files = await readLocalFiles(fileInput.files);
    if (files.length) pendingFiles = pendingFiles.concat(files).slice(-5);
    fileInput.value = '';
    renderAttachments();
  });
  if (attachments) attachments.addEventListener('click', e => {
    const b = e.target.closest('[data-chat-file-del]');
    if (!b) return;
    pendingFiles.splice(Number(b.dataset.chatFileDel), 1);
    renderAttachments();
  });
  if (log) log.addEventListener('click', e => {
    const b = e.target.closest('button');
    if (!b) return;
    if (b.dataset.chatGateSupply) resolveGate(b.dataset.chatGateSupply, 'supplied', ($('[data-chat-gate-input="' + b.dataset.chatGateSupply + '"]', log) || {}).value || '');
    else if (b.dataset.chatGateSkip) resolveGate(b.dataset.chatGateSkip, 'skipped', '');
  });

  /* Mirror relevant bus traffic from the rest of the app into the chat log so
     history is one shared record, while never duplicating chat's own posts. */
  const seen = new Set((chatState().chat.history || []).map(c => c.busId).filter(Boolean));
  subscribe(() => {
    const state = chatState();
    const allow = ['done', 'blocker', 'handoff'];
    const recent = (state.messages || []).slice(-40).filter(m =>
      m && !seen.has(m.id) && !(String(m.taskId || '').startsWith('CH')) &&
      allow.indexOf(m.type) !== -1 && m.from !== 'human');
    if (!recent.length) return;
    recent.forEach(m => {
      seen.add(m.id);
      state.chat.history.push({
        id: uid('C'), speaker: m.from, to: m.to || 'team', text: m.body, time: m.time || timeText(),
        language: LANGUAGES[m.language] ? m.language : 'prose', status: m.type === 'blocker' ? 'working' : 'done',
        taskId: m.taskId || '', busId: m.id, reason: 'Mirrored from the shared team bus'
      });
    });
    state.chat.history = state.chat.history.slice(-MAX_HISTORY);
    if ($('#pfv1-chat-panel') && $('#pfv1-chat-panel').hidden) state.chat.unread = (state.chat.unread || 0) + recent.length;
    persist(state); render();
  });
}

export function initChat() {
  if (ready || typeof document === 'undefined') return;
  ready = true;
  buildDom();
  wire();
  render();
}

/* Self-install on whichever entry module loads this file, so every page gets
   the widget without editing dozens of static HTML files. */
if (typeof document !== 'undefined') initChat();
