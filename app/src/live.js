/* Polsia Free v1 — public, read-only live activity feed.
   Renders local bus records; never exposes credentials or private endpoints. */
import './styles.css';
import './nav.js';
import './bridge-client.js';
import { readState } from './actions.js';
import './mechanisms.js';

const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c =>
  ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

function render() {
  const box = $('#live-feed');
  if (!box) return;
  const state = readState();
  const actions = (state.actions || []).slice(0, 40);
  const messages = (state.messages || []).slice(-12).reverse();
  if (!actions.length && !messages.length) {
    box.innerHTML = '<p>No activity yet. Run a task in the workspace and it will appear here.</p>';
    return;
  }
  box.innerHTML =
    '<h2>Recent actions</h2><ul>' + actions.map(a =>
      '<li><b>' + esc(a.label || a.id) + '</b> — ' + esc(a.owner || 'team') +
      ' · ' + esc(a.status || '') + ' · ' + esc(a.started || '') + '</li>').join('') + '</ul>' +
    '<h2>Team channel</h2><ul>' + messages.map(m =>
      '<li>[' + esc(m.language || 'prose') + '] ' + esc(m.from) + ' → ' + esc(m.to) +
      ': ' + esc(String(m.body || '').slice(0, 160)) + '</li>').join('') + '</ul>';
}

render();
setInterval(render, 5000);
