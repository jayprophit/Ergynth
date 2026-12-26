/* Polsia Free v1 — REA targets for the five AI platforms the owner named.
   Reference-only: public surfaces, observable behaviour and original
   mechanisms. No proprietary code, prompts, assets or branding are copied.
   No login bypass, scraping behind auth, or rate-limit evasion. */

import { bus } from './actions.js';

export const EVIDENCE = ['REFERENCE', 'PARTIAL', 'OBSERVED', 'MODELLED', 'BUILT', 'TESTED', 'VERIFIED', 'BLOCKED'];

export const GUARDRAILS = [
  'Public pages and the owner’s own signed-in session only',
  'Never bypass a login, paywall, CAPTCHA or rate limit',
  'Never copy source code, prompts, assets, copy or branding',
  'Record mechanisms and UX patterns, then build an original equivalent',
  'No credentials in this registry or in browser storage',
  'Respect each platform’s terms; stop if a term forbids the observation',
  'Label every claim REFERENCE or OBSERVED until tested locally'
];

export const REA_PHASES = [
  'scope', 'public-surface', 'navigation', 'controls', 'states',
  'limits-and-pricing', 'mechanism', 'original-design', 'build', 'test', 'attribute'
];

/* Public-surface facts only. Feature lists are what a visitor can see or what
   the vendor documents publicly; they are not audited claims. */
export const TARGETS = [
  {
    id: 'chatgpt',
    name: 'ChatGPT',
    url: 'https://chatgpt.com/',
    vendor: 'OpenAI',
    authRequired: true,
    publicSurface: ['landing page', 'login and signup', 'public help and pricing pages'],
    observe: [
      'streaming reply and stop control',
      'model picker and reasoning-effort control',
      'file, image and voice input',
      'canvas and artifact-style side panel',
      'memory and project context',
      'tool use: browsing, code, image generation',
      'conversation history and sharing'
    ],
    buildOriginal: [
      'local streaming transcript with a stop button',
      'engine picker that names engines, not teammates',
      'side panel for generated documents and code',
      'opt-in local memory with export and erase'
    ],
    limits: 'Account needed for chat; public pages only without one.',
    evidence: 'REFERENCE'
  },
  {
    id: 'claude',
    name: 'Claude',
    url: 'https://claude.ai/new',
    vendor: 'Anthropic',
    authRequired: true,
    publicSurface: ['landing page', 'login', 'public docs and pricing'],
    observe: [
      'clean single-column composer and streaming',
      'artifacts panel for code, documents and previews',
      'projects with knowledge and instructions',
      'file and image attachments',
      'connectors and MCP-style tool access',
      'extended thinking indicator'
    ],
    buildOriginal: [
      'composer with attachment tray and clear stop state',
      'artifact panel with copy, download and version history',
      'project workspace with local knowledge files',
      'optional connector registry with explicit consent'
    ],
    limits: 'Account needed; public pages and docs otherwise.',
    evidence: 'REFERENCE'
  },
  {
    id: 'manus',
    name: 'Manus',
    url: 'https://manus.im/app',
    vendor: 'Manus',
    authRequired: true,
    publicSurface: ['landing page', 'login', 'public help and pricing'],
    observe: [
      'task-style agent runs rather than a single reply',
      'plan, progress and step log',
      'browser and computer-use steps',
      'deliverable artifacts and files',
      'scheduled and recurring tasks',
      'workspace and knowledge'
    ],
    buildOriginal: [
      'durable task record with plan, steps and status',
      'human approval before browser or file actions',
      'deliverables stored locally with provenance',
      'scheduled runs with a visible cancel control'
    ],
    limits: 'Account needed for the app; public pages otherwise. Computer use is high-risk and stays human-gated.',
    evidence: 'REFERENCE'
  },
  {
    id: 'deepseek',
    name: 'DeepSeek',
    url: 'https://chat.deepseek.com/',
    vendor: 'DeepSeek',
    authRequired: true,
    publicSurface: ['landing page', 'login', 'public docs and API pages'],
    observe: [
      'chat with a reasoning-mode toggle',
      'web search toggle and cited results',
      'file upload and long-document reading',
      'code blocks and copy controls',
      'open-weight model and API documentation'
    ],
    buildOriginal: [
      'reasoning toggle that shows the mode honestly',
      'search toggle that keeps source links',
      'local document reader with page limits stated',
      'engine registry that can point at a local model'
    ],
    limits: 'Account needed for chat; docs and API pages are public.',
    evidence: 'REFERENCE'
  },
  {
    id: 'kimi',
    name: 'Kimi',
    url: 'https://www.kimi.ai/en',
    vendor: 'Moonshot AI',
    authRequired: true,
    publicSurface: ['landing page', 'login', 'public help and pricing'],
    observe: [
      'long-context chat and document reading',
      'research and agent modes',
      'slide and document generation',
      'file and web-page input',
      'mobile and desktop entry points'
    ],
    buildOriginal: [
      'long-document reader with a visible context budget',
      'research mode that lists sources and open questions',
      'document and slide export with local files',
      'responsive layout that works at 390 px'
    ],
    limits: 'Account needed for chat; the public page still renders the app shell without login.',
    evidence: 'REFERENCE',
    surfaceEvidence: 'OBSERVED',
    observedModes: ['Deep Research', 'Docs', 'Build', 'Sheets', 'Design', 'Slides', 'Scheduled', 'Plugins', 'Projects']
  }
];

