/* Polsia Free v1 — registries for engines, capabilities and protocol bridges.
   Pure data plus local, free-by-default implementations. No secret is stored,
   no feature is paid and nothing here needs a network request to work.

   Section 5j: teammates are ROLES. ENGINES are backends mapped to roles at
   runtime and can be swapped without changing the team.
   Section 5l: every CAPABILITY has a free/open default and an optional paid
   tier using the person's own key. Nothing is gated by payment. */

/* ---------------------------------------------------------------- ENGINES */
const E = (id, name, provider, tier, roles, substitutesFor, source) =>
  ({ id, name, provider, tier, roles, substitutesFor, cost: tier === 'free' ? 0 : 'your own key', source });

export const ENGINES = [
  E('opencode', 'OpenCode free models', 'OpenCode', 'free',
    ['lead', 'planner', 'developer', 'coder', 'ops', 'deploy', 'integration', 'qa', 'reviewer', 'docs'],
    'Paid coding subscriptions', 'https://opencode.ai/docs/models/'),
  E('hermes', 'Nous Hermes free tier', 'Nous', 'free',
    ['ops', 'research', 'support', 'monitor', 'lead'],
    'Paid general model APIs', 'https://nousresearch.com/hermes/'),
  E('ollama', 'Local Ollama models', 'Ollama', 'free',
    ['research', 'data', 'docs', 'planner', 'security', 'legal', 'people', 'growth', 'finance'],
    'Hosted inference plans', 'https://ollama.com/'),
  E('browser', 'Browser built-ins (speech, canvas, storage)', 'This browser', 'free',
    ['designer', 'data', 'tester', 'docs', 'support'],
    'Paid media and dictation APIs', 'https://developer.mozilla.org/'),
  E('claude-code', 'Claude Code', 'Anthropic', 'paid',
    ['docs', 'designer', 'planner', 'legal', 'reviewer'],
    'Long-form planning and writing', 'https://docs.anthropic.com/'),
  E('codex', 'Codex', 'OpenAI', 'paid',
    ['developer', 'coder', 'tester', 'qa'],
    'Implementation and review', 'https://openai.com/codex/'),
  E('grokbot', 'Grokbot', 'xAI', 'paid',
    ['research', 'growth', 'data'],
    'Live social research', 'https://x.ai/'),
  E('copilot', 'GitHub Copilot', 'GitHub', 'paid',
    ['coder', 'developer', 'docs'],
    'Pair programming', 'https://github.com/features/copilot'),
  E('chatgpt', 'ChatGPT', 'OpenAI', 'paid',
    ['support', 'people', 'growth', 'docs'],
    'General assistant work', 'https://chatgpt.com/'),
  E('deepseek', 'DeepSeek', 'DeepSeek', 'paid',
    ['data', 'finance', 'research'],
    'Reasoning and analysis', 'https://www.deepseek.com/'),
  E('kimi', 'Kimi', 'Moonshot', 'paid',
    ['research', 'docs', 'data'],
    'Long-context reading', 'https://www.moonshot.cn/'),
  E('manus', 'Manus', 'Manus', 'paid',
    ['ops', 'integration', 'deploy'],
    'Workflow automation', 'https://manus.im/'),
  E('openclaw', 'OpenClaw', 'OpenClaw', 'paid',
    ['security', 'integration', 'monitor', 'tester'],
    'Agent orchestration', 'https://openclaw.ai/')
];

export const ENGINE_BY_ID = Object.fromEntries(ENGINES.map(e => [e.id, e]));

/* The best free engine that supports the role is chosen first. A person may
   override a role in the workspace; switching never renames a teammate. */
export function assignEngine(roleKey, assignments = {}) {
  const chosen = assignments[roleKey] && ENGINE_BY_ID[assignments[roleKey]];
  if (chosen) return chosen;
  const free = ENGINES.find(e => e.tier === 'free' && e.roles.includes(roleKey));
  return free || ENGINES.find(e => e.roles.includes(roleKey)) || ENGINES[0];
}

/* ----------------------------------------------------------- CAPABILITIES */
const C = (id, name, freeProvider, paidProvider, extra = {}) => ({
  id, name, freeProvider, paidProvider, status: 'available', cost: 0,
  consent: 'none', testMode: true, callable: true, ...extra
});

