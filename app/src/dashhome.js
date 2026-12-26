/* Polsia Free v1 — the authenticated dashboard home.
   Structure, order and copy follow the captured dashboard's screenshots and
   accessibility snapshot; the visuals are rebuilt from this project's own
   theme tokens. Every control goes through the shared team action bus, and
   nothing is paid or gated. */

import './styles.css';
import './bridge-client.js'; // optional real-connection bridge
import './dashhome.css';
import './chat.js'; // floating team chat on every page
import { bus, readState, writeState, postMessage, subscribe } from './actions.js';
import { PROVISION_LOG } from './provision-log.js';
import { companyName, companyAddress, companySite, companyCopy } from './companies.js';

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const OWNER_EMAIL = 'jprophit@googlemail.com';
const HANDLE = '@enewonpolsia';

/* Own robot drawing in the same ASCII spirit as the captured mood art. */
const ROBOT = [
  '  🎉\\     /🎉  ',
  '     \\   /     ',
  '┌───────────┐',
  '│  ★    ★   │',
  '│     ▽     │',
  '│  ~~~~~~~  │',
  '└───────────┘'
].join('\n');

const DOC_ART = ' /-/|\n /_/ |\n | |/|\n |^| |\n |_|/';

const STARTUP_LOG = PROVISION_LOG;

const UNITS = [
  ['hours', 'Hours'], ['days', 'Days'], ['weeks', 'Weeks'],
  ['months', 'Months'], ['years', 'Years'], ['nonstop', 'Non stop']
];
const UNIT_MS = { hours: 3600e3, days: 86400e3, weeks: 604800e3, months: 2592000e3, years: 31536000e3, nonstop: 30000 };

function action(id, label, cls = '', detail = '') {
  return '<button type="button" class="dh-btn ' + cls + '" data-action="' + esc(id) + '"' +
    (detail ? ' data-detail="' + esc(detail) + '"' : '') + '>' + esc(label) + '</button>';
}
function linkAction(label, href = '#', cls = '') {
  return '<a class="dh-link ' + cls + '" href="' + esc(href) + '">' + esc(label) + '</a>';
}
function section(id, title, meta, inner, cls = '') {
  return '<section class="dh-section ' + cls + '" id="dh-' + esc(id) + '">' +
    '<div class="dh-section__head"><h2>' + esc(title) + '</h2>' +
    (meta ? '<span class="dh-section__meta">' + meta + '</span>' : '') + '</div>' + inner + '</section>';
}

/* ------------------------------- columns -------------------------------- */

function heroMarkup() {
  return '<section class="dh-section dh-hero" id="dh-hero">' +
    '<div class="dh-section__head"><h2>Polsia</h2></div>' +
    '<div class="dh-identity">' +
      '<pre class="dh-art" aria-hidden="true">' + esc(ROBOT) + '</pre>' +
      '<div class="dh-mood-box"><strong>TRIUMPHANT</strong><span>YOUR COMPANY IS LIVE!</span></div>' +
    '</div>' +
    '<div class="dh-actions dh-actions--joined">' +
      '<button type="button" class="dh-btn dh-btn--joined" data-action="dh-auto-open"><span class="dh-btn__icon" aria-hidden="true">⚡</span>AUTO MODE</button>' +
      '<button type="button" class="dh-btn dh-btn--joined" data-action="night-task"><span class="dh-btn__icon" aria-hidden="true">↻</span>NIGHT TASK</button>' +
    '</div>' +
    '<div class="dh-hero__card">' +
      '<h1 class="dh-hero__title">Hire Your AI Employee</h1>' +
      '<p class="dh-hero__sub">WORKS WHILE YOU SLEEP</p>' +
      '<div class="dh-actions">' + action('subscribe', 'SUBSCRIBE', 'dh-btn--wide dh-btn--solid') + '</div>' +
      '<p class="dh-hero__note">CANCEL ANYTIME</p>' +
    '</div>' +
  '</section>';
}

function routinesMarkup() {
  return section('routines', 'Routines', '',
    '<div class="dh-routine-box">' +
      '<div class="dh-routine__holes" aria-hidden="true"><span></span><span></span><span></span><span></span><span></span></div>' +
      '<div class="dh-routine__list">' +
        '<div class="dh-routine">Built-in automations</div>' +
        '<div class="dh-routine">Night shift<span class="dh-tag dh-tag--daily">DAILY</span></div>' +
      '</div>' +
    '</div>');
}

