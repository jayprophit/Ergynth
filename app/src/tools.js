/* Polsia Free v1 - section 5n tools.
   Browser automation intents, reusable pagination and local-first analytics.
   Everything is local; no tracking, no cloud keys, no feature gates. */
import './styles.css';
import './bridge-client.js'; // optional real-connection bridge
import './tools.css';
import './nav.js';
import './chat.js';

const KEY = 'pfv1_tools_v1';
const $ = (s, r = document) => r.querySelector(s);
const esc = v => String(v == null ? '' : v).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

const blankState = () => ({ log: [], pageSize: 10, searchCache: {}, pages: {}, files: [], snippets: [], customTools: [] });
function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    if (!raw || typeof raw !== 'object') return blankState();
    const b = blankState();
    return {
      ...b, ...raw,
      log: Array.isArray(raw.log) ? raw.log : [],
      searchCache: raw.searchCache && typeof raw.searchCache === 'object' ? raw.searchCache : {},
      pages: raw.pages && typeof raw.pages === 'object' ? raw.pages : {},
      files: Array.isArray(raw.files) ? raw.files : [],
      snippets: Array.isArray(raw.snippets) ? raw.snippets : [],
      customTools: Array.isArray(raw.customTools) ? raw.customTools : []
    };
  }
  catch { return blankState(); }
}
function save(s) { localStorage.setItem(KEY, JSON.stringify(s)); }
const state = load();

/* ---------- 1. BROWSER_AUTOMATION registry ---------- */
export const BROWSER_AUTOMATION = [
  { id: 'navigate', label: 'Navigate', description: 'Open a URL in the connected real browser.' },
  { id: 'snapshot', label: 'Snapshot', description: 'Read the page structure with refs.' },
  { id: 'click', label: 'Click', description: 'Click an element by ref or selector.' },
  { id: 'fill', label: 'Fill', description: 'Type trusted text into a field.' },
  { id: 'screenshot', label: 'Screenshot', description: 'Capture the page image.' },
  { id: 'extract', label: 'Extract', description: 'Read visible text from the page.' },
  { id: 'wait', label: 'Wait', description: 'Wait for text or a navigation.' },
  { id: 'walkthrough', label: 'Record walkthrough', description: 'Record a click/type flow step by step.' }
];

function dispatchBrowserAction(id, input) {
  const entry = { id: 'BA' + Date.now(), tool: id, input, at: new Date().toISOString(), status: 'queued' };
  state.log.unshift(entry);
  save(state);
  // The app is a static browser page, so it cannot drive an external browser
  // itself. Emit a signed intent for the `browse` MCP bridge to pick up.
  window.dispatchEvent(new CustomEvent('pfv1:browser-action', { detail: entry }));
  // Reflect the bridge state honestly.
  entry.status = typeof window.__pfv1BrowseBridge === 'function' ? 'bridged' : 'intent-logged (bridge not connected)';
  state.log[0] = entry;
  save(state);
  render();
  return entry;
}

/* ---------- 2. PAGINATOR ---------- */
export function createPaginator({ items, pageSize = 10, renderItem, mount, onPage }) {
  let page = 1;
  const pages = () => Math.max(1, Math.ceil(items.length / pageSize));
  function go(next) {
    page = Math.min(pages(), Math.max(1, next));
    if (location.hash.startsWith('#page=')) history.replaceState(null, '', '#page=' + page);
    draw();
    if (onPage) onPage(page);
  }
  function draw() {
    const start = (page - 1) * pageSize;
    const slice = items.slice(start, start + pageSize);
    mount.innerHTML = slice.map(renderItem).join('');
    const bar = document.createElement('div');
    bar.className = 'tools-pager';
    bar.setAttribute('role', 'navigation');
    bar.setAttribute('aria-label', 'Pagination');
    bar.innerHTML =
      '<button type="button" data-pg="first" aria-label="First page">«</button>' +
      '<button type="button" data-pg="prev" aria-label="Previous page">‹</button>' +
      '<span aria-live="polite">Page ' + page + ' of ' + pages() + '</span>' +
      '<button type="button" data-pg="next" aria-label="Next page">›</button>' +
      '<button type="button" data-pg="last" aria-label="Last page">»</button>';
    bar.addEventListener('click', e => {
      const b = e.target.closest('button[data-pg]');
      if (!b) return;
      go({ first: 1, prev: page - 1, next: page + 1, last: pages() }[b.dataset.pg]);
    });
    bar.addEventListener('keydown', e => {
      if (e.key === 'ArrowRight') go(page + 1);
      if (e.key === 'ArrowLeft') go(page - 1);
    });
    mount.after(bar);
  }
  const hash = Number((location.hash.match(/page=(\d+)/) || [])[1]);
  if (hash) page = Math.min(pages(), hash);
  draw();
  return { go, get page() { return page; } };
}

