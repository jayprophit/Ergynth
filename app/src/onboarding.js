/* Polsia Free v1 - onboarding / company provisioning.
   The captured site does not jump straight to the studio: "Create a new
   company" and "Grow my company" first ask what the business is, then run a
   visible provisioning sequence, then land on the authenticated dashboard.
   Nothing is pre-named PageMurmur - that was only the captured example. */

import { sitePath } from './base.js';
import { PROVISION_LOG } from './provision-log.js';
import { BUSINESS_TYPES, createCompany, companyName } from './companies.js';

const $ = (s, r = document) => r.querySelector(s);
const KEY = 'pfv1_onboarding';
const DONE = sitePath('/dashboard/');

function esc(s) {
  return String(s == null ? '' : s).replace(/[&<>"']/g, c =>
    ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

function record(mode) {
  try {
    localStorage.setItem(KEY, JSON.stringify({
      mode, email: localStorage.getItem('pfv1_email') || '',
      startedAt: new Date().toISOString()
    }));
  } catch { /* storage may be unavailable */ }
}

function progressEl(terminal) {
  let p = $('#pfv1-provision-progress', terminal);
  if (!p) {
    p = document.createElement('div');
    p.id = 'pfv1-provision-progress';
    p.className = 'onboarding-progress';
    p.setAttribute('role', 'status');
    p.setAttribute('aria-live', 'polite');
    terminal.appendChild(p);
  }
  return p;
}

function formMarkup(mode) {
  return '<form class="onboarding-company" id="pfv1-company-form">' +
    '<p class="onboarding-company__lead">' + (mode === 'grow'
      ? 'Tell us about the business you already have.'
      : 'What are you building? Pick a type and give it a name.') + '</p>' +
    '<label class="onboarding-company__label" for="pfv1-co-name">Business name</label>' +
    '<input id="pfv1-co-name" name="name" type="text" maxlength="80" required placeholder="e.g. Northwind Goods" autocomplete="organization">' +
    '<label class="onboarding-company__label" for="pfv1-co-type">Type of business</label>' +
    '<select id="pfv1-co-type" name="type">' + BUSINESS_TYPES.map(t =>
      '<option value="' + esc(t.id) + '">' + esc(t.name) + ' — ' + esc(t.description) + '</option>').join('') + '</select>' +
    '<label class="onboarding-company__label" for="pfv1-co-email">Email for reports (optional)</label>' +
    '<input id="pfv1-co-email" name="email" type="email" placeholder="you@example.com">' +
    '<button type="submit" class="polsia-button polsia-button--terminal polsia-button--full">Create my company</button>' +
    '<p class="onboarding-company__note">Nothing is bought. No feature is gated. You can change this later.</p>' +
  '</form>';
}

function showForm(mode, content) {
  if (!content) return false;
  content.innerHTML = formMarkup(mode);
  const input = $('#pfv1-co-name', content);
  if (input) input.focus();
  return true;
}

function finish(terminal) {
  try {
    const r = JSON.parse(localStorage.getItem(KEY) || '{}');
    r.completedAt = new Date().toISOString();
    localStorage.setItem(KEY, JSON.stringify(r));
  } catch { /* ignore */ }
  const p = progressEl(terminal);
  p.textContent = companyName() + ' is ready. Opening your dashboard…';
  p.classList.add('is-done');
  setTimeout(() => { window.location.href = DONE; }, 700);
}

function run(mode, terminal) {
  const lines = $('#pfv1-provision-lines') || terminal;
  const progress = progressEl(terminal);
  const reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  const delay = reduced ? 12 : 170;

  document.body.classList.add('is-provisioning');
  const content = $('.onboarding-content');
  const foot = $('.onboarding-footer');
  if (content) content.hidden = true;
  if (foot) foot.hidden = true;

  lines.innerHTML = '';
  terminal.classList.add('is-provisioning');
  /* Only now, once the person has started provisioning, replace the five
     captured terminal lines with the build log. Leaving them visible on the
     initial page keeps the measured /new screen identical to the original. */
  Array.from(terminal.children).forEach(c => {
    if (c !== lines && c !== progress && !c.classList.contains('onboarding-progress')) c.hidden = true;
  });

  let i = 0;
  function step() {
    if (i >= PROVISION_LOG.length) { finish(terminal); return; }
    const row = document.createElement('div');
    row.textContent = '> ' + PROVISION_LOG[i];
    lines.appendChild(row);
    terminal.scrollTop = terminal.scrollHeight;
    progress.textContent = 'Setting up ' + companyName() + ' · ' + (i + 1) + ' of ' + PROVISION_LOG.length + ' · ' + mode;
    i += 1;
    setTimeout(step, delay);
  }
  step();

  const skip = () => { if (i < PROVISION_LOG.length) { i = PROVISION_LOG.length; finish(terminal); } };
  progress.addEventListener('click', skip);
  document.addEventListener('keydown', function onKey(e) {
    if (e.key === 'Escape') { document.removeEventListener('keydown', onKey); skip(); }
  });
}

export function initOnboarding() {
  if (document.body.dataset.page !== 'new') return false;
  const terminal = $('.onboarding-terminal');
  if (!terminal) return false;

  const stream = document.createElement('div');
  stream.id = 'pfv1-provision-lines';
  terminal.appendChild(stream);

  let mode = 'new';
  document.addEventListener('click', e => {
    const btn = e.target.closest('[data-start]');
    if (!btn) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    mode = btn.dataset.start === 'grow' ? 'grow' : 'new';
    record(mode);
    showForm(mode, $('.onboarding-content'));
  }, true);

  document.addEventListener('submit', e => {
    if (!e.target.closest('#pfv1-company-form')) return;
    e.preventDefault();
    const form = e.target;
    const name = (form.querySelector('#pfv1-co-name') || {}).value || '';
    const type = (form.querySelector('#pfv1-co-type') || {}).value || 'saas';
    const email = (form.querySelector('#pfv1-co-email') || {}).value || '';
    if (!createCompany({ name, type, mode, email })) return;
    run(mode, terminal);
  });

  return true;
}