function businessMarkup(state) {
  const d = state.dashboard || {};
  const updated = '<span id="dh-updated">UPDATED 10M AGO</span>';
  return section('business', 'Business', updated,
    '<p class="dh-kv">ALL-TIME VISITORS: 1</p>' +
    '<p class="dh-kv">REVENUE: $0.00</p>' +
    '<h3 class="dh-subhead">LAST 30 DAYS</h3>' +
    '<p class="dh-note--muted">NO TRAFFIC DETAILS YET</p>' +
    '<p class="dh-note--muted">They show here once your app counts its first visit.</p>' +
    '<div class="dh-actions">' + action('setup-payments', 'SETUP PAYMENTS') +
      action('all-business-capabilities', '···') + '</div>');
}

function websiteMarkup() {
  return section('website', 'Website', '',
    '<p class="dh-handle"><a href="' + esc(companySite()) + '" target="_blank" rel="noopener">' + esc(companySite()) + '</a></p>' +
    '<div class="dh-actions">' + action('my-portfolio', 'MANAGE DOMAIN') +
      action('usage-details', 'VERSIONS') + action('settings', '···') + '</div>');
}

function teamsMarkup() {
  return section('teams', 'Teams', '',
    '<div class="dh-actions">' + action('teams', 'ADD MEMBER') + '</div>');
}

function tasksMarkup() {
  const items = companyCopy().tasks;
  return section('tasks', 'Tasks', '3 ready', items.map(([id, title, body]) =>
    '<div class="dh-card"><button type="button" class="dh-card__title" data-action="' + esc(id) + '">' + esc(title) + '</button>' +
    '<p class="dh-card__body">' + esc(body) + '</p>' +
    '<div class="dh-card__foot"><span class="dh-tag">FEATURE</span><span class="dh-credit">1 CREDIT</span></div></div>'
  ).join('') +
  '<div class="dh-actions dh-actions--center">' + action('see-all-tasks', 'SEE ALL TASKS') + '</div>' +
  '<div class="dh-actions">' + action('new-tasks', 'NEW TASKS') + '</div>');
}

function documentsMarkup() {
  return section('documents', 'Documents', '5 documents',
    '<div class="dh-card dh-card--roadmap"><button type="button" class="dh-card__title" data-action="open-roadmap">Product Roadmap</button>' +
    '<p class="dh-card__body">0 of 7 outcomes completed</p><span class="dh-open-arrow" aria-hidden="true">↗</span></div>' +
    [['open-design-guide', 'Design guide'], ['open-company-profile', companyCopy().profile]].map(([id, name]) =>
      '<div class="dh-doc"><pre class="dh-doc__art" aria-hidden="true">' + esc(DOC_ART) + '</pre>' +
      '<div><button type="button" class="dh-doc__name" data-action="' + esc(id) + '">' + esc(name) + '</button>' +
      '<div class="dh-doc__date">NOV 11</div></div></div>'
    ).join('') +
    '<div class="dh-actions">' + action('view-all-documents', 'VIEW ALL (5)') + '</div>');
}

function twitterMarkup(state) {
  const connected = !!(state.dashboard && state.dashboard.social && state.dashboard.social.x && state.dashboard.social.x.status === 'connected');
  return section('twitter', 'Twitter', connected ? 'Connected · test mode' : '',
    '<p class="dh-handle"><a href="https://x.com" target="_blank" rel="noopener">' + esc(HANDLE) + '</a> &nbsp; ' +
      linkAction('CONNECT X ACCOUNT', '#', 'dh-link--connect') + '</p>' +
    '<div class="dh-tweet-box"><span class="dh-tweet-box__x" aria-hidden="true">×</span>' +
      '<p class="dh-tweet">' + esc(companyCopy().tweet) + '</p>' +
      '<p class="dh-time">19:41 · 11 NOV 2026</p>' +
      '<button type="button" class="dh-tweet-box__copy" data-action="open-tweet" aria-label="Copy tweet link">⧉</button></div>' +
    '<div class="dh-actions">' + action('tweet', 'TWEET') + action('delete-tweet', '', 'dh-btn--icon dh-btn--danger') + '</div>');
}