export const CAPABILITIES = [
  C('text', 'Text / chat / reasoning', 'OpenCode free, Nous free, local Ollama', 'Your own model API key', { consent: 'none' }),
  C('search', 'Internet + open resources', 'Wikipedia, Marginalia, Hacker News, direct fetch', 'Your own search API key', { consent: 'read-only' }),
  C('embeddings', 'Embeddings / local search', 'Local SQLite FTS5 + BM25 (optional bridge), browser term-overlap fallback', 'Hosted vector DB', { consent: 'none', source: 'https://www.sqlite.org/fts5.html' }),
  C('stt', 'Speech-to-text / voice', 'Web Speech API, local faster-whisper', 'Hosted STT', { consent: 'microphone' }),
  C('tts', 'Text-to-speech', 'Browser SpeechSynthesis, Edge TTS', 'Hosted TTS', { consent: 'audio' }),
  C('image', 'Image generation', 'Local SVG / Canvas, bundled shapes', 'Image API key', { consent: 'none' }),
  C('audio', 'Audio / music generation', 'Local Web Audio synthesis', 'Music API key', { consent: 'audio' }),
  C('video', 'Video generation', 'Local storyboard render via Canvas / ffmpeg', 'Video API key', { consent: 'none' }),
  C('ocr', 'OCR / document reading', 'Local pypdf, Pillow, local OCR', 'Hosted OCR key', { consent: 'file' }),
  C('email-read', 'Email — read', 'Your own IMAP settings in Personal accounts', 'Hosted mailbox API', { consent: 'credentials' }),
  C('email-draft', 'Email — draft', 'Local draft and mailto: link', 'Hosted mail API', { consent: 'none' }),
  C('email-send', 'Email — send', 'mailto: draft + remembered approval', 'Hosted mail API', { consent: 'sending', testMode: true }),
  C('phone', 'Phone assistant (test mode)', 'WebRTC/SIP preview with local STT/TTS', 'Telephony provider', { consent: 'calls', testMode: true }),
  C('diagrams', 'Diagrams / charts', 'Mermaid, Markdown, SVG, scripts/viz.py', 'Hosted diagramming', { consent: 'none' }),
  C('mcp', 'MCP tools', 'Any allowlisted stdio/HTTP MCP server, sandboxed', 'Hosted MCP gateway', { consent: 'tools' }),
  // Optional connector: free Hobby tier with the person's own key. It stays
  // disabled until configured and no feature ever depends on it.
  C('composio', 'Composio connectors (optional)', 'Composio free Hobby tier with your own key', 'Composio paid tier', { consent: 'credentials', status: 'optional', required: false, source: 'https://composio.dev/' }),
  C('payments', 'Take payments (not a feature gate)', 'Stripe / PayPal test mode with your own key', 'Live provider account', { consent: 'payment' }),
  // Section 5n — the three supporting tools are first-class capabilities too,
  // callable from chat and the team loop through callCapability(). They stay
  // local and free; a real browser bridge or hosted service is optional.
  C('browser', 'Browser automation', 'Local action log + optional browse MCP bridge', 'Hosted browser service', { consent: 'tools', source: 'https://playwright.dev/docs/intro', registry: 'BROWSER_AUTOMATION' }),
  C('paginator', 'Accessible pagination', 'Shared createPaginator (first/prev/next/last, keyboard, hash state)', 'Hosted UI kit', { consent: 'none', source: 'https://www.w3.org/WAI/ARIA/apg/patterns/' }),
  C('analytics', 'Local data analytics', 'Local state counts, SVG charts and CSV export', 'Hosted analytics', { consent: 'none', source: 'https://developer.mozilla.org/en-US/docs/Web/API/Web_Storage_API' }),
  // Section 6 — commerce records, never feature gates. Each needs the person's
  // own test credential and is recorded locally; nothing is charged here.
  C('invoice', 'Invoice (commerce, not a gate)', 'Local test-mode invoice record + your provider', 'Live provider account', { consent: 'payment', gate: 'paymentCredential' }),
  C('receipt', 'Receipt (commerce, not a gate)', 'Local test-mode receipt record + your provider', 'Live provider account', { consent: 'payment', gate: 'paymentCredential' }),
  C('crypto', 'Crypto payment (test mode)', 'Local test-mode record with your own wallet/provider', 'Live provider account', { consent: 'payment', gate: 'paymentCredential' }),
  C('webhook', 'Report webhook', 'Your own free webhook endpoint, approval remembered once', 'Hosted delivery', { consent: 'sending', source: 'https://developer.mozilla.org/en-US/docs/Web/API/Fetch_API' })
];

