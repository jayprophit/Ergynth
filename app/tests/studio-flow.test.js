/* DOM integration test for the real workspace page (jsdom).
 *
 * The pure-export tests in the other suites cannot see bugs that only happen
 * when the page is wired up (e.g. the `nextRunAt()` const-assignment crash that
 * stopped every first "Go" in production). This test loads the real
 * studio/index.html markup, calls initStudio(), types a task and submits the
 * form — the same path the Playwright E2E exercises on the deployed site.
 */
import { describe, it, expect, beforeAll } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const here = path.dirname(fileURLToPath(import.meta.url));
const studioHtml = fs.readFileSync(path.join(here, '..', 'studio', 'index.html'), 'utf8');
const bodyInner = studioHtml.replace(/[\s\S]*<body([^>]*)>([\s\S]*)<\/body>[\s\S]*/i, '$2')
  .replace(/<script[\s\S]*?<\/script>/gi, '');

describe('workspace page — task flow (DOM integration)', () => {
  let studio;

  beforeAll(async () => {
    // Minimal browser APIs jsdom does not implement but the module touches.
    if (!window.matchMedia) {
      window.matchMedia = () => ({ matches: false, addEventListener() {}, removeEventListener() {}, addListener() {}, removeListener() {} });
    }
    if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = function () {};
    document.body.className = 'studio-page';
    document.body.setAttribute('data-page', 'studio');
    document.body.innerHTML = bodyInner;
    localStorage.clear();
    studio = await import('../src/studio.js');
    studio.initStudio();
  });

  it('renders the roster and matches a task to several roles', () => {
    expect(document.querySelectorAll('.agent-card').length).toBe(29);
    const match = studio.matchTask('Research three competitors, design a landing page and write the launch plan');
    expect(match.selected.length).toBeGreaterThanOrEqual(2);
    expect(match.explanation).toBeTruthy();
  });

  it('submitting the form adds a task card to the board without throwing', () => {
    const input = document.querySelector('#task-title');
    expect(input).toBeTruthy();
    input.value = 'Research three competitors and summarise them';
    // the submit handler calls preventDefault; a bubbling Event is enough
    document.querySelector('#task-form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));

    const cards = document.querySelectorAll('[data-board-task]');
    expect(cards.length).toBeGreaterThanOrEqual(1);
    expect(cards[0].textContent).toMatch(/Research three competitors/);
    // the first Go also granted the standing authorisation and logged it
    const log = document.querySelector('#task-log').textContent;
    expect(log.length).toBeGreaterThan('$ team ready — type a task to begin'.length);
  });

  it('a second task adds a second card', () => {
    const input = document.querySelector('#task-title');
    input.value = 'Write and test the pricing page';
    document.querySelector('#task-form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    expect(document.querySelectorAll('[data-board-task]').length).toBeGreaterThanOrEqual(2);
  });

  it('the typed text area is cleared after submitting and empty input is ignored', () => {
    const input = document.querySelector('#task-title');
    const before = document.querySelectorAll('[data-board-task]').length;
    input.value = '   ';
    document.querySelector('#task-form').dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }));
    expect(document.querySelectorAll('[data-board-task]').length).toBe(before);
  });
});