function genericSocial(id, title, handle, connectLabel, connectAction, detail) {
  return section(id, title, '',
    '<p class="dh-handle"><span>' + esc(handle) + '</span> &nbsp; ' +
      action(connectAction || 'connect-social', connectLabel, 'dh-link dh-link--connect', detail) + '</p>' +
    '<p class="dh-note--muted">NO ' + esc(title.toUpperCase()) + ' ACCOUNT CONNECTED</p>');
}

function emailMarkup() {
  return section('email', 'Email', '1 sent · 0 received',
    '<p class="dh-handle"><span>' + esc(companyAddress()) + '</span> &nbsp; ' +
      linkAction('REFRESH', '#', 'dh-link--connect') + '</p>' +
    '<div class="dh-card dh-card--mail"><button type="button" class="dh-card__title" data-action="open-last-email">' + esc(companyCopy().emailSubject) + '</button>' +
    '<span class="dh-card__date">NOV 11</span>' +
    '<p class="dh-card__body">' + esc(OWNER_EMAIL) + '</p>' +
    '<div class="dh-card__foot"><span class="dh-note--muted">1 SENT · 0 RECEIVED</span>' +
      linkAction('VIEW ALL', '#', 'dh-link--connect') + '</div></div>' +
    '<div class="dh-actions">' + action('cold-outreach', 'COLD OUTREACH') + action('support', 'SUPPORT') + '</div>');
}

function linkedInMarkup() {
  return section('linkedin', 'LinkedIn', '',
    '<p class="dh-handle"><span>LinkedIn</span> &nbsp; ' +
      action('connect-social', 'CONNECT LINKEDIN ACCOUNT', 'dh-link dh-link--connect', 'LinkedIn') + '</p>' +
    '<p class="dh-note--muted">NO LINKEDIN ACCOUNT CONNECTED</p>');
}

function googleBusinessMarkup() {
  return section('google-business', 'Google Business', '',
    '<p class="dh-handle"><span class="dh-gb-mark">G</span><span>Google Business</span>' +
      '<span class="dh-note--muted">Local visibility</span>' +
      action('connect-social', 'CONNECT', 'dh-link dh-link--connect', 'Google Business') + '</p>' +
    '<div class="dh-dashed">Connect a Google Business Profile to see local-search performance.</div>' +
    '<div class="dh-actions">' + action('connect-social', 'ADVISOR', '', 'Google Business advisor') + '</div>');
}

function adsMediaMarkup() {
  return section('meta-ads', 'Meta Ads', 'Not running yet',
    '<p class="dh-note--muted">● Not running yet</p>' +
    '<p class="dh-note">Set a daily budget and Polsia will create and manage your Meta ads.</p>' +
    '<div class="dh-actions">' + action('meta-ads', '▥ META ADS') + '</div>') +
  section('media', 'Media', '',
    '<p class="dh-note--muted">No media yet.</p>' +
    '<div class="dh-actions">' + action('image', '▣ IMAGE') + action('video', '▤ VIDEO') +
      action('all-media-capabilities', '···') + '</div>' +
    '<div class="dh-dashed dh-dashed--cap">' +
      '<button type="button" class="dh-cap-add" data-action="new-capability" aria-label="New capability">+</button>' +
      '<span>NEW CAPABILITY</span></div>');
}

function activityMarkup() {
  return '<section class="dh-section dh-log dh-log--wide"><div class="dh-section__head"><h2>Team activity</h2>' +
    '<span class="dh-section__meta">Local audit log</span></div><div id="dh-activity"></div></section>';
}

/* The right-hand conversation rail from the captured dashboard: a dated
   header, short agent messages and an ask box that posts to the team bus. */