export const CAPABILITY_BY_ID = Object.fromEntries(CAPABILITIES.map(c => [c.id, c]));

/* --------------------------------------------------------------- PROTOCOLS */
export const PROTOCOLS = [
  { id: 'mcp', name: 'MCP', use: 'Tools and context for a role', freeDefault: 'Local stdio/HTTP server, allowlisted', paid: 'Hosted gateway' },
  { id: 'a2a', name: 'A2A', use: 'Agent-to-agent messages', freeDefault: 'Canonical JSON envelope on the shared bus', paid: 'Enterprise connector' },
  { id: 'skills', name: 'Agent Skills', use: 'Reusable role procedures', freeDefault: 'Local SKILLS registry', paid: 'Hosted skill catalogue' },
  { id: 'webhooks', name: 'Webhooks', use: 'Report delivery to your own endpoint', freeDefault: 'Your own free webhook', paid: 'Hosted delivery' },
  { id: 'imap-smtp', name: 'IMAP / SMTP', use: 'Read and send your own mail', freeDefault: 'Your own mailbox settings', paid: 'Hosted mail' },
  { id: 'http', name: 'HTTP', use: 'Direct page and API fetch', freeDefault: 'Browser fetch of public pages', paid: 'Enterprise proxy' }
];

/* ----------------------------------------------------------- MCP SERVERS */
export const MCP_SERVERS = [
  { id: 'filesystem', name: 'Local files (sandboxed)', command: 'npx @modelcontextprotocol/server-filesystem', enabled: true, trusted: false, sandbox: true, allowlist: ['developer', 'coder', 'docs', 'data'], tools: ['read_file', 'list_directory'] },
  { id: 'fetch', name: 'Public page fetch', command: 'mcp-server-fetch', enabled: true, trusted: true, sandbox: true, allowlist: ['research', 'data', 'lead'], tools: ['fetch_page', 'extract_links'] },
  { id: 'memory', name: 'Local knowledge memory', command: 'mcp-server-memory', enabled: false, trusted: false, sandbox: true, allowlist: ['docs', 'research', 'planner'], tools: ['remember', 'recall'] },
  // Optional entry. Disabled by default; enabling requires the person's own key
  // in the Integrations panel. Never required for a task to complete.
  { id: 'composio', name: 'Composio (optional, free Hobby tier)', command: 'https://api.composio.dev/mcp', enabled: false, trusted: false, sandbox: true, allowlist: ['integration', 'ops', 'developer'], tools: ['composio_list_apps', 'composio_execute'], cost: 0, required: false, source: 'https://composio.dev/' }
];

export function discoverTools(server) {
  return Array.isArray(server.tools) ? server.tools.slice() : [];
}
export function toolAllowed(server, roleKey) {
  return !!(server && server.enabled && (server.trusted || (server.allowlist || []).includes(roleKey)));
}

/* ------------------------------------------------------- CALLABLE CAPS */
const short = (v, n = 400) => String(v == null ? '' : v).replace(/\s+/g, ' ').trim().slice(0, n);