/* ---------- 3. DATA_ANALYTICS ---------- */
function collectAnalytics() {
  const buckets = {};
  let bytes = 0;
  for (let i = 0; i < localStorage.length; i++) {
    const k = localStorage.key(i);
    let size = 0;
    try { size = (localStorage.getItem(k) || '').length; } catch { }
    bytes += size;
    const name = k.split('_')[0] || 'other';
    buckets[name] = (buckets[name] || 0) + 1;
  }
  return { buckets, bytes, keys: localStorage.length, toolCalls: state.log.length };
}

function svgBars(buckets) {
  const entries = Object.entries(buckets).sort((a, b) => b[1] - a[1]).slice(0, 8);
  const max = Math.max(1, ...entries.map(e => e[1]));
  const bars = entries.map((e, i) =>
    '<rect x="' + (12 + i * 76) + '" y="' + (110 - e[1] / max * 80) + '" width="52" height="' + (e[1] / max * 80) + '" fill="#000"/>' +
    '<text x="' + (38 + i * 76) + '" y="128" text-anchor="middle" font-size="10" font-family="monospace">' + esc(e[0].slice(0, 9)) + '</text>' +
    '<text x="' + (38 + i * 76) + '" y="' + (104 - e[1] / max * 80) + '" text-anchor="middle" font-size="10" font-family="monospace">' + e[1] + '</text>'
  ).join('');
  return '<svg viewBox="0 0 640 140" width="100%" role="img" aria-label="Local data buckets"><line x1="8" y1="110" x2="632" y2="110" stroke="#888"/>' + bars + '</svg>';
}