function chatPanelMarkup() {
  return '<aside class="dh-chat" id="dh-chat-panel" aria-label="Team conversation">' +
    '<div class="dh-chat__top">' +
      '<span class="dh-chat__date">WEDNESDAY, NOVEMBER 11</span>' +
      '<button type="button" class="dh-chat__close" data-action="dh-chat-close" aria-label="Close conversation">×</button>' +
    '</div>' +
    '<div class="dh-chat__msgs">' +
      '<div class="dh-chat__msg dh-chat__msg--out">' +
        '<button type="button" class="dh-chat__bubble" data-action="surprise-me">Surprise me</button>' +
        '<time>7:48 PM</time>' +
      '</div>' +
      '<div class="dh-chat__msg dh-chat__msg--in">' +
        '<div class="dh-chat__bubble">Your company is ready! Open your website:<br>' +
          '<a href="' + esc(companySite()) + '" target="_blank" rel="noopener">' + esc(companySite()) + '</a></div>' +
        '<time>7:47 PM</time>' +
      '</div>' +
    '</div>' +
    '<form class="dh-chat__composer" id="dh-chat-form">' +
      '<span class="dh-chat__icons" aria-hidden="true">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M21.4 11.6 12.3 20.7a5 5 0 0 1-7.1-7.1l9.2-9.2a3.3 3.3 0 1 1 4.7 4.7l-9.2 9.2a1.7 1.7 0 0 1-2.4-2.4l8.5-8.5"/></svg>' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4"/></svg>' +
      '</span>' +
      '<label class="sr-only" for="dh-chat-input">Ask Polsia anything</label>' +
      '<input id="dh-chat-input" type="text" placeholder="Ask Polsia anything..." autocomplete="off">' +
      '<button type="submit" class="dh-btn">SEND</button>' +
    '</form>' +
  '</aside>';
}

const MENU = [
  { label: 'My Portfolio', href: '/dashboard/portfolio/' },
  { label: 'New Company', href: '/dashboard/new-company/' },
  { label: 'Credits 0', href: '/dashboard/credits/' },
  { label: 'Top up credits', href: '/dashboard/top-up-credits/' },
  { label: 'Usage details', href: '/dashboard/usage/' },
  { label: 'Upgrade', href: '/dashboard/upgrade/' },
  { label: 'Billing', group: [
    { label: 'Billing overview', href: '/dashboard/billing/' },
    { label: 'Payment test mode', href: '/dashboard/billing/' }
  ] },
  { label: 'Teams', href: '/dashboard/teams/' },
  { label: 'Settings', href: '/dashboard/settings/' },
  { label: 'Personal accounts', href: '/dashboard/personal-account/' },
  { label: 'Help & More', group: [
    { label: 'Help centre', href: '/help/' },
    { label: 'FAQ', href: '/faq/' },
    { label: 'Changelog', href: '/changelog/' },
    { label: 'Download code', href: '/download/' },
    { label: 'About', href: '/about/' }
  ] },
  { label: 'Give Feedback', href: '/dashboard/feedback/' },
  { label: 'Refer & Earn', href: '/dashboard/refer-earn/' },
  { label: 'Logout', act: 'logout' }
];

function menuMarkup() {
  return '<div class="dh-overlay" id="dh-menu" hidden><div class="dh-dialog" role="dialog" aria-modal="true" aria-labelledby="dh-menu-title">' +
    '<div class="dh-dialog__head"><h2 id="dh-menu-title">Account</h2><button type="button" class="dh-dialog__close" data-close aria-label="Close account menu">×</button></div>' +
    '<ul class="dh-menu-list">' + MENU.map((m, i) => {
      if (m.group) {
        return '<li><button type="button" class="dh-menu-group" aria-expanded="false" data-group="' + i + '">' + esc(m.label) + '<span class="dh-caret" aria-hidden="true"></span></button>' +
          '<ul class="dh-sublist" data-sublist="' + i + '" hidden>' + m.group.map(c =>
            '<li><a class="dh-menu-item" href="' + esc(c.href) + '">' + esc(c.label) + '</a></li>').join('') + '</ul></li>';
      }
      if (m.act) return '<li><button type="button" class="dh-menu-item" data-action="' + esc(m.act) + '">' + esc(m.label) + '</button></li>';
      return '<li><a class="dh-menu-item" href="' + esc(m.href) + '">' + esc(m.label) + '</a></li>';
    }).join('') + '</ul>' +
    '<p class="dh-menu__note">Everything here is free and unlocked. No subscription, credits or purchases are needed to finish any task.</p>' +
  '</div></div>';
}