/* Field notes from a Craft Anything observation run on 25 Nov 2026 against the
   five URLs the owner named. A fresh private browser was used: no logins were
   supplied, no challenge or paywall was bypassed, and no page code, prompts,
   assets or long copy were taken. The evidence ids are Craft Anything records
   from that run. Anything that could not be seen is recorded as blocked, not
   guessed; feature claims in TARGETS therefore stay REFERENCE. */
export const OBSERVATIONS = [
  {
    id: 'chatgpt', status: 'BLOCKED',
    observed: 'The public URL returned a challenge page (“Just a moment…”) and a 403 for the document request in a fresh private browser.',
    implication: 'No live behaviour was observable. Keep the original equivalent — a local streaming transcript with a stop control and an opt-in memory that can be erased — and never claim a connection.',
    evidence: ['ev_d3ce2e80824130f8837c2727b3f332c225adb93fd3634e4fe34e727c0a707761']
  },
  {
    id: 'claude', status: 'BLOCKED',
    observed: 'The /new URL returned the same challenge page and a 403 for the document request; the app itself was not reachable.',
    implication: 'Documented patterns (side panel, project knowledge, connectors) stay references. Our original equivalents are the document panel, local project files and the consent-based connector registry.',
    evidence: ['ev_40176e61780780a29166c2383e9650e78143263be61ad54e0068c89870e43683']
  },
  {
    id: 'manus', status: 'PARTIAL',
    observed: 'The /app URL loaded a “Manus” page and then redirected to a login screen. The signed-out page is a framework shell with analytics, advertising and payment scripts; no task workspace was visible.',
    implication: 'Keep the durable task record — plan, steps, deliverables, status and a visible cancel — behind our human gate. Computer use and file actions stay gated and are not claimed as connected.',
    evidence: ['ev_2ae882488aaed4ec041cbeddb1037d2183728c9f682c80335d072fcc9e480cb4', 'ev_07fd7f3e494ca04d1ffccfed0c9a430b03c3579456e304cd7df369525a8355c2']
  },
  {
    id: 'deepseek', status: 'BLOCKED',
    observed: 'The chat URL returned a content-delivery error page (“The request could not be satisfied”); no chat surface was observable.',
    implication: 'Keep the reasoning and source toggles as honest local modes with visible labels and source links, and the model registry pointed at open weights the person can run themselves.',
    evidence: ['ev_a83746108845511cbeb984ef2d0438ca5c8f433155c3b10af8cf6d7f0a0145f4']
  },
  {
    id: 'kimi', status: 'OBSERVED',
    observed: 'The public page rendered an app shell without login: sidebar areas for New chat (Ctrl K), Projects, Chats, My Kimi, Plugins, Scheduled, Inspiration, Slides, 3D Make, Deep Research, Docs, Build, Sheets and Design; a composer reading “Ask anything, or task an agent…” with file upload, voice input, a project chooser and a model/effort picker; a Log in button to sync history.',
    implication: 'These are the same job types our team already covers: task composer, projects/workspaces, plugins and connectors, scheduled runs with one-time authorisation, research with sources, documents/reports and a build team. Each stays an original local implementation.',
    evidence: ['ev_52f20dc58d984b4003be8ebe30fe744d3c7b16cd513a4a7fee271c8d9d797747', 'ev_587b5ca2581112c0344642db0344c078b9ce781f1152f5c315cce186152b2f29', 'ev_9f78ee4204f5fb76a07ae5a7f6c746a6a09c1a9dd1c423678fb61c58a77bd1bc']
  }
];

