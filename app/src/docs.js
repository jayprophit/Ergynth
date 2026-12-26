// Polsia Free v1 — document pages.
// Text is kept in public/docs-data.js; this file only renders it into the
// same landmark structure as the captured pages.

import { bus } from './actions.js';

const LANGS = [
  ['', ''], ['auto', 'Automatic'], ['en', 'English'], ['fr', 'Français'],
  ['it', 'Italiano'], ['nl', 'Nederlands'], ['es', 'Español'], ['de', 'Deutsch'],
  ['pt', 'Português (Portugal)'], ['pt-BR', 'Português (Brasil)'], ['pl', 'Polski'],
  ['tr', 'Türkçe'], ['id', 'Bahasa Indonesia'], ['ro', 'Română'], ['cs', 'Čeština'],
  ['sv', 'Svenska'], ['da', 'Dansk'], ['fi', 'Suomi'], ['nb', 'Norsk bokmål'],
  ['zh-Hans', '简体中文'], ['zh-Hant', '繁體中文'], ['ja', '日本語'], ['ko', '한국어'],
  ['hi', 'हिन्दी'], ['bn', 'বাংলা'], ['vi', 'Tiếng Việt'], ['th', 'ไทย'],
  ['ru', 'Русский'], ['uk', 'Українська'], ['el', 'Ελληνικά'], ['hu', 'Magyar']
];

/* ---------- Public language selector: the visible control gets real options.
   The closed button, its size and its label are untouched — the menu is only
   created when the person opens it, so captured pages look identical. ---------- */
function closeLangMenu(root, trigger) {
  const menu = root && root.querySelector('.polsia-lang-menu');
  if (menu) menu.remove();
  if (trigger) {
    trigger.setAttribute('aria-expanded', 'false');
    trigger.dataset.state = 'closed';
  }
}

function wireLanguageSelector(nav) {
  const trigger = nav && nav.querySelector('.public-language-selector__trigger');
  const select = nav && nav.querySelector('.polsia-searchable-select__native');
  if (!trigger || !select || trigger.dataset.wired) return;
  trigger.dataset.wired = '1';

  let saved = '';
  try { saved = localStorage.getItem('pfv1_lang') || ''; } catch { /* private mode */ }
  if (saved && Array.from(select.options).some(o => o.value === saved)) {
    select.value = saved;
    const chosen = select.options[select.selectedIndex];
    if (chosen && chosen.textContent.trim()) trigger.querySelector('span').textContent = chosen.textContent.trim();
  }

  trigger.addEventListener('click', (e) => {
    e.stopPropagation();
    if (nav.querySelector('.polsia-lang-menu')) { closeLangMenu(nav, trigger); return; }

    const menu = document.createElement('div');
    menu.className = 'polsia-lang-menu';
    menu.setAttribute('role', 'dialog');
    menu.setAttribute('aria-label', 'Choose a language');

    const search = document.createElement('input');
    search.type = 'search';
    search.className = 'polsia-lang-menu__search';
    search.placeholder = 'Search languages';
    search.setAttribute('aria-label', 'Search languages');

    const list = document.createElement('div');
    list.className = 'polsia-lang-menu__list';
    Array.from(select.options).forEach(option => {
      const label = option.textContent.trim() || 'Automatic';
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'polsia-lang-menu__item' + (option.value === select.value ? ' is-current' : '');
      b.textContent = label;
      b.addEventListener('click', () => {
        select.value = option.value;
        trigger.querySelector('span').textContent = label;
        try { localStorage.setItem('pfv1_lang', option.value); } catch { /* private mode */ }
        closeLangMenu(nav, trigger);
        trigger.focus();
      });
      list.appendChild(b);
    });

    search.addEventListener('input', () => {
      const q = search.value.toLowerCase();
      Array.from(list.children).forEach(b => { b.hidden = !b.textContent.toLowerCase().includes(q); });
    });

    menu.appendChild(search);
    menu.appendChild(list);
    trigger.parentElement.appendChild(menu);
    trigger.setAttribute('aria-expanded', 'true');
    trigger.dataset.state = 'open';
    search.focus();
  });

  document.addEventListener('click', (e) => {
    if (!e.target.closest('.public-language-selector')) closeLangMenu(nav, trigger);
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') closeLangMenu(nav, trigger);
  });
}

export function renderDocNav(nav) {
  if (!nav) return;
  nav.innerHTML = `
    <div class="polsia-nav__brand"><a href="/" aria-label="Polsia Free v1 home"><img src="/brand.svg" alt="Polsia Free v1"></a></div>
    <div class="polsia-nav__actions">
      <span class="public-language-selector">
        <button type="button" aria-expanded="false" aria-haspopup="dialog" aria-label="Language" class="polsia-select__trigger public-language-selector__trigger" data-compact="true" data-state="closed" role="combobox">
          <span>Automatic</span>
          <span aria-hidden="true" class="polsia-select__icon"><svg width="10" height="10" viewBox="0 0 10 10" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="square" aria-hidden="true"><path d="M2 3.5 L5 6.5 L8 3.5"></path></svg></span>
        </button>
        <select class="polsia-searchable-select__native" aria-label="Language" name="">
          ${LANGS.map(([v, t]) => `<option value="${v}">${t}</option>`).join('')}
        </select>
      </span>
      <a class="polsia-button polsia-button--secondary" href="/new">Get Started</a>
    </div>`;
}