function autoMarkup(state) {
  const s = (state.dashboard && state.dashboard.auto) || { unit: 'days', interval: 1, start: '09:00', email: '', chat: '' };
  return '<div class="dh-overlay" id="dh-auto" hidden><div class="dh-dialog" role="dialog" aria-modal="true" aria-labelledby="dh-auto-title">' +
    '<div class="dh-dialog__head"><h2 id="dh-auto-title">Auto mode</h2><button type="button" class="dh-dialog__close" data-close aria-label="Close auto mode">×</button></div>' +
    '<p class="dh-approval-note">The team can work on its own, but only after you approve it once. That approval is remembered — ordinary rounds never ask again. You can review any time, and reports can be sent to your email or chat.</p>' +
    '<form id="dh-auto-form">' +
      '<div class="dh-grid">' +
        '<div class="dh-field"><label for="dh-auto-unit">Repeat</label><select id="dh-auto-unit">' +
          UNITS.map(([v, l]) => '<option value="' + v + '"' + (s.unit === v ? ' selected' : '') + '>' + l + '</option>').join('') +
        '</select></div>' +
        '<div class="dh-field"><label for="dh-auto-interval">Every</label><input id="dh-auto-interval" type="number" min="1" max="9999" value="' + esc(s.interval || 1) + '"></div>' +
      '</div>' +
      '<div class="dh-field"><label for="dh-auto-start">Start at</label><input id="dh-auto-start" type="time" value="' + esc(s.start || '09:00') + '"></div>' +
      '<div class="dh-countdown" id="dh-countdown">Loading schedule…</div>' +
      '<div class="dh-actions"><button type="submit" class="dh-btn dh-btn--solid">Save schedule</button>' +
        '<button type="button" class="dh-btn" id="dh-authorise">Authorise once &amp; remember</button>' +
        '<button type="button" class="dh-btn" data-action="auto-mode">Turn on / off</button></div>' +
      '<h3>Reports</h3>' +
      '<div class="dh-field"><label for="dh-report-email">Email reports to</label><input id="dh-report-email" type="email" placeholder="you@example.com" value="' + esc(s.email || '') + '"></div>' +
      '<div class="dh-field"><label for="dh-report-chat">Chat webhook (optional, test mode)</label><input id="dh-report-chat" type="url" placeholder="https://…" value="' + esc(s.chat || '') + '"></div>' +
      '<div class="dh-actions"><button type="button" class="dh-btn" id="dh-send-report">Send a test report</button></div>' +
      '<p class="dh-status" id="dh-auto-status" role="status" aria-live="polite"></p>' +
    '</form>' +
  '</div></div>';
}

function shell(state) {
  const col1 = heroMarkup() + routinesMarkup() + businessMarkup(state) + websiteMarkup() + teamsMarkup();
  const col2 = tasksMarkup() + documentsMarkup();
  const col3 = twitterMarkup(state) +
    genericSocial('instagram', 'Instagram', 'Instagram', 'CONNECT INSTAGRAM ACCOUNT', 'connect-social', 'Instagram') +
    emailMarkup() +
    genericSocial('tiktok', 'TikTok', 'TikTok', 'CONNECT TIKTOK ACCOUNT', 'connect-social', 'TikTok') +
    genericSocial('youtube', 'YouTube Shorts', 'YouTube Shorts', 'CONNECT YOUTUBE ACCOUNT', 'connect-social', 'YouTube Shorts') +
    genericSocial('pinterest', 'Pinterest', 'Pinterest', 'CONNECT PINTEREST ACCOUNT', 'connect-social', 'Pinterest') +
    genericSocial('facebook', 'Facebook', 'Facebook', 'CONNECT FACEBOOK PAGE', 'connect-social', 'Facebook');
  const col4 = linkedInMarkup() + googleBusinessMarkup() + adsMediaMarkup();

  return '<div class="dh-terminal" id="dh-terminal">' +
      '<div class="dh-terminal__lines" id="dh-log-lines">' + STARTUP_LOG.slice(-5).map(l => '<div>' + esc(l) + '</div>').join('') + '</div>' +
      '<button type="button" class="dh-terminal__toggle" id="dh-log-toggle" aria-expanded="false" aria-label="Show the full team log">×</button>' +
    '</div>' +
    '<header class="dh-masthead">' +
      '<a class="dh-company" href="/dashboard/">' + esc(companyName()) + '</a>' +
      '<div class="dh-topbar__actions">' +
        '<button type="button" class="polsia-button polsia-button--secondary" data-action="add-credits">+ ADD CREDITS</button>' +
        '<span class="dh-vrule" aria-hidden="true"></span>' +
        '<button type="button" class="dh-icon-btn" data-action="notifications" aria-label="Notifications">' +
          '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.3" aria-hidden="true">' +
          '<path d="M4 6a4 4 0 0 1 8 0c0 4 1.5 5 1.5 5h-11S4 10 4 6Z"/><path d="M7 13h2"/></svg></button>' +
        '<button type="button" class="polsia-button polsia-button--secondary" data-action="edit">↔ EDIT</button>' +
        '<button type="button" class="polsia-button polsia-button--secondary dh-menu-btn" id="dh-menu-btn" aria-haspopup="dialog">MENU ▾</button>' +
      '</div>' +
    '</header>' +
    '<main class="dh-wrap">' +
      '<div class="dh-col dh-col--1">' + col1 + '</div>' +
      '<div class="dh-col dh-col--2">' + col2 + '</div>' +
      '<div class="dh-col dh-col--3">' + col3 + '</div>' +
      '<div class="dh-col dh-col--4">' + col4 + '</div>' +
      chatPanelMarkup() +
      activityMarkup() +
    '</main>' +
    menuMarkup() + autoMarkup(state) +
    '<div class="dh-toast" id="dh-toast" role="status" aria-live="polite" hidden></div>';
}

