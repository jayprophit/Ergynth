import './nav.css';

/* Polsia Free v1 - shared navigation.
   A burger control and cascading groups are injected into every page's top
   nav. The burger is visible at every width (it sits in the empty space after
   the logo, so no captured layout moves). Groups expand one at a time and some
   groups have a second level of children, giving a true cascading menu. The
   menu responds to click, Enter/Space, arrow keys, outside click and Escape.
   All state is announced to screen readers. */

const GROUPS = [
  {
    id: 'business', label: 'Business capabilities', items: [
      ['Plan a project', '/studio/#panel-work', [
        ['Define the brief', '/studio/#panel-work'],
        ['Break into tasks', '/studio/#panel-work'],
        ['Assign agents', '/studio/#panel-teams']
      ]],
      ['Research a market', '/studio/#panel-work', [
        ['Competitor scan', '/studio/#panel-work'],
        ['Customer interviews', '/studio/#panel-work'],
        ['Market report', '/studio/#panel-reports']
      ]],
      ['Build a product', '/studio/#panel-work'],
      ['Test & QA', '/studio/#panel-work'],
      ['Automate a workflow', '/studio/#panel-work'],
      ['Hire & people', '/studio/#panel-account'],
      ['Finance & receipts', '/studio/#panel-payments']
    ]
  },
  {
    id: 'media', label: 'Media capabilities', items: [
      ['Image & design', '/studio/#panel-capabilities'],
      ['Audio & music', '/studio/#panel-capabilities'],
      ['Video', '/studio/#panel-capabilities'],
      ['OCR & documents', '/studio/#panel-capabilities'],
      ['Charts & diagrams', '/studio/#panel-capabilities']
    ]
  },
  {
    id: 'billing', label: 'Billing', items: [
      ['Usage details', '/studio/#panel-account'],
      ['Credits (unlimited)', '/studio/#panel-account'],
      ['Top up credits (not needed)', '/studio/#panel-account'],
      ['Payment test mode', '/studio/#panel-payments']
    ]
  },
  {
    id: 'help', label: 'Help & More', items: [
      ['About', '/about'], ['Changelog', '/changelog'], ['Privacy', '/privacy'],
      ['Terms', '/terms'], ['Acceptable use', '/acceptable-use'], ['Tools', '/tools/'],
      ['Support', 'mailto:support@polsia.com']
    ]
  },
  {
    id: 'notifications', label: 'Notifications', items: [
      ['Reports & retrospectives', '/studio/#panel-reports'],
      ['Handoff cards', '/studio/#panel-gate'],
      ['Activity log', '/studio/#panel-work'],
      ['Team channel', '/studio/#panel-work']
    ]
  }
];

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

/* Render one level of the cascade. An item with children becomes a button
   that toggles its own nested list; a leaf becomes a normal link. */
