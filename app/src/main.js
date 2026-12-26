import './base.js'; // deployment base path (GitHub Pages project site)
import './styles.css';
import './bridge-client.js'; // optional real-connection bridge
import './nav.js'; // section 5i — burger + cascading menus on every page
import { sitePath } from './base.js';
import { initDocs } from './docs.js';
import { initStudio } from './studio.js';
import './chat.js'; // section 5h — floating team chat on every page
import { initGaps } from './gaps.js'; // closing the last gaps in the team brief
import { initOnboarding } from './onboarding.js'; // Polsia company provisioning flow
import './models.js'; // open-weight model + cloud runtime registry
import './solo.js'; // solo business runner: one prompt, all capabilities
import './mechanisms.js'; // REA'd mechanisms from competing business builders
import './treasury.js'; // treasury/trading: paper by default, human gate for live
import './finance.js'; // finance taxonomy + deterministic guardrails, no guarantees
import './capital.js'; // allocation rules and institutional-method reference, no manipulation
import './marketplaces.js'; // commerce + learning platform registries, metadata only
import './fintech.js'; // CeFi/DeFi/CeDeFi reference, no KYC or custody
import './contracts.js'; // smart-contract reference, no deploy/sign/keys
import './operations.js'; // solo business operations: products, delivery, quality, governance
import './security.js'; // defensive security, anti-tampering, quantum readiness
import './governance.js'; // AI governance, privacy, compliance reference
import './agent-platforms.js'; // agent platform landscape reference, no integration
import './connectors.js'; // user-chosen optional connectors, no secrets in browser
import './data-ownership.js'; // client-owned data + portability, GDPR-aligned
import './competitive-intel.js'; // distilled competitor research + benchmarks, no integration
import './contract-intel.js'; // local procurement-opportunity pipeline, source-linked, human-gated
import './web.js'; // optional public-page reader via the local bridge, no credentials
import './cloud-fabric.js'; // £0-first provider guardrails, no network or credentials
import './ai-human.js'; // local AI-human controller, free browser stack, human-gated
import './rea-targets.js'; // REA scope for the five named AI platforms, reference-only

const CONSENT_KEY = 'pfv1_consent';
const $ = (s, r = document) => r.querySelector(s);

/* ---------- Consent banner ---------- */
function chosen() {
  try { return JSON.parse(localStorage.getItem(CONSENT_KEY) || 'null'); } catch { return null; }
}
function applyConsent(value) {
  localStorage.setItem(CONSENT_KEY, JSON.stringify(value));
  const banner = $('.consent-banner');
  if (banner) banner.hidden = true;
}
function initConsent() {
  const banner = $('.consent-banner');
  if (!banner) return;
  if (!chosen()) banner.hidden = false;
  banner.addEventListener('click', e => {
    const b = e.target.closest('[data-consent]');
    if (!b) return;
    const kind = b.dataset.consent;
    if (kind === 'customize') {
      const actions = $('.consent-banner__actions', banner);
      actions.innerHTML = `
        <div class="consent-options">
          <label><input type="checkbox" checked disabled> Essential (always on)</label>
          <label><input type="checkbox" data-opt="analytics"> Analytics</label>
          <label><input type="checkbox" data-opt="recording"> Session recording</label>
          <label><input type="checkbox" data-opt="advertising"> Advertising measurement</label>
        </div>
        <button type="button" class="polsia-button polsia-button--secondary" data-consent="save">SAVE CHOICES</button>`;
      banner.style.height = 'auto';
      return;
    }
    if (kind === 'save') {
      const opts = {};
      banner.querySelectorAll('[data-opt]').forEach(i => { opts[i.dataset.opt] = i.checked; });
      applyConsent({ essential: true, ...opts, decidedAt: new Date().toISOString() });
      return;
    }
    applyConsent({ essential: true, analytics: kind === 'accept', recording: kind === 'accept', advertising: kind === 'accept', decidedAt: new Date().toISOString() });
  });
  document.addEventListener('click', e => {
    if (e.target.closest('[data-cookie-settings]')) banner.hidden = false;
  });
}

/* ---------- Login / sign-in flow ---------- */
function initEntry() {
  const form = $('.login-form');
  if (form) form.addEventListener('submit', e => {
    e.preventDefault();
    const email = $('#email')?.value.trim();
    if (!email || !$('#email').checkValidity()) { $('#email')?.focus(); return; }
    localStorage.setItem('pfv1_email', email);
    localStorage.setItem('pfv1_provider', 'email');
    window.location.href = sitePath('/studio/');
  });

  /* Expand/collapse the extra sign-in providers. */
  const more = $('[data-login-more]');
  if (more) more.addEventListener('click', () => {
    const panel = document.getElementById(more.getAttribute('aria-controls'));
    if (!panel) return;
    const open = more.getAttribute('aria-expanded') === 'true';
    more.setAttribute('aria-expanded', open ? 'false' : 'true');
    panel.hidden = open;
    $('.login-more__sign', more).textContent = open ? '+' : '−';
  });

  document.addEventListener('click', e => {
    const gate = e.target.closest('[data-gate]');
    if (gate) {
      localStorage.setItem('pfv1_provider', gate.dataset.gate || 'google');
      window.location.href = sitePath('/studio/');
      return;
    }
  });
}

/* ---------- Document pages ---------- */
initConsent();
initEntry();
initDocs();
initStudio();
initGaps();
initOnboarding();