function exportCsv() {
  const a = collectAnalytics();
  const rows = [['bucket', 'count'], ...Object.entries(a.buckets)];
  const csv = rows.map(r => r.map(v => '"' + String(v).replace(/"/g, '""') + '"').join(',')).join('\n');
  const url = URL.createObjectURL(new Blob([csv], { type: 'text/csv' }));
  const link = document.createElement('a');
  link.href = url; link.download = 'polsia-local-analytics.csv'; link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

/* ---------- 4. OBSIDIAN / SECOND BRAIN ---------- */
export const OBSIDIAN = {
  repoVault: 'obsidian-vault/',
  projectNote: 'obsidian-vault/Projects/polsia-free-v1.md',
  mirror: 'C:\\Users\\jpowe\\Documents\\ObsidianVault',
  database: 'projects/polsia-free-v1/knowledge.db'
};

function obsidianNote() {
  const a = collectAnalytics();
  const today = new Date().toISOString().slice(0, 10);
  const lines = [
    '---',
    'type: project',
    'date: ' + today,
    'project: "polsia free v1"',
    'source: "app/tools.js"',
    'database: projects/polsia-free-v1/knowledge.db',
    '---',
    '',
    '# Polsia Free v1 — build tracker',
    '',
    '## Local state',
    '- Local keys: ' + a.keys,
    '- Stored characters: ' + a.bytes,
    '- Logged tool actions: ' + a.toolCalls,
    '',
    '## Data buckets',
    ...Object.entries(a.buckets).map(([k, v]) => '- ' + k + ': ' + v),
    '',
    '## Recent browser actions',
    ...state.log.slice(0, 20).map(l => '- ' + l.at + ' — ' + l.tool + ' — ' + l.status),
    '',
    '## Tracking',
    '- Project database: ' + OBSIDIAN.database,
    '- Repo vault: ' + OBSIDIAN.repoVault,
    '- Mirror: ' + OBSIDIAN.mirror
  ];
  return lines.join('\n');
}

function exportObsidian() {
  const md = obsidianNote();
  const url = URL.createObjectURL(new Blob([md], { type: 'text/markdown' }));
  const link = document.createElement('a');
  link.href = url;
  link.download = 'polsia-free-v1.md';
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  return md;
}

/* ---------- 5. Generic tool registry (new tools without editing the UI) ---------- */
export const TOOL_REGISTRY = [
  ...BROWSER_AUTOMATION.map(t => ({ ...t, category: 'browser', source: 'BROWSER_AUTOMATION' })),
  { id: 'search', name: 'Web search with source cache', category: 'research', description: 'Free public sources, results cached locally.', source: 'SEARCH_SOURCES' },
  { id: 'fetch-url', name: 'Public URL fetch', category: 'research', description: 'Read an https page into local state; handoff when blocked.', source: 'tools.js' },
  { id: 'file-import', name: 'File import', category: 'files', description: 'Read text files in the browser; nothing is uploaded.', source: 'tools.js' },
  { id: 'file-export', name: 'File / note export', category: 'files', description: 'Download your files, excerpts and snippets as JSON.', source: 'tools.js' },
  { id: 'snippets', name: 'Saved snippets', category: 'files', description: 'Keep and copy short pieces of text locally.', source: 'tools.js' },
  { id: 'ocr-handoff', name: 'OCR / document reading', category: 'documents', description: 'Local OCR handoff for images and PDFs.', source: 'FREE_SERVICES' },
  { id: 'paginator', name: 'Accessible pagination', category: 'ui', description: 'Shared first/prev/next/last component for every list.', source: 'createPaginator' },
  { id: 'analytics', name: 'Local data analytics', category: 'data', description: 'Counts, charts and CSV export from local state.', source: 'collectAnalytics' },
  { id: 'obsidian', name: 'Second-brain note export', category: 'files', description: 'Download a Markdown build note.', source: 'OBSIDIAN' }
];
export function allTools() { return TOOL_REGISTRY.concat(state.customTools); }
function registerTool(name, description) {
  const clean = String(name || '').trim();
  if (!clean) return { ok: false, output: 'Give the tool a name first.' };
  const id = 'custom-' + clean.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') + '-' + Date.now().toString(36).slice(-3);
  state.customTools.push({ id, name: clean, description: String(description || '').trim() || 'Your own tool', category: 'custom', addedByUser: true });
  state.log.unshift({ id: 'TR' + Date.now(), tool: 'tool-register', input: clean, at: new Date().toISOString(), status: 'registered' });
  save(state);
  return { ok: true, output: 'Tool "' + clean + '" registered locally.' };
}

/* ---------- 6. Web search with free sources and a local cache ---------- */
const stripTags = v => String(v || '').replace(/<[^>]*>/g, ' ').replace(/&amp;/g, '&').replace(/&#39;/g, "'").replace(/\s+/g, ' ').trim();
export const SEARCH_SOURCES = [
  {
    id: 'wikipedia', name: 'Wikipedia',
    url: q => 'https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&origin=*&srsearch=' + encodeURIComponent(q),
    parse: j => ((j.query || {}).search || []).slice(0, 8).map(r => ({ title: r.title, url: 'https://en.wikipedia.org/wiki/' + encodeURIComponent(String(r.title).replace(/ /g, '_')), snippet: stripTags(r.snippet) }))
  },
  {
    id: 'hn', name: 'Hacker News',
    url: q => 'https://hn.algolia.com/api/v1/search?tags=story&query=' + encodeURIComponent(q),
    parse: j => (j.hits || []).slice(0, 8).map(h => ({ title: h.title || h.story_title || '(story)', url: h.url || 'https://news.ycombinator.com/item?id=' + h.objectID, snippet: stripTags(h.story_text || '') }))
  },
  {
    id: 'github', name: 'GitHub repositories',
    url: q => 'https://api.github.com/search/repositories?per_page=8&q=' + encodeURIComponent(q),
    parse: j => (j.items || []).map(r => ({ title: r.full_name, url: r.html_url, snippet: stripTags(r.description || '') + ' · ' + (r.stargazers_count || 0) + ' stars' }))
  }
];
function record(tool, input, status) {
  const entry = { id: 'UT' + Date.now().toString(36).toUpperCase(), tool, input, status, at: new Date().toISOString() };
  state.log.unshift(entry);
  state.log = state.log.slice(0, 200);
  save(state);
  return entry;
}
export async function searchWeb(query, sourceId) {
  const q = String(query || '').trim();
  const source = SEARCH_SOURCES.find(s => s.id === sourceId) || SEARCH_SOURCES[0];
  if (!q) return { ok: false, output: 'Type a search question first.' };
  const key = source.id + ':' + q.toLowerCase();
  if (state.searchCache[key]) {
    record('search', q, 'cached');
    return { ok: true, cached: true, source: source.name, results: state.searchCache[key] };
  }
  const ctrl = typeof AbortController === 'function' ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), 8000) : null;
  try {
    const res = await fetch(source.url(q), ctrl ? { signal: ctrl.signal } : {});
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const json = await res.json();
    const results = source.parse(json);
    state.searchCache[key] = results;
    record('search', q, 'fetched from ' + source.name);
    return { ok: true, cached: false, source: source.name, results };
  } catch (e) {
    record('search', q, 'offline — handoff');
    return {
      ok: false, source: source.name, handoff: true,
      output: 'No live answer from ' + source.name + ' in this browser (' + (e && e.name === 'AbortError' ? 'timed out' : 'network blocked') + '). Open ' + source.name + ' in your own browser, copy the useful lines into the chat, and the team will record the source. Nothing is bought or bypassed.'
    };
  } finally { if (timer) clearTimeout(timer); }
}
export function cachedSearches() { return Object.keys(state.searchCache); }

/* ---------- 7. Public URL fetch (https only, local cache, honest handoff) ---------- */
export async function fetchPublicUrl(raw) {
  const url = String(raw || '').trim();
  if (!/^https:\/\//i.test(url)) return { ok: false, output: 'Only public https:// addresses can be read here.' };
  let host = '';
  try { host = new URL(url).hostname.toLowerCase(); } catch { return { ok: false, output: 'That address is not valid.' }; }
  if (/^(localhost|127\.|10\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.)/.test(host)) {
    return { ok: false, output: 'Private addresses are not read from this page. Use your own browser or the local bridge instead.' };
  }
  if (state.pages[url]) { record('fetch-url', url, 'cached'); return { ok: true, cached: true, ...state.pages[url] }; }
  try {
    const res = await fetch(url, { redirect: 'follow' });
    if (!res.ok) throw new Error('HTTP ' + res.status);
    const html = (await res.text()).slice(0, 40000);
    const title = stripTags((html.match(/<title[^>]*>([\s\S]*?)<\/title>/i) || [])[1] || '').slice(0, 140) || host;
    const entry = { url, title, snippet: stripTags(html).slice(0, 900), at: new Date().toISOString() };
    state.pages[url] = entry;
    record('fetch-url', url, 'fetched');
    return { ok: true, cached: false, ...entry };
  } catch {
    record('fetch-url', url, 'blocked — handoff');
    return { ok: false, handoff: true, output: 'This browser could not read ' + host + ' (the site may block cross-origin reads). Open it in your own browser, copy the text you need into the chat, or connect the local bridge. No login or bot protection is bypassed.' };
  }
}

/* ---------- 8. Local files, snippets and OCR handoff ---------- */
const TEXT_FILE = /\.(txt|md|markdown|json|csv|html?|js|ts|css|ya?ml|xml|svg|log)$/i;
export async function importFiles(list) {
  const added = [];
  for (const file of Array.from(list || [])) {
    if (!file || file.size > 2 * 1024 * 1024) {
      added.push({ id: 'F' + Date.now(), name: file ? file.name : 'unknown', size: file ? file.size : 0, kind: 'handoff', excerpt: 'File too large for local preview. Keep it on your machine and paste the part you want the team to use.', at: new Date().toISOString() });
      continue;
    }
    const readable = TEXT_FILE.test(file.name) || /^text\//.test(file.type || '') || /json/.test(file.type || '');
    if (readable) {
      try {
        const text = (await file.text()).slice(0, 1200);
        added.push({ id: 'F' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), name: file.name, type: file.type, size: file.size, kind: 'text', excerpt: text, at: new Date().toISOString() });
      } catch {
        added.push({ id: 'F' + Date.now(), name: file.name, size: file.size, kind: 'handoff', excerpt: 'This browser could not read the file. Open it locally and paste the text instead.', at: new Date().toISOString() });
      }
    } else {
      added.push({ id: 'F' + Date.now().toString(36) + Math.random().toString(36).slice(2, 5), name: file.name, type: file.type, size: file.size, kind: 'handoff', excerpt: 'Local OCR handoff: ' + file.name + ' is not a text file. This browser keeps it on your device; run local OCR (Tesseract, pypdf or Pillow) or paste the text you want the team to use.', at: new Date().toISOString() });
    }
  }
  state.files = added.concat(state.files).slice(0, 30);
  record('file-import', added.map(f => f.name).join(', '), 'read locally');
  save(state);
  return added;
}
export function addSnippet(title, text) {
  const t = String(title || '').trim() || 'Untitled snippet';
  const body = String(text || '').trim();
  if (!body) return { ok: false, output: 'Write something to save first.' };
  state.snippets.unshift({ id: 'S' + Date.now().toString(36).toUpperCase(), title: t, text: body.slice(0, 4000), at: new Date().toISOString() });
  state.snippets = state.snippets.slice(0, 50);
  record('snippets', t, 'saved locally');
  save(state);
  return { ok: true, output: 'Snippet saved in this browser.' };
}
export function exportNotes() {
  const payload = { app: 'polsia free v1', exportedAt: new Date().toISOString(), files: state.files, snippets: state.snippets, searches: state.searchCache, pages: state.pages };
  const url = URL.createObjectURL(new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' }));
  const a = document.createElement('a');
  a.href = url; a.download = 'polsia-free-v1-notes.json'; document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  record('file-export', 'notes JSON', 'downloaded');
  return payload;
}
export function restoreNotes(text) {
  try {
    const data = JSON.parse(String(text || ''));
    if (!data || !Array.isArray(data.files) && !Array.isArray(data.snippets)) throw new Error('shape');
    state.files = Array.isArray(data.files) ? data.files.slice(0, 30) : state.files;
    state.snippets = Array.isArray(data.snippets) ? data.snippets.slice(0, 50) : state.snippets;
    if (data.searches && typeof data.searches === 'object') state.searchCache = data.searches;
    if (data.pages && typeof data.pages === 'object') state.pages = data.pages;
    save(state);
    record('file-import', 'notes JSON', 'restored');
    return { ok: true, output: 'Notes restored locally.' };
  } catch { return { ok: false, output: 'That file is not a Polsia Free v1 notes export.' }; }
}
export function ocrHandoff(name) {
  const card = {
    need: 'Text from ' + (name || 'a scanned document or image'),
    why: 'Reading pixels in this static browser would need a hosted OCR key; the brief requires a free, local route.',
    steps: ['Keep the file on your own machine.', 'Run local OCR (Tesseract, pypdf or Pillow) or open it in your own app.', 'Copy the recognised text into the chat; the team records it as a source.'],
    field: 'Pasted text', fallback: 'Describe the document in prose and the team will work from that.'
  };
  record('ocr-handoff', name || 'document', 'handoff card');
  return card;
}

/* ---------- Mount ---------- */
function filesMarkup() {
  return state.files.length
    ? '<ul class="tools-list">' + state.files.map(f =>
      '<li><strong>' + esc(f.name) + '</strong> <span class="tools-note">' + esc(f.kind) + ' · ' + esc(String(f.size || 0)) + ' bytes</span>' +
      '<div class="tools-note">' + esc(String(f.excerpt || '').slice(0, 320)) + '</div></li>').join('') + '</ul>'
    : '<p class="tools-note">No files added yet. Text files are read here; other files get a local OCR handoff.</p>';
}
function snippetsMarkup() {
  return state.snippets.length
    ? '<ul class="tools-list">' + state.snippets.map(s =>
      '<li><strong>' + esc(s.title) + '</strong> <span class="tools-note">' + esc(s.at) + '</span>' +
      '<div class="tools-note">' + esc(String(s.text).slice(0, 280)) + '</div>' +
      '<div class="tools-grid tools-grid--tight"><button type="button" class="polsia-button polsia-button--secondary" data-snippet-copy="' + esc(s.id) + '">Copy</button>' +
      '<button type="button" class="polsia-button polsia-button--secondary" data-snippet-del="' + esc(s.id) + '">Remove</button></div></li>').join('') + '</ul>'
    : '<p class="tools-note">No saved snippets yet.</p>';
}
function toolsMarkup() {
  return '<div class="tools-scroll"><table class="tools-table"><thead><tr><th>Tool</th><th>Category</th><th>What it does</th><th>Source</th></tr></thead><tbody>' +
    allTools().map(t => '<tr><td>' + esc(t.name || t.label) + '</td><td>' + esc(t.category || 'tool') + '</td><td>' + esc(t.description || '') + '</td><td>' + esc(t.source || 'local') + '</td></tr>').join('') +
    '</tbody></table></div>';
}

function render() {
  const root = $('#tools-root');
  if (!root) return;
  const a = collectAnalytics();
  root.innerHTML = `
    <h2>Browser automation</h2>
    <p class="marketing-meta">Actions are intents sent through the shared bus. A real browser bridge is required to execute them; the app never bypasses logins or bot protections.</p>
    <div class="tools-grid">${BROWSER_AUTOMATION.map(t =>
      `<button type="button" class="polsia-button polsia-button--secondary" data-ba="${t.id}" title="${esc(t.description)}">${esc(t.label)}</button>`
    ).join('')}</div>
    <h2>Web search — free sources, cached locally</h2>
    <p class="marketing-meta">Public Wikipedia, Hacker News and GitHub sources need no key. A result is cached in this browser; if a source is unreachable you get a handoff card, never a purchase.</p>
    <div class="tools-form"><label>Question<input type="search" id="tools-search-q" aria-label="Search question" placeholder="e.g. free OCR libraries"></label>
      <label>Source<select id="tools-search-source" aria-label="Search source">${SEARCH_SOURCES.map(s => '<option value="' + esc(s.id) + '">' + esc(s.name) + '</option>').join('')}</select></label>
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-search-run">Search</button></div>
    <div id="tools-search-results" aria-live="polite"></div>
    <h2>Open a public URL</h2>
    <p class="marketing-meta">Reads an https page into local state when the browser allows it. Private addresses are refused, and blocked reads produce a handoff card.</p>
    <div class="tools-form"><label>Address<input type="url" id="tools-url" aria-label="Public https address" placeholder="https://example.org/article"></label>
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-url-run">Fetch</button></div>
    <div id="tools-url-result" aria-live="polite"></div>
    <h2>Local files — nothing is uploaded</h2>
    <p class="marketing-meta">Text files are read in this browser and only a short excerpt is kept locally. Other files get a local OCR handoff instead of a silent failure.</p>
    <div class="tools-form"><label>Add files<input type="file" id="tools-files" multiple aria-label="Add local files"></label></div>
    <div id="tools-files-list">${filesMarkup()}</div>
    <div class="tools-grid tools-grid--tight">
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-files-export">Export notes (.json)</button>
      <label class="tools-file-label">Restore notes<input type="file" id="tools-restore" accept=".json,application/json" aria-label="Restore notes JSON"></label>
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-ocr-help">OCR handoff</button>
    </div>
    <div id="tools-handoff" aria-live="polite"></div>
    <h2>Saved snippets</h2>
    <div class="tools-form"><label>Title<input type="text" id="tools-snippet-title" aria-label="Snippet title" placeholder="Short name"></label>
      <label>Text<textarea id="tools-snippet-text" rows="2" aria-label="Snippet text" placeholder="Paste the lines you want to keep"></textarea></label>
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-snippet-save">Save snippet</button></div>
    <div id="tools-snippets-list">${snippetsMarkup()}</div>
    <h2>Tool registry</h2>
    <p class="marketing-meta">Every tool has a free local route and a source. Add your own tool here without editing the page; no key or secret is stored.</p>
    <div class="tools-form"><label>Name<input type="text" id="tools-tool-name" aria-label="Tool name" placeholder="Your tool"></label>
      <label>What it does<input type="text" id="tools-tool-desc" aria-label="Tool description" placeholder="Short description"></label>
      <button type="button" class="polsia-button polsia-button--secondary" id="tools-tool-add">Register tool</button></div>
    <div id="tools-registry">${toolsMarkup()}</div>
    <h2>Pagination</h2>
    <p class="marketing-meta">Every list uses the same accessible paginator. This demo shows the component over the browser actions.</p>
    <div id="tools-page"></div>
    <h2>Local analytics</h2>
    <p class="marketing-meta">Computed in your browser from local state. No cookies, no cloud analytics.</p>
    <p>Local keys: <strong>${a.keys}</strong> · stored characters: <strong>${a.bytes}</strong> · logged tool actions: <strong>${a.toolCalls}</strong></p>
    ${svgBars(a.buckets)}
    <button type="button" class="polsia-button polsia-button--secondary" id="tools-export">Export CSV</button>
    <h2>Obsidian / second brain</h2>
    <p class="marketing-meta">This project has its own database and note. Export the note into the vault to keep the build tracked across machines.</p>
    <p>Note: <strong>${esc(OBSIDIAN.projectNote)}</strong></p>
    <p>Database: <strong>${esc(OBSIDIAN.database)}</strong></p>
    <button type="button" class="polsia-button polsia-button--secondary" id="tools-obsidian">Export Obsidian note</button>
    <h2>Action log</h2>
    <ul class="tools-log">${state.log.slice(0, 12).map(l =>
      `<li><strong>${esc(l.tool)}</strong> — ${esc(l.status)} <small>${esc(l.at)}</small></li>`
    ).join('') || '<li>No actions yet.</li>'}</ul>`;

  root.querySelectorAll('[data-ba]').forEach(b => b.addEventListener('click', () => {
    dispatchBrowserAction(b.dataset.ba, { url: location.href });
  }));
  $('#tools-export').addEventListener('click', exportCsv);
  $('#tools-obsidian').addEventListener('click', exportObsidian);
  createPaginator({
    items: BROWSER_AUTOMATION,
    pageSize: state.pageSize,
    renderItem: t => `<div class="tools-row"><strong>${esc(t.label)}</strong> — ${esc(t.description)}</div>`,
    mount: $('#tools-page')
  });
  wireSupportingTools(root);
}

function showHandoff(title, card, host) {
  if (!host) return;
  host.innerHTML = '<div class="tools-handoff"><strong>' + esc(title) + '</strong>' +
    '<p>' + esc(card.need || '') + ' — ' + esc(card.why || card.output || '') + '</p>' +
    (Array.isArray(card.steps) ? '<ol>' + card.steps.map(s => '<li>' + esc(s) + '</li>').join('') + '</ol>' : '') +
    (card.field ? '<p class="tools-note">Field needed: ' + esc(card.field) + '</p>' : '') +
    (card.fallback ? '<p class="tools-note">Fallback: ' + esc(card.fallback) + '</p>' : '') + '</div>';
}
function wireSupportingTools(root) {
  const q = $('#tools-search-q', root);
  const searchRun = $('#tools-search-run', root);
  async function doSearch() {
    if (!searchRun || searchRun.disabled) return;
    searchRun.disabled = true; searchRun.textContent = 'Searching…';
    const r = await searchWeb(q ? q.value : '', ($('#tools-search-source', root) || {}).value);
    const host = $('#tools-search-results', root);
    if (!r.ok) showHandoff('Handoff — no live search', r, host);
    else if (host) host.innerHTML = '<p class="marketing-meta">' + (r.cached ? 'Cached locally · ' : 'Fetched · ') + esc(r.source) + ' · ' + r.results.length + ' result(s)</p>' +
      (r.results.length ? '<ul class="tools-list">' + r.results.map(x =>
        '<li><a href="' + esc(x.url) + '" target="_blank" rel="noopener">' + esc(x.title) + '</a><div class="tools-note">' + esc(String(x.snippet || '').slice(0, 240)) + '</div></li>').join('') + '</ul>' : '<p class="tools-note">Nothing found there. Try another source or different words.</p>');
    searchRun.disabled = false; searchRun.textContent = 'Search';
  }
  if (searchRun) searchRun.addEventListener('click', doSearch);
  if (q) q.addEventListener('keydown', e => { if (e.key === 'Enter') { e.preventDefault(); doSearch(); } });

  const urlRun = $('#tools-url-run', root);
  if (urlRun) urlRun.addEventListener('click', async () => {
    urlRun.disabled = true; urlRun.textContent = 'Reading…';
    const r = await fetchPublicUrl(($('#tools-url', root) || {}).value);
    const host = $('#tools-url-result', root);
    if (!r.ok) showHandoff('Handoff — page could not be read', r, host);
    else if (host) host.innerHTML = '<p><strong>' + esc(r.title) + '</strong></p><p class="tools-note"><a href="' + esc(r.url) + '" target="_blank" rel="noopener">' + esc(r.url) + '</a> · ' + (r.cached ? 'cached locally' : 'fetched now') + '</p><p>' + esc(r.snippet) + '</p>';
    urlRun.disabled = false; urlRun.textContent = 'Fetch';
  });

  const files = $('#tools-files', root);
  if (files) files.addEventListener('change', async () => {
    await importFiles(files.files);
    files.value = '';
    render();
  });
  const restore = $('#tools-restore', root);
  if (restore) restore.addEventListener('change', async () => {
    const f = restore.files && restore.files[0];
    if (!f) return;
    const r = restoreNotes(await f.text());
    const host = $('#tools-handoff', root);
    if (!r.ok && host) host.innerHTML = '<div class="tools-handoff"><strong>' + esc(r.output) + '</strong></div>';
    restore.value = '';
    render();
  });
  const filesExport = $('#tools-files-export', root);
  if (filesExport) filesExport.addEventListener('click', () => { exportNotes(); render(); });
  const ocr = $('#tools-ocr-help', root);
  if (ocr) ocr.addEventListener('click', () => showHandoff('Local OCR handoff', ocrHandoff('a document'), $('#tools-handoff', root)));

  const snippetSave = $('#tools-snippet-save', root);
  if (snippetSave) snippetSave.addEventListener('click', () => {
    const title = ($('#tools-snippet-title', root) || {}).value;
    const text = ($('#tools-snippet-text', root) || {}).value;
    const r = addSnippet(title, text);
    if (r.ok) render();
  });
  const snips = $('#tools-snippets-list', root);
  if (snips) snips.addEventListener('click', e => {
    const copy = e.target.closest('[data-snippet-copy]');
    if (copy) {
      const s = state.snippets.find(x => x.id === copy.dataset.snippetCopy);
      if (s && navigator.clipboard) navigator.clipboard.writeText(s.text).catch(() => {});
      return;
    }
    const del = e.target.closest('[data-snippet-del]');
    if (del) { state.snippets = state.snippets.filter(x => x.id !== del.dataset.snippetDel); save(state); render(); }
  });

  const toolAdd = $('#tools-tool-add', root);
  if (toolAdd) toolAdd.addEventListener('click', () => {
    const r = registerTool(($('#tools-tool-name', root) || {}).value, ($('#tools-tool-desc', root) || {}).value);
    if (r.ok) render();
  });
}

render();
export { render, collectAnalytics, registerTool };