function renderItems(items, depth) {
  return items.map(([label, href, children]) => {
    const id = `pfv1-sub-${depth}-${label.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
    if (children && children.length) {
      return `<li class="pfv1-nav-group">
        <button type="button" class="pfv1-nav-group__btn" aria-expanded="false" aria-controls="${id}">
          <span>${label}</span><span class="pfv1-nav-group__sign" aria-hidden="true">+</span>
        </button>
        <ul class="pfv1-nav-sub" id="${id}" hidden>${renderItems(children, depth + 1)}</ul>
      </li>`;
    }
    return `<li><a href="${href}">${label}</a></li>`;
  }).join('');
}

function buildDrawer() {
  const groups = GROUPS.map(g => `
    <li class="pfv1-nav-group">
      <button type="button" class="pfv1-nav-group__btn" aria-expanded="false" aria-controls="pfv1-grp-${g.id}">
        <span>${g.label}</span><span class="pfv1-nav-group__sign" aria-hidden="true">+</span>
      </button>
      <ul class="pfv1-nav-sub" id="pfv1-grp-${g.id}" hidden>${renderItems(g.items, 1)}</ul>
    </li>`).join('');
  return `
    <div class="pfv1-nav-burger">
      <button class="pfv1-nav-toggle" type="button" aria-expanded="false" aria-controls="pfv1-nav-drawer" aria-label="Open menu">
        <span></span><span></span><span></span>
      </button>
      <div class="pfv1-nav-drawer" id="pfv1-nav-drawer" hidden>
        <p class="pfv1-nav-drawer__eyebrow">YOUR WORKSPACE</p>
        <ul class="pfv1-nav-groups">${groups}</ul>
        <p class="pfv1-nav-live" aria-live="polite"></p>
      </div>
    </div>`;
}

function initNav() {
  const nav = $('.polsia-nav');
  if (!nav || $('.pfv1-nav-burger', nav)) return;
  nav.insertAdjacentHTML('beforeend', buildDrawer());

  const toggle = $('.pfv1-nav-toggle', nav);
  const drawer = $('#pfv1-nav-drawer');
  const live = $('.pfv1-nav-live', drawer);
  const topLevel = Array.from($$('.pfv1-nav-groups > .pfv1-nav-group > .pfv1-nav-group__btn', drawer));

  const say = text => { if (live) live.textContent = text; };

  /* Collapse all groups in a subtree (used when the whole drawer closes). */
  function closeWithin(root) {
    $$('.pfv1-nav-group__btn', root).forEach(btn => {
      btn.setAttribute('aria-expanded', 'false');
      const sub = document.getElementById(btn.getAttribute('aria-controls'));
      if (sub) sub.hidden = true;
    });
  }

  /* Collapse only the sibling branches at the clicked button's own level, so
     opening a child never collapses the parent that contains it. */
  function closeSiblings(btn) {
    const li = btn.closest('li');
    const ul = li && li.parentElement;
    if (!ul) return;
    Array.from(ul.children).forEach(sibling => {
      if (sibling === li) return;
      $$('.pfv1-nav-group__btn', sibling).forEach(other => {
        other.setAttribute('aria-expanded', 'false');
        const sub = document.getElementById(other.getAttribute('aria-controls'));
        if (sub) sub.hidden = true;
      });
    });
  }

  function closeAll(focusToggle) {
    closeWithin(drawer);
    drawer.hidden = true;
    toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-label', 'Open menu');
    if (focusToggle) toggle.focus();
    say('Menu closed');
  }

  function openDrawer() {
    drawer.hidden = false;
    toggle.setAttribute('aria-expanded', 'true');
    toggle.setAttribute('aria-label', 'Close menu');
    say('Menu opened');
  }

  function toggleGroup(btn) {
    const sub = document.getElementById(btn.getAttribute('aria-controls'));
    const open = btn.getAttribute('aria-expanded') === 'true';
    /* Only one branch per level stays open at a time. */
    closeSiblings(btn);
    if (open) {
      btn.setAttribute('aria-expanded', 'false');
      if (sub) sub.hidden = true;
      say(btn.textContent.trim() + ' collapsed');
    } else {
      btn.setAttribute('aria-expanded', 'true');
      if (sub) sub.hidden = false;
      say(btn.textContent.trim() + ' expanded');
    }
  }

  toggle.addEventListener('click', () => {
    if (drawer.hidden) { openDrawer(); if (topLevel[0]) topLevel[0].focus(); }
    else closeAll(true);
  });

  /* Event delegation covers every level of the cascade. */
  drawer.addEventListener('click', e => {
    const btn = e.target.closest('.pfv1-nav-group__btn');
    if (btn) { e.preventDefault(); toggleGroup(btn); return; }
    if (e.target.closest('a')) closeAll(false);
  });

  drawer.addEventListener('keydown', e => {
    const btn = e.target.closest('.pfv1-nav-group__btn');
    if (!btn) {
      if (e.key === 'Escape') { e.preventDefault(); closeAll(true); }
      return;
    }
    const siblings = $$('.pfv1-nav-group__btn', btn.parentElement.parentElement)
      .filter(b => b.parentElement === btn.parentElement);
    const index = siblings.indexOf(btn);
    const next = e.key === 'ArrowDown' ? (index + 1) % siblings.length
      : e.key === 'ArrowUp' ? (index - 1 + siblings.length) % siblings.length : -1;
    if (next >= 0) { e.preventDefault(); siblings[next].focus(); return; }
    if (e.key === 'ArrowRight') {
      e.preventDefault();
      if (btn.getAttribute('aria-expanded') !== 'true') toggleGroup(btn);
      const sub = document.getElementById(btn.getAttribute('aria-controls'));
      const first = sub && sub.querySelector('a, .pfv1-nav-group__btn');
      if (first) first.focus();
    }
    if (e.key === 'ArrowLeft' && btn.getAttribute('aria-expanded') === 'true') {
      e.preventDefault(); toggleGroup(btn);
    }
    if (e.key === 'Escape') { e.preventDefault(); closeAll(true); }
  });

  document.addEventListener('click', e => {
    if (!drawer.hidden && !e.target.closest('.pfv1-nav-burger')) closeAll(false);
  });
  window.addEventListener('resize', () => { if (!drawer.hidden && window.innerWidth < 320) closeAll(false); });
}

initNav();

/* Deep links from the menu to workspace panels. */
function activateHashPanel() {
  const m = /^#panel-([a-z-]+)$/.exec(location.hash || '');
  if (!m) return;
  const tab = document.querySelector('.studio-tab[data-tab="' + m[1] + '"]');
  if (tab) tab.click();
}
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', activateHashPanel);
} else {
  activateHashPanel();
}
window.addEventListener('hashchange', activateHashPanel);