function toast(text) {
  const el = $('#dh-toast');
  if (!el) return;
  el.textContent = text;
  el.hidden = false;
  clearTimeout(el._t);
  el._t = setTimeout(() => { el.hidden = true; }, 4200);
}

function openDialog(id) {
  const el = $(id);
  if (!el) return;
  el.hidden = false;
  const close = $('[data-close]', el);
  if (close) close.focus();
}
function closeDialogs() {
  $$('.dh-overlay').forEach(el => { el.hidden = true; });
}

function saveAutoForm() {
  const state = readState();
  const unit = $('#dh-auto-unit') ? $('#dh-auto-unit').value : 'days';
  const s = (state.dashboard.auto) || {};
  state.dashboard.auto = {
    unit,
    interval: Math.max(1, Number(($('#dh-auto-interval') || {}).value) || 1),
    start: ($('#dh-auto-start') || {}).value || '09:00',
    email: ($('#dh-report-email') || {}).value || '',
    chat: ($('#dh-report-chat') || {}).value || ''
  };
  writeState(state);
  return state.dashboard.auto;
}

function nextRunText(s) {
  if (!s) return 'No schedule saved.';
  if (s.unit === 'nonstop') return 'Non stop — the next round starts in about 30 seconds.';
  const now = new Date();
  const [h, m] = String(s.start || '09:00').split(':').map(Number);
  let d = new Date(now.getFullYear(), now.getMonth(), now.getDate(), h || 0, m || 0, 0);
  if (d <= now) d = new Date(d.getTime() + UNIT_MS[s.unit] * (s.interval || 1));
  return 'Next round: ' + d.toLocaleString() + ' · every ' + (s.interval || 1) + ' ' + s.unit + '.';
}

function refreshCountdown() {
  const el = $('#dh-countdown');
  if (!el) return;
  const state = readState();
  el.textContent = nextRunText(state.dashboard && state.dashboard.auto);
}

function renderActivity() {
  const box = $('#dh-activity');
  if (!box) return;
  const actions = ((readState().actions) || []).slice(0, 8);
  if (!actions.length) {
    box.innerHTML = '<p class="dh-empty">Nothing yet. Press any button and it will be recorded here with its owner, status and result.</p>';
    return;
  }
  box.innerHTML = actions.map(a => {
    const controls = [];
    if (a.status === 'awaiting-approval') controls.push('<button type="button" data-approve="' + esc(a.id) + '">Approve &amp; remember</button>');
    if (a.status === 'running') controls.push('<button type="button" data-pause="' + esc(a.id) + '">Pause</button>');
    if (a.status === 'paused') controls.push('<button type="button" data-resume="' + esc(a.id) + '">Resume</button>');
    if (a.status === 'failed') controls.push('<button type="button" data-retry="' + esc(a.id) + '">Try again</button>');
    if (a.undo) controls.push('<button type="button" data-undo="' + esc(a.id) + '">Undo</button>');
    return '<div class="dh-log__row"><b>' + esc(a.label) + '</b><span>' + esc(a.owner) + '</span>' +
      '<span class="dh-state">' + esc(a.status) + '</span><span>' + esc(a.started) + '</span>' + controls.join('') + '</div>';
  }).join('');
}