/* Observed mode names mapped to what this build already does. A claim of
   similarity is never a claim of connection or of copied code. */
export const MODE_EQUIVALENTS = [
  { observed: 'Deep Research', ours: 'Research phase with an open-source ledger and cited sources', where: 'REA loop / Sources' },
  { observed: 'Scheduled', ours: 'Auto mode with one-time authorisation, hours to non-stop', where: 'Auto mode panel' },
  { observed: 'Plugins', ours: 'Connector and MCP registry with explicit consent', where: 'Capabilities panel' },
  { observed: 'Projects', ours: 'Separate company workspaces with local data', where: 'Accounts' },
  { observed: 'Docs / Slides / Sheets / Design', ours: 'Local documents, reports and exports', where: 'Documents / Reports' },
  { observed: 'Build', ours: 'Role-based team with a human gate before risky actions', where: 'Work room' },
  { observed: 'Task an agent', ours: 'One task in; the team picks its own members', where: 'Work room' }
];

/* Public documentation research for the other AI workers the owner named.
   These are facts read from public pages/READMEs on 26 Nov 2026, not live tests
   of a signed-in product and not claims of an affiliation. Each entry records
   its source and an original, free equivalent already in this build. */
export const ENGINE_RESEARCH = [
  {
    id: 'opencode', name: 'OpenCode', vendor: 'OpenCode', tier: 'free models + your own keys',
    source: 'https://opencode.ai/docs/models/',
    findings: [
      'Models are selected per session, per one-off run, per agent and per command.',
      'Free opencode models have no input price and can be hidden by an operator.',
      'Local Ollama, LM Studio and vLLM models are discovered automatically.',
      'A provider/model catalog (models.dev) lists capabilities and limits.'
    ],
    equivalents: ['ENGINES registry with a free engine assigned automatically', 'Local Ollama fallback in FREE_SERVICES', 'Per-role engine override without renaming a teammate']
  },
  {
    id: 'hermes', name: 'Hermes Agent', vendor: 'Nous Research', tier: 'open source (MIT)',
    source: 'https://github.com/NousResearch/hermes-agent',
    findings: [
      'A learning loop creates skills from experience and improves them in use.',
      'Agent-curated memory, cross-session search and a user model are documented.',
      'A cron scheduler delivers reports to messaging platforms.',
      'Isolated subagents run in parallel; MCP servers and command approval are supported.',
      'Telegram, Discord, Slack, WhatsApp and Signal are served from one gateway.'
    ],
    equivalents: ['SKILLS and AUTO_MEMORY in the workspace', 'Auto mode with hours-to-non-stop intervals and report delivery', 'SUBAGENT_TYPES and AGENT_TEAMS', 'HOOKS and the human gate', 'SOCIAL_CONNECTIONS registry']
  },
  {
    id: 'openclaw', name: 'OpenClaw', vendor: 'OpenClaw Foundation', tier: 'open source (MIT), no paid tier',
    source: 'https://github.com/openclaw/openclaw',
    findings: [
      'State, memory and credentials stay on the person’s own hardware.',
      'A local Gateway owns sessions, tools, events and channel connections.',
      'Twenty-plus chat channels are documented, with pairing approval for unknown senders.',
      'Skills and plugins are swappable; model providers are plugins too.',
      'Sandboxing and a security guide cover untrusted inbound messages.'
    ],
    equivalents: ['Local-first state with no secrets in browser storage', 'The shared team message bus', 'SOCIAL_CONNECTIONS and connector registry', 'ENGINES as swappable backends', 'Human gate and remembered one-time authorisation']
  },
  {
    id: 'codex', name: 'Codex', vendor: 'OpenAI', tier: 'paid, with a free entry via other tools',
    source: 'https://developers.openai.com/codex/',
    findings: [
      'Public docs describe AGENTS.md configuration, subagents, hooks and git worktrees.',
      'Sandbox modes, auto-review and agent approvals are documented.',
      'Cloud and local environments, code review and GitHub/GitLab/Slack integrations are listed.'
    ],
    equivalents: ['SKILLS, HOOKS and SUBAGENT_TYPES registries', 'Sandboxed local fallback for blocked targets', 'QA reviewer role and human gate before publishing or deploy', 'CONNECTORS for GitHub, Slack and webhooks']
  },
  {
    id: 'grokbot', name: 'Grok Bot', vendor: 'xAI', tier: 'paid API',
    source: 'https://x.ai/',
    findings: [
      'The public site announces Grok Bot 1.0 and team use cases: an accounting team, a data scientist and a sales teammate.',
      'One API is documented for text, code, voice, images and video.',
      'The public demo shows parallel explore and general subagents working on a code task.'
    ],
    equivalents: ['One teammate per role, including finance, data and growth', 'SUBAGENT_TYPES for parallel workstreams', 'CAPABILITIES for text, image, audio and video with free local defaults']
  },
  {
    id: 'copilot', name: 'GitHub Copilot', vendor: 'GitHub', tier: 'free tier + paid plans',
    source: 'https://github.com/features/copilot',
    findings: [
      'The Free plan is $0 with 2,000 completions per month and entry-level models.',
      'Agent sessions can run in parallel; scheduled automations and skills are documented.',
      'MCP tools and connectors bring in outside data; local Ollama and Foundry Local models can be connected.',
      'Code review and pull-request delegation are first-class flows.'
    ],
    equivalents: ['FREE_SERVICES so no feature needs a credit balance', 'WORKFLOWS with parallel and pipeline steps', 'Auto mode schedules', 'SKILLS, MCP_SERVERS and the QA reviewer role', 'Local Ollama engine']
  }
];