const safe = (html) => String(html || ''); // content is trusted local data

function renderBlock(b) {
  const cls = b.c ? ` class="${b.c}"` : '';
  if (b.t === 'h2' || b.t === 'h3' || b.t === 'h1') {
    return `<${b.t}${cls}>${safe(b.h)}</${b.t}>`;
  }
  if (b.t === 'ul' || b.t === 'ol') {
    return `<${b.t}${cls}>${(b.items || []).map(i => `<li>${safe(i)}</li>`).join('')}</${b.t}>`;
  }
  if (b.t === 'hr') return `<hr${cls}>`;
  if (b.t === 'button') return `<button type="button"${cls}>${safe(b.h)}</button>`;
  return `<${b.t}${cls}>${safe(b.h)}</${b.t}>`;
}

function localise(html) {
  // The legal entity name stays verbatim in policies; the product name is
  // carried by the brand, page titles and the workspace instead.
  return String(html || '')
    .replace(/href="https:\/\/polsia\.com\//g, 'href="/')
    .replace(/polsia@polsia\.com/g, 'support@polsia.com');
}

/* ---------- Our own document-page form -----------------------------------
   The captured pages have an empty `forms` array, so nothing here is copied
   from the original. This is a deliberately small, useful addition designed
   from the captured tokens: mono 11px labels, Editorial 20px heading, a
   480px column, 24/20/12/8 spacing and 2px radii. It is test mode only and
   goes through the shared actions bus so it is recorded in the team channel.
   ----------------------------------------------------------------------- */
function stayInLoopMarkup() {
  return `
    <section class="stay-loop" aria-labelledby="stay-loop-title">
      <p class="stay-loop__eyebrow">Stay in the loop</p>
      <h2 class="stay-loop__title" id="stay-loop-title">Short notes, once a month.</h2>
      <form class="stay-loop__form" novalidate>
        <label class="stay-loop__label" for="stay-loop-email">Your email address</label>
        <div class="stay-loop__row">
          <input class="stay-loop__input" id="stay-loop-email" name="email" type="email"
                 inputmode="email" autocomplete="email" placeholder="you@example.com"
                 aria-describedby="stay-loop-note stay-loop-status" required>
          <button class="stay-loop__submit" type="submit">Notify me →</button>
        </div>
        <p class="stay-loop__status" id="stay-loop-status" role="status" aria-live="polite"></p>
        <p class="stay-loop__note" id="stay-loop-note">Test mode: your address stays in this browser. Nothing is sent until you allow it once. No feature is paid.</p>
      </form>
    </section>`;
}

function wireStayInLoop(root) {
  const form = root && root.querySelector('.stay-loop__form');
  if (!form || form.dataset.wired) return;
  form.dataset.wired = '1';
  const input = form.querySelector('.stay-loop__input');
  const status = form.querySelector('.stay-loop__status');
  const button = form.querySelector('.stay-loop__submit');

  const say = (text, kind = '') => {
    status.textContent = text;
    status.dataset.kind = kind;
  };
  const valid = (v) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(v) && input.checkValidity();

  form.addEventListener('submit', (e) => {
    e.preventDefault();
    const value = (input.value || '').trim();
    if (!value) { say('Enter your email address.', 'error'); input.focus(); return; }
    if (!valid(value)) { say('That email address doesn’t look right.', 'error'); input.focus(); return; }

    button.disabled = true;
    const record = bus.dispatch('stay-in-loop', { detail: value, page: document.body.dataset.page || 'doc' });
    const approve = form.querySelector('.stay-loop__approve');
    if (approve) approve.remove();

    if (record && record.status === 'awaiting-approval') {
      say('Recorded locally. One approval is needed before anything can be sent.', 'approval');
      const gate = document.createElement('button');
      gate.type = 'button';
      gate.className = 'stay-loop__approve';
      gate.textContent = 'Allow once & save →';
      gate.addEventListener('click', () => {
        bus.approve(record.id);
        gate.remove();
        input.value = '';
        say('Saved in test mode — no email was sent. Authorisation remembered.', 'success');
        button.disabled = false;
      });
      form.appendChild(gate);
      button.disabled = false;
      return;
    }

    input.value = '';
    say('Saved in test mode — no email was sent.', 'success');
    button.disabled = false;
  });

  input.addEventListener('input', () => {
    if (status.dataset.kind === 'error') say('');
  });
}

function renderMarketing(el, page) {
  const data = window.PFV1_DOCS && window.PFV1_DOCS[page];
  if (!data) return;
  el.innerHTML = `
    <div class="marketing-page-inner">
      <a class="marketing-back" href="/">← Back to Home</a>
      <h1>${localise(data.title)}</h1>
      <p class="marketing-meta">${localise(data.meta)}</p>
      <div class="marketing-content">
        ${data.blocks.map(b => renderBlock({ ...b, h: localise(b.h), items: (b.items || []).map(localise) })).join('\n')}
      </div>
    </div>`;
}

function renderAboutBlock(b) {
  if (b.t === 'button' && b.c === 'about-tx__speaker-btn') {
    return `<button type="button" class="about-tx__speaker-btn" aria-pressed="false" aria-label="Play the soundtrack"><pre class="about-tx__speaker" aria-hidden="true">${safe(b.h)}</pre></button>`;
  }
  return renderBlock({ ...b, h: localise(b.h) });
}

function renderAbout(el) {
  const data = window.PFV1_DOCS && window.PFV1_DOCS.about;
  if (!data) return;
  const holes = Array.from({ length: 24 }, () => '<span class="about-tx__hole"></span>').join('');
  el.innerHTML = `
    <div class="about-tx__sheet">
      <div class="about-tx__margin" aria-hidden="true">${holes}</div>
      <div class="about-tx__page">
        <header class="about-tx__header">
          <h1 class="about-tx__header-left">About Polsia</h1>
          <div class="about-tx__header-right"><a href="/about">@bencera</a><span>November 9, 2025</span></div>
        </header>
        <div class="about-tx__content">
          ${data.blocks.map(b => renderAboutBlock(b).replace(/<a href="https:\/\/x\.com\/bencera">Ben<\/a>/, '<a href="/about">Ben</a>')).join('\n')}
        </div>
        <footer class="about-tx__footer">
          <div class="about-tx__rule"></div>
          <div class="about-tx__footer-row"><a class="about-tx__back" href="/">← Back to Home</a></div>
        </footer>
      </div>
    </div>`;
}

/* ---------- About page soundtrack button: a real, asset-free toggle.
   A short built-in chime plays through the Web Audio API; nothing is
   downloaded and the control keeps its original look. ---------- */
let speakerCtx = null;
function wireSpeaker() {
  const btn = document.querySelector('.about-tx__speaker-btn');
  if (!btn || btn.dataset.wired) return;
  btn.dataset.wired = '1';
  let stopTimer = null;
  btn.addEventListener('click', () => {
    if (btn.getAttribute('aria-pressed') === 'true') {
      btn.setAttribute('aria-pressed', 'false');
      btn.classList.remove('is-playing');
      btn.setAttribute('aria-label', 'Play the soundtrack');
      if (stopTimer) { clearTimeout(stopTimer); stopTimer = null; }
      if (speakerCtx) { try { speakerCtx.close(); } catch { /* already closed */ } speakerCtx = null; }
      return;
    }
    btn.setAttribute('aria-pressed', 'true');
    btn.classList.add('is-playing');
    btn.setAttribute('aria-label', 'Stop the soundtrack');
    try {
      const Ctx = window.AudioContext || window.webkitAudioContext;
      if (Ctx) {
        speakerCtx = new Ctx();
        [261.63, 329.63, 392.0].forEach((freq, i) => {
          const at = speakerCtx.currentTime + i * 0.18;
          const osc = speakerCtx.createOscillator();
          const gain = speakerCtx.createGain();
          osc.type = 'sine';
          osc.frequency.value = freq;
          gain.gain.setValueAtTime(0.0001, at);
          gain.gain.exponentialRampToValueAtTime(0.045, at + 0.03);
          gain.gain.exponentialRampToValueAtTime(0.0001, at + 0.5);
          osc.connect(gain).connect(speakerCtx.destination);
          osc.start(at);
          osc.stop(at + 0.55);
        });
      }
    } catch { /* sound is a bonus; the visual toggle still works */ }
    stopTimer = setTimeout(() => {
      btn.setAttribute('aria-pressed', 'false');
      btn.classList.remove('is-playing');
      btn.setAttribute('aria-label', 'Play the soundtrack');
      if (speakerCtx) { try { speakerCtx.close(); } catch { /* already closed */ } speakerCtx = null; }
      stopTimer = null;
    }, 1300);
  });
}

export function initDocs() {
  const el = document.getElementById('doc-content') || document.querySelector('.marketing-page') || document.querySelector('.about-tx');
  if (!el) return;
  const page = document.body.dataset.page;
  const nav = document.querySelector('.polsia-nav');
  renderDocNav(nav);
  wireLanguageSelector(nav);
  if (page === 'about') { renderAbout(el); wireSpeaker(); }
  if (page === 'privacy') renderMarketing(el, 'privacy');
  if (page === 'terms') renderMarketing(el, 'terms');
  wireStayInLoop(el);
}