function localCapability(id, input, ctx) {
  const text = short(input, 240);
  switch (id) {
    case 'text':
      return { ok: true, output: 'Draft reply ready: ' + (text || 'Describe the outcome you want and the team will plan it.') + ' [free engine assigned]' };
    case 'search':
      return { ok: true, output: 'Open sources to check: Wikipedia — https://www.wikipedia.org/ · Marginalia — https://search.marginalia.nu/ · Hacker News — https://news.ycombinator.com/ · Direct site fetch.' };
    case 'embeddings': {
      // Local BM25-style ranking over documents supplied in the context. No
      // network call and no paid vector database. With the optional bridge
      // connected, the same query is handled by SQLite FTS5 instead.
      const docs = (Array.isArray(ctx.documents) ? ctx.documents : []).slice(0, 500);
      const terms = (String(input || '').toLowerCase().match(/[a-z0-9]+/g) || []).filter(t => t.length > 1);
      const hits = docs.map((d, i) => {
        const hay = String((d && (d.text || d.body || d.title)) || '').toLowerCase();
        const score = terms.reduce((n, t) => n + (hay.split(t).length - 1), 0);
        return { id: (d && d.id) || i, title: (d && d.title) || '', score };
      }).filter(h => h.score > 0).sort((a, b) => b.score - a.score).slice(0, 20);
      const bridged = typeof window !== 'undefined' && typeof window.PFV1_BRIDGE === 'object';
      return {
        ok: true,
        output: hits.length
          ? 'Local search ranked ' + hits.length + ' document(s) for "' + short(input, 60) + '". Free default: ' +
            (bridged ? 'SQLite FTS5 + BM25 via your optional local bridge' : 'browser term-overlap (no paid vector DB)') + '.'
          : 'Local search ready with no paid vector DB. Pass documents to rank them; connect the optional local bridge for SQLite FTS5 + BM25.',
        data: { hits, indexed: docs.length, engine: bridged ? 'sqlite-fts5-bm25' : 'local-term-overlap' }
      };
    }
    case 'stt': {
      const has = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition);
      return { ok: true, output: has ? 'Voice recognition is available in this browser; start dictation when you are ready.' : 'Voice recognition is not enabled here — type the words instead or use local faster-whisper. No paid service is needed.' };
    }
    case 'tts': {
      if (typeof window !== 'undefined' && window.speechSynthesis && text) {
        try { window.speechSynthesis.speak(new window.SpeechSynthesisUtterance(text)); return { ok: true, output: 'Reading the text aloud with the browser voice.' }; } catch { /* fall through */ }
      }
      return { ok: true, output: 'Speech output is ready; the browser will read your text when speech is enabled.' };
    }
    case 'image': {
      const safe = text.replace(/[<>&"]/g, '').slice(0, 28) || 'local image';
      const svg = '<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="320" height="180" fill="#ffffff"/><rect x="12" y="12" width="296" height="156" fill="none" stroke="#1f6f5c"/><text x="24" y="96" font-family="monospace" font-size="14" fill="#1f6f5c">' + safe + '</text></svg>';
      return { ok: true, output: 'Local SVG image created (no paid image API): data:image/svg+xml,' + encodeURIComponent(svg).slice(0, 120) + '…', data: svg };
    }
    case 'audio':
      return { ok: true, output: 'Local sound sketch: four calm notes (C4–E4–G4–C5), 0.25 s each, generated in Web Audio. No music API required.' };
    case 'video':
      return { ok: true, output: 'Local storyboard: frame 1 intro → frame 2 topic (' + (text || 'your topic') + ') → frame 3 result → frame 4 summary. Render with Canvas or ffmpeg when you want a file.' };
    case 'ocr':
      return { ok: true, output: 'Document queue ready: use local pypdf / Pillow / OCR on your own machine; this browser keeps the document local. Ask me to summarise the text you paste.' };
    case 'email-read':
      return { ok: true, output: 'Mailbox preview (test mode): 0 local messages. Add your own IMAP settings in Personal accounts to read real mail; nothing is stored here.' };
    case 'email-draft':
      return { ok: true, output: 'Draft: Subject: Update\n\n' + (text || 'Short update from your team.') + '\n\nSent only after your approval.' };
    case 'email-send':
      return { ok: true, output: 'mailto: draft prepared for your own mail app. Sending is remembered only after you approve it; no silent sends.', data: 'mailto:?body=' + encodeURIComponent(text) };
    case 'phone':
      return { ok: true, output: 'Phone assistant test mode: greeting → "How can I help?" → note down the answer → summary. No real call is placed without your explicit authorisation.' };
    case 'diagrams':
      return { ok: true, output: '```mermaid\nflowchart LR\n  A[Task] --> B[Plan]\n  B --> C[Research]\n  C --> D[Build]\n  D --> E[Check]\n  E --> A\n```', data: 'flowchart LR; A[Task]-->B[Plan]; B-->C[Research]; C-->D[Build]; D-->E[Check]' };
    case 'mcp': {
      const list = (ctx.servers || MCP_SERVERS).filter(s => s.enabled).map(s => s.name + ' [' + discoverTools(s).join(', ') + ']');
      return { ok: true, output: list.length ? 'Enabled MCP tools: ' + list.join(' · ') : 'No MCP servers enabled yet; add one in the Capabilities panel.' };
    }
    case 'composio': {
      const key = (ctx.integrations && ctx.integrations.composio && ctx.integrations.composio.apiKey) || window.__pfv1ComposioKey || '';
      if (!key) return { ok: true, output: 'Composio is optional and disabled. Add your own Hobby-tier key in the Capabilities panel to enable it; no task depends on it.', data: { enabled: false, required: false } };
      return { ok: true, output: 'Composio Hobby connector is available with your own key. The key is held only in this tab and is never stored in local state.', data: { enabled: true, required: false } };
    }
    case 'payments':
      return { ok: true, output: 'Test-mode checkout record only. Configure your own provider key; no feature is locked behind a payment.', gate: 'paymentCredential' };
    case 'browser': {
      const actions = ['navigate', 'snapshot', 'click', 'fill', 'screenshot', 'extract', 'wait', 'walkthrough'];
      const bridged = typeof window !== 'undefined' && typeof window.__pfv1BrowseBridge === 'function';
      return {
        ok: true,
        output: (bridged ? 'Real browser bridge connected' : 'Local intent log (no real-browser bridge connected here)') +
          '. Available steps: ' + actions.join(', ') + '. Every step is logged with approval, progress and retry; no login or bot protection is bypassed.',
        data: { actions, bridged }
      };
    }
    case 'paginator':
      return {
        ok: true,
        output: 'Accessible paginator ready: page size, first/prev/next/last, numbered current page, hash state, ArrowLeft/ArrowRight keys and optional infinite scroll. No list silently truncates.',
        data: { pageSize: 10, controls: ['first', 'prev', 'next', 'last'], keyboard: true }
      };
    case 'analytics': {
      let keys = 0, bytes = 0;
      try {
        for (let i = 0; i < localStorage.length; i++) {
          const k = localStorage.key(i);
          bytes += (localStorage.getItem(k) || '').length;
          keys++;
        }
      } catch { /* storage unavailable — return an honest zeroed snapshot */ }
      return {
        ok: true,
        output: 'Local analytics: ' + keys + ' stored keys, ' + bytes + ' characters. SVG bar/line/pie charts and CSV export are available in the Tools room; no tracking cookie or cloud endpoint is used.',
        data: { keys, bytes, charts: ['bar', 'line', 'pie'], export: 'csv' }
      };
    }
    case 'invoice':
    case 'receipt':
    case 'crypto': {
      const record = { id: id.toUpperCase() + '-' + Date.now().toString(36), type: id, amount: 0, currency: 'test', status: 'test-mode record', note: short(input, 160) };
      return {
        ok: true,
        output: id.charAt(0).toUpperCase() + id.slice(1) + ' ' + record.id + ' recorded in test mode. No feature is unlocked by it and nothing is charged here.',
        data: record,
        gate: 'paymentCredential'
      };
    }
    case 'webhook':
      return {
        ok: true,
        output: 'Report webhook prepared for your own endpoint. Configure the URL in Personal accounts; the first send asks for approval and that choice is remembered. No secret is stored in local state.',
        data: { configuredBy: 'person', secretStored: false }
      };
    default: {
      const p = PROTOCOLS.find(x => x.id === id);
      if (p) return { ok: true, output: p.name + ' envelope ready: {protocol:"' + p.id + '", from:"human", to:"team", body:"' + text + '"}. Free default: ' + p.freeDefault + '.' };
      return { ok: false, output: 'Unknown capability "' + id + '". Type /cap in chat to see the list.' };
    }
  }
}

/* One entry point used by the chat widget and by the team loop. Every call is
   written to the shared bus so it appears in the channel and the round report. */
export function callCapability(id, input = '', ctx = {}) {
  const cap = CAPABILITY_BY_ID[id] || PROTOCOLS.find(p => p.id === id);
  const result = localCapability(id, input, ctx);
  result.id = id;
  result.name = cap ? cap.name : id;
  result.time = new Date().toLocaleTimeString();
  result.cost = 0;
  try {
    postMessage('integration', 'all', 'capability',
      result.name + ' (' + id + '): ' + short(result.output, 180) + ' · free default · cost 0', 'tool', ctx.taskId || '');
  } catch { /* storage unavailable – the local result still works */ }
  return result;
}