/* The home owns the clicks on the home surfaces. Other dashboard routes keep
   their own generic renderer, so ignore theirs here to avoid double dispatch. */
function isHomeSurface() {
  const s = document.body.dataset.surface || 'overview';
  return s === 'overview' || s === 'pagemurmur-9jsvs1' || s === 'untitled-l1v2k8';
}

function wire() {
  /* The floating team button takes the place of the conversation rail once
     the rail is closed (capture phase so the generic chat handler stands down). */
  document.addEventListener('click', e => {
    if (!document.body.classList.contains('dh-chat-hidden')) return;
    if (!e.target.closest('#pfv1-chat-launch')) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    document.body.classList.remove('dh-chat-hidden');
  }, true);

  document.addEventListener('click', e => {
    if (!isHomeSurface()) return;
    const t = e.target;

    if (t.closest('[data-action="dh-chat-close"]')) {
      document.body.classList.add('dh-chat-hidden');
      return;
    }
    if (t.closest('[data-close]') || t.classList.contains('dh-overlay')) { closeDialogs(); return; }
    if (t.closest('#dh-menu-btn')) { openDialog('#dh-menu'); bus.dispatch('menu'); return; }

    const group = t.closest('[data-group]');
    if (group) {
      const open = group.getAttribute('aria-expanded') === 'true';
      $$('.dh-menu-group').forEach(g => {
        g.setAttribute('aria-expanded', 'false');
        const sub = $('[data-sublist="' + g.dataset.group + '"]');
        if (sub) sub.hidden = true;
      });
      if (!open) {
        group.setAttribute('aria-expanded', 'true');
        const sub = $('[data-sublist="' + group.dataset.group + '"]');
        if (sub) sub.hidden = false;
      }
      return;
    }

    if (t.closest('#dh-log-toggle')) {
      const btn = $('#dh-log-toggle'), lines = $('#dh-log-lines');
      if (!btn || !lines) return;
      const open = btn.getAttribute('aria-expanded') === 'true';
      btn.setAttribute('aria-expanded', String(!open));
      btn.textContent = open ? '+' : '×';
      btn.setAttribute('aria-label', open ? 'Show the full team log' : 'Close the full team log');
      lines.innerHTML = (open ? STARTUP_LOG.slice(-5) : STARTUP_LOG).map(l => '<div>' + esc(l) + '</div>').join('');
      lines.classList.toggle('is-open', !open);
      return;
    }

    if (t.closest('[data-action="dh-auto-open"]')) { openDialog('#dh-auto'); refreshCountdown(); return; }

    if (t.closest('#dh-authorise')) {
      const s = saveAutoForm();
      const rec = bus.dispatch('auto-mode', { detail: 'One-time authorisation for ' + s.unit + ' schedule' });
      if (rec && rec.status === 'awaiting-approval') {
        bus.approve(rec.id);
        $('#dh-auto-status').textContent = 'Approved and remembered. Ordinary rounds will not ask again.';
        toast('Authorisation saved — the team will keep working on its own.');
      } else {
        $('#dh-auto-status').textContent = 'Authorisation is already remembered on this device.';
      }
      refreshCountdown();
      return;
    }

    if (t.closest('#dh-send-report')) {
      saveAutoForm();
      const s = readState().dashboard.auto;
      const rec = bus.dispatch('send-report', { detail: JSON.stringify({ email: s.email || 'not set', chat: s.chat || 'not set', mode: 'test' }) });
      $('#dh-auto-status').textContent = rec && rec.status === 'awaiting-approval'
        ? 'Approve this report once in Team activity — then it is remembered.'
        : 'Test report queued for ' + (s.email || 'your local inbox') + '. Nothing is sent without your approval.';
      renderActivity();
      return;
    }

    const approve = t.closest('[data-approve]');
    if (approve) { bus.approve(approve.dataset.approve); toast('Approved — remembered for this action.'); return; }
    const pause = t.closest('[data-pause]');
    if (pause) { bus.pause(pause.dataset.pause); return; }
    const resume = t.closest('[data-resume]');
    if (resume) { bus.resume(resume.dataset.resume); return; }
    const retry = t.closest('[data-retry]');
    if (retry) { bus.retry(retry.dataset.retry); toast('Retrying with an alternate approach.'); return; }
    const undo = t.closest('[data-undo]');
    if (undo) { bus.undo(undo.dataset.undo); toast('Local change reversed.'); return; }

    const btn = t.closest('[data-action]');
    if (!btn) return;
    const id = btn.dataset.action;
    if (id === 'dh-auto-open') return;
    const rec = bus.dispatch(id, btn.dataset.detail ? { detail: btn.dataset.detail } : {});
    if (id === 'subscribe') { if (rec) toast(rec.label + ' → opening your team'); setTimeout(() => { location.href = '/studio/'; }, 350); return; }
    if (!rec) return;
    if (id === 'subscribe') toast('Everything is already unlocked — there is nothing to subscribe to.');
    else if (id === 'add-credits') toast('Credits are unlimited — there is nothing to add or buy.');
    else if (rec.status === 'awaiting-approval') toast('Needs your approval once — approve it in Team activity. It will be remembered.');
    else if (rec.status === 'running') toast(rec.label + ' → ' + rec.owner + ' is working');
    else if (rec.status === 'done') toast(rec.label + ' → done');
    else if (btn.dataset.detail) toast(rec.label + ' → ' + btn.dataset.detail + ' (test mode). No feature is gated.');
    renderActivity();
  });

  document.addEventListener('submit', e => {
    if (e.target.closest('#dh-auto-form')) {
      e.preventDefault();
      const s = saveAutoForm();
      $('#dh-auto-status').textContent = 'Schedule saved: ' + nextRunText(s);
      refreshCountdown();
      toast('Auto mode schedule saved locally.');
      return;
    }
    if (e.target.closest('#dh-chat-form')) {
      e.preventDefault();
      const input = $('#dh-chat-input');
      const text = input ? input.value.trim() : '';
      if (!text) return;
      const bubble = document.createElement('div');
      bubble.className = 'dh-chat__msg dh-chat__msg--out';
      const body = document.createElement('div');
      body.className = 'dh-chat__bubble';
      body.textContent = text;
      const time = document.createElement('time');
      time.textContent = new Date().toLocaleTimeString([], { hour: 'numeric', minute: '2-digit' });
      bubble.appendChild(body);
      bubble.appendChild(time);
      const msgs = $('.dh-chat__msgs');
      if (msgs) { msgs.appendChild(bubble); msgs.scrollTop = msgs.scrollHeight; }
      input.value = '';
      bus.dispatch('ask-team', { detail: text });
      toast('Your question was handed to the team. Nothing is sent outside this device without your approval.');
      renderActivity();
    }
  });

  document.addEventListener('keydown', e => {
    if (e.key === 'Escape') closeDialogs();
  });
}