export const FIELD_NOTES = OBSERVATIONS.map(o => ({ ...o }));

export function target(id) {
  return TARGETS.find(t => t.id === id) || null;
}

export function nextTarget(done = []) {
  return TARGETS.find(t => !done.includes(t.id)) || null;
}

/* A concrete, original-build plan. Deterministic; no network. */
export function plan(id) {
  const t = target(id);
  if (!t) return { ok: false, output: 'Unknown target.' };
  const steps = [
    { phase: 'scope', action: 'Write the question and the legal boundary for ' + t.name },
    { phase: 'public-surface', action: 'Capture the public landing, pricing and help pages' },
    { phase: 'navigation', action: 'Map visible routes and menus; note what needs an account' },
    { phase: 'controls', action: 'List visible controls and their states' },
    { phase: 'states', action: 'Record empty, loading, streaming, error and stopped states' },
    { phase: 'limits-and-pricing', action: 'Record public limits and prices; mark unverified numbers' },
    { phase: 'mechanism', action: 'Describe the mechanism in plain words, not copied code' },
    { phase: 'original-design', action: 'Design an original equivalent for this app' },
    { phase: 'build', action: 'Build it behind the existing human gate' },
    { phase: 'test', action: 'Add tests and a visual check' },
    { phase: 'attribute', action: 'Record what was observed, what was inferred, and the source' }
  ];
  bus.dispatch('rea-plan', { detail: t.id + ':' + steps.length });
  return { ok: true, target: t.id, url: t.url, authRequired: t.authRequired, steps, evidence: t.evidence };
}

export function status(done = []) {
  return TARGETS.map(t => ({ id: t.id, name: t.name, done: done.includes(t.id), evidence: t.evidence }));
}

if (typeof window !== 'undefined') {
  window.PFV1_REA = {
    EVIDENCE, GUARDRAILS, REA_PHASES, TARGETS, OBSERVATIONS, FIELD_NOTES,
    ENGINE_RESEARCH, MODE_EQUIVALENTS, target, nextTarget, plan, status
  };
}