export function initDashboardHome(root) {
  const host = root || $('#dash-home-app, #dash-app');
  if (!host || typeof document === 'undefined') return false;
  if (host.dataset.homeReady === '1') return true; // avoid double init from dashboard.js
  host.dataset.homeReady = '1';
  document.body.classList.add('dashboard-home');
  const state = readState();
  bus.reconcile();
  host.innerHTML = shell(state);
  renderActivity();
  refreshCountdown();
  wire();
  bus.setUpdateHandler(renderActivity);
  subscribe(renderActivity);
  setInterval(refreshCountdown, 1000);
  let updatedMinutes = 10;
  setInterval(() => {
    updatedMinutes += 1;
    const el = $('#dh-updated');
    if (el) el.textContent = 'UPDATED ' + updatedMinutes + 'M AGO';
  }, 60000);
  postMessage('human', 'atlas', 'event', 'Opened dashboard home', 'event');
  return true;
}

/* The company dashboard routes load this module directly (they do not go
   through dashboard.js), so the home must start itself. The data flag above
   makes this safe when dashboard.js also calls initDashboardHome(). */
if (typeof document !== 'undefined' && document.readyState !== 'loading') {
  const host = document.getElementById('dash-app');
  if (host && document.body.classList.contains('dashboard-page')) initDashboardHome(host);
} else if (typeof document !== 'undefined') {
  document.addEventListener('DOMContentLoaded', () => {
    const host = document.getElementById('dash-app');
    if (host && document.body.classList.contains('dashboard-page')) initDashboardHome(host);
  });
}

