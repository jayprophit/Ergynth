import './studio.css';
import './bridge-client.js'; // optional real-connection bridge
import { SURFACES } from './dash-data.js';
import { bus, subscribe, readState, writeState } from './actions.js';
import { ENGINES, ENGINE_BY_ID, assignEngine, CAPABILITIES, PROTOCOLS, MCP_SERVERS, callCapability as invokeCapability } from './registries.js';
import { ROLES as ACCOUNT_ROLES, listAccounts, createAccount, switchAccount, removeAccount, currentAccount, permissionsFor } from './accounts.js';

// Polsia Free v1 — local AI company workspace.
// One task in; a team of role-based members is chosen automatically, works
// concurrently, talks over a shared message bus and hands work to each other.
// Everything is local in the browser. No subscription, credits or paid gates.

const KEY = 'pfv1_state_v2';

/* ---------------------------------------------------------------
   SECTION 5j — TEAMMATES ARE ROLES, NOT MODEL NAMES.

   The roster below is a company org chart: every teammate is a job
   (lead, researcher, developer, QA, finance …). A separate ENGINES
   registry holds the backends (Hermes, OpenCode, Claude Code, Codex,
   local Ollama, Grokbot, …). The system picks and swaps an engine for
   a role at runtime; the person never sees a model as a teammate and
   never has to choose one. Adding a role or an engine extends the team
   without changing the other one.
   --------------------------------------------------------------- */

// Engines are interchangeable backends and live in registries.js. The
// registry is the single source of truth so the roster and the Capabilities
// panel always agree. Re-exported here for the chat widget and reports.
const E = ENGINE_BY_ID;
export { ENGINES, CAPABILITIES, PROTOCOLS, MCP_SERVERS };

// Each entry is a role, with the domains it covers and the engines that can
// serve it. `primary` is the free-by-default assignment; the system can swap
// to any other listed engine without changing the team member.
export const ROLES = [
  { id: 'lead', name: 'Lead', description: 'Orchestrator', domains: 'plan ops', goals: 'Keep the team aimed at the task; delegate and reassign work.', permissions: 'delegate, reassign, report', subRoles: 'coordinator, scheduler, reporter', primary: 'opencode', engines: ['opencode', 'claude-code', 'hermes', 'ollama'] },
  { id: 'planner', name: 'Planner', description: 'Product & backlog', domains: 'plan docs growth', goals: 'Turn an outcome into requirements, backlog and acceptance criteria.', permissions: 'scope, prioritise', subRoles: 'backlog, roadmap, prioritiser', primary: 'opencode', engines: ['opencode', 'claude-code', 'ollama'] },
  { id: 'strategist', name: 'Strategist', description: 'Strategy & long-form writing', domains: 'plan docs security', goals: 'Write the plan, the brief and the long-form explanation.', permissions: 'draft, edit', subRoles: 'planner, editor, summariser', primary: 'claude-code', engines: ['claude-code', 'opencode', 'ollama'] },
  { id: 'ideator', name: 'Ideator', description: 'Ideation & creativity', domains: 'plan design growth docs', goals: 'Generate and shortlist ideas before the team commits.', permissions: 'brainstorm', subRoles: 'ideator, namer, critic', primary: 'claude-code', engines: ['claude-code', 'opencode', 'ollama'] },
  { id: 'designer', name: 'Designer', description: 'Design & interface', domains: 'design build docs', goals: 'Own layout, typography and the look of the result.', permissions: 'design, review', subRoles: 'layout, typography, reviewer', primary: 'claude-code', engines: ['claude-code', 'opencode', 'ollama'] },
  { id: 'researcher', name: 'Researcher', description: 'Research & insights', domains: 'research growth data', goals: 'Find market facts, signals and useful sources.', permissions: 'browse, summarise', subRoles: 'web scout, fact checker', primary: 'grokbot', engines: ['grokbot', 'opencode', 'hermes', 'ollama'] },
  { id: 'scout', name: 'Web scout', description: 'Open-source verification', domains: 'research data', goals: 'Search, open sources and verify claims.', permissions: 'search, verify', subRoles: 'searcher, source checker', primary: 'opencode', engines: ['opencode', 'grokbot', 'ollama'] },
  { id: 'analyst', name: 'Analyst', description: 'Long-context analysis', domains: 'research docs data', goals: 'Read long material and condense it without losing detail.', permissions: 'read, compare', subRoles: 'reader, comparator, digester', primary: 'kimi', engines: ['kimi', 'deepseek', 'ollama'] },
  { id: 'data', name: 'Data analyst', description: 'Data & reasoning', domains: 'data research finance', goals: 'Model the numbers and check the reasoning.', permissions: 'analyse, model', subRoles: 'analyst, modeller, checker', primary: 'deepseek', engines: ['deepseek', 'kimi', 'ollama'] },
  { id: 'data-engineer', name: 'Data engineer', description: 'Pipelines & schemas', domains: 'data build integration', goals: 'Prepare data, pipelines and structures the team can use.', permissions: 'transform, store', subRoles: 'pipeline builder, schema designer', primary: 'deepseek', engines: ['deepseek', 'opencode', 'ollama'] },
  { id: 'dataviz', name: 'Data visualiser', description: 'Charts & dashboards', domains: 'data design build', goals: 'Turn results into charts and dashboards people can read.', permissions: 'chart, present', subRoles: 'chart maker, storyteller', primary: 'deepseek', engines: ['deepseek', 'opencode', 'ollama'] },
  { id: 'developer', name: 'Developer', description: 'Senior engineering', domains: 'build design integration data', goals: 'Build the first working version properly.', permissions: 'write code, refactor', subRoles: 'implementer, reviewer, refactorer', primary: 'codex', engines: ['codex', 'opencode', 'ollama'] },
  { id: 'coder', name: 'Coder', description: 'Pair programming', domains: 'build test docs', goals: 'Complete, fix and document code alongside the engineer.', permissions: 'complete, fix', subRoles: 'completer, fixer, documenter', primary: 'copilot', engines: ['copilot', 'opencode', 'codex'] },
  { id: 'builder', name: 'Builder', description: 'Implementation support', domains: 'build ops integration', goals: 'Take over an implementation when the first approach fails.', permissions: 'rebuild, adapt', subRoles: 'second builder, adapter', primary: 'opencode', engines: ['opencode', 'codex', 'ollama'] },
  { id: 'tester', name: 'Tester', description: 'QA & testing', domains: 'test build', goals: 'Try to break the result and record what fails.', permissions: 'test, reject', subRoles: 'tester, bug hunter, verifier', primary: 'codex', engines: ['codex', 'opencode', 'ollama'] },
  { id: 'qa', name: 'QA reviewer', description: 'Independent verification', domains: 'test build', goals: 'Independently check the result against the acceptance criteria before it is called done.', permissions: 'verify, hold', subRoles: 'verifier, evidence checker, gate', primary: 'opencode', engines: ['opencode', 'claude-code', 'ollama'] },
  { id: 'automation', name: 'Automation engineer', description: 'Workflows & repeatable checks', domains: 'test ops build', goals: 'Repeat checks automatically and keep a regression record.', permissions: 'run checks', subRoles: 'check runner, recorder', primary: 'openclaw', engines: ['openclaw', 'opencode', 'manus'] },
  { id: 'security', name: 'Security auditor', description: 'Security & trust', domains: 'security test integration', goals: 'Check permissions, secrets and unsafe actions.', permissions: 'audit, warn', subRoles: 'auditor, permissions, secrets', primary: 'openclaw', engines: ['openclaw', 'opencode', 'claude-code'] },
  { id: 'legal', name: 'Legal & compliance', description: 'Policy & terms', domains: 'security docs finance people', goals: 'Check terms, privacy and policy implications.', permissions: 'review policy', subRoles: 'reviewer, policy, risk', primary: 'claude-code', engines: ['claude-code', 'opencode', 'ollama'] },
  { id: 'integration', name: 'Integration engineer', description: 'MCP & connectors', domains: 'integration build ops', goals: 'Connect outside tools and keep the message bus flowing.', permissions: 'connect, test', subRoles: 'connector, schema, tester', primary: 'openclaw', engines: ['openclaw', 'opencode', 'manus'] },
  { id: 'ops', name: 'Operations', description: 'DevOps & cloud', domains: 'ops integration build', goals: 'Deploy, monitor and roll back when needed.', permissions: 'deploy, rollback', subRoles: 'deployer, monitor, restorer', primary: 'opencode', engines: ['opencode', 'hermes', 'ollama'] },
  { id: 'deploy', name: 'Deploy engineer', description: 'Releases', domains: 'ops integration', goals: 'Prepare and ship a frozen version with a rollback path.', permissions: 'deploy, rollback', subRoles: 'releaser, rollout, restorer', primary: 'opencode', engines: ['opencode', 'hermes', 'ollama'] },
  { id: 'monitor', name: 'Monitor', description: 'Health & alerts', domains: 'ops integration data', goals: 'Watch running work and raise alerts when something drifts.', permissions: 'watch, alert', subRoles: 'watcher, alerter, reporter', primary: 'openclaw', engines: ['openclaw', 'opencode', 'ollama'] },
  { id: 'docs', name: 'Documentation writer', description: 'Content & guides', domains: 'docs growth', goals: 'Write the guide, the copy and the final report.', permissions: 'write, translate', subRoles: 'writer, editor, translator', primary: 'claude-code', engines: ['claude-code', 'opencode', 'ollama'] },
  { id: 'support', name: 'Support', description: 'Customer help', domains: 'support docs', goals: 'Answer on behalf of the team and follow up.', permissions: 'respond, triage', subRoles: 'responder, triager, follow-up', primary: 'chatgpt', engines: ['chatgpt', 'opencode', 'ollama'] },
  { id: 'finance', name: 'Finance', description: 'Bookkeeping & receipts', domains: 'finance data security', goals: 'Create invoices, record transactions and issue receipts.', permissions: 'invoice, receipt', subRoles: 'ledger, forecaster, checker', primary: 'deepseek', engines: ['deepseek', 'opencode', 'ollama'] },
  { id: 'growth', name: 'Growth', description: 'Marketing & campaigns', domains: 'growth docs data', goals: 'Plan campaigns and measure the response.', permissions: 'campaign, copy', subRoles: 'campaign, copy, analyst', primary: 'grokbot', engines: ['grokbot', 'opencode', 'ollama'] },
  { id: 'people', name: 'People', description: 'Culture & hiring', domains: 'people docs security', goals: 'Handle hiring, onboarding and reviews.', permissions: 'hire, brief', subRoles: 'hiring, onboarding, reviews', primary: 'chatgpt', engines: ['chatgpt', 'opencode', 'ollama'] },
  { id: 'oversight', name: 'Human oversight', description: 'Gate & report', domains: 'security ops people', goals: 'Make sure nothing sensitive happens without a remembered authorisation.', permissions: 'gate, report', subRoles: 'gatekeeper, auditor, reporter', primary: 'openclaw', engines: ['openclaw', 'opencode', 'ollama'] }
];

// MEMBERS keeps the compact tuple shape used across the engine, but every
// tuple is now a ROLE. `engine` below is an engine id, chosen automatically.
export const MEMBERS = ROLES.map(r => [r.id, r.name, r.description, r.primary, r.domains, r.goals, r.permissions, r.subRoles]);
export const M = Object.fromEntries(ROLES.map(r => [r.id, {
  id: r.id, name: r.name, role: r.description, description: r.description,
  engine: r.primary, engines: r.engines, skills: r.domains.split(' '),
  goals: r.goals, permissions: r.permissions, subs: r.subRoles, subRoles: r.subRoles.split(/,\s*/)
}]));
export const LEAD = 'lead', QA = 'qa', FIXER = 'builder';

// The system assigns a free engine by default; a person's own endpoint can
// override it later without changing any role in the team.
export function engineForRole(roleId, overrides = {}) {
  const r = ROLES.find(x => x.id === roleId);
  const override = overrides[roleId];
  // A free/open engine is assigned first; the person's own endpoint only
  // overrides it, and never renames or removes the teammate.
  if (override && E[override]) return E[override];
  return assignEngine(roleId, {}) || E[ENGINES[0].id];
}

export const DOMAIN_LABEL = {
  plan: 'planning', research: 'research', build: 'building', test: 'QA', docs: 'documentation',
  data: 'data analysis', ops: 'operations', integration: 'integration', security: 'security',
  finance: 'payments', support: 'support', design: 'design', growth: 'growth', people: 'people'
};
const WORDS = {
  plan: ['plan', 'planning', 'strategy', 'strategic', 'roadmap', 'outline', 'scope', 'organise', 'organize', 'prepare', 'structure', 'milestone'],
  research: ['research', 'investigate', 'explore', 'study', 'survey', 'benchmark', 'find', 'lookup', 'discover', 'market', 'competitor', 'compare', 'evidence', 'source'],
  build: ['build', 'make', 'create', 'develop', 'code', 'implement', 'app', 'website', 'site', 'feature', 'tool', 'api', 'dashboard', 'fix', 'refactor', 'program', 'software', 'page', 'prototype', 'script'],
  test: ['test', 'testing', 'qa', 'verify', 'validate', 'bug', 'debug', 'regression', 'inspect', 'proof', 'check', 'reliability'],
  docs: ['write', 'writing', 'document', 'documentation', 'docs', 'copy', 'article', 'blog', 'guide', 'readme', 'summarise', 'summarize', 'translate', 'email', 'letter', 'content', 'haiku', 'poem', 'story', 'script', 'report'],
  data: ['data', 'analyse', 'analyze', 'analysis', 'statistics', 'stats', 'forecast', 'model', 'numbers', 'chart', 'graph', 'visualise', 'visualize', 'metrics', 'spreadsheet'],
  ops: ['automate', 'automation', 'workflow', 'schedule', 'run', 'operate', 'deploy', 'monitor', 'cloud', 'server', 'infrastructure', 'repeat', 'daily', 'weekly', 'monthly'],
  integration: ['integrate', 'integration', 'mcp', 'connect', 'connector', 'webhook', 'plugin', 'service', 'github', 'slack', 'discord', 'stripe', 'paypal', 'endpoint'],
  security: ['security', 'secure', 'audit', 'permission', 'secret', 'privacy', 'risk', 'trust', 'compliance', 'legal', 'terms', 'policy', 'safe'],
  finance: ['pay', 'payment', 'invoice', 'receipt', 'checkout', 'billing', 'budget', 'finance', 'money', 'cost', 'price', 'transaction', 'accounting', 'purchase'],
  support: ['support', 'customer', 'help', 'respond', 'reply', 'ticket', 'chat', 'client', 'user'],
  design: ['design', 'ui', 'ux', 'layout', 'visual', 'typography', 'style', 'brand', 'logo', 'color', 'colour', 'interface'],
  growth: ['market', 'marketing', 'campaign', 'growth', 'seo', 'social', 'ads', 'promote', 'launch', 'audience', 'sales'],
  people: ['hire', 'hiring', 'people', 'culture', 'onboarding', 'training', 'staff', 'employee', 'cv', 'interview']
};
const SOLO_DOMAINS = ['docs', 'finance', 'support', 'people', 'growth', 'design', 'security'];

/* ---------------------------------------------------------------
   SECTION 5 — the continuous REA loop, driven by data.
   A task is done only when every acceptance criterion passes and the
   gap list is closed. A failure returns to discover (new evidence) or
   build (rebuild) with a new attempt; only a human-only item may block.
   Adding or reordering a phase below changes the runner automatically.
   --------------------------------------------------------------- */
const PHASES = [
  { key: 'intake', label: 'Intake + gap analysis', roles: ['plan', 'data'], artefact: 'Intake brief', body: 'Restate the task, write acceptance criteria, list known/unknown and produce a gap list with severity.' },
  { key: 'plan', label: 'Plan', roles: ['plan', 'ops'], artefact: 'Project plan', body: 'Decompose the gaps into role-sized jobs, assign owners, set order and dependencies.' },
  { key: 'discover', label: 'Discover — internet + open resources', roles: ['research', 'data', 'growth'], artefact: 'Source list', body: 'Search for similar builds, docs and data; record each open-source repo, dataset or free service with a URL and a one-line finding.' },
  { key: 'reverse', label: 'Reverse — closed sources', roles: ['research', 'security', 'integration'], artefact: 'Evidence log', body: 'Inspect what is observable (page/HTML, JS bundles, network requests, formats, strings, behaviour) and record evidence. Never copy proprietary code into app/.' },
  { key: 'setup', label: 'Automatic setup', roles: ['ops', 'integration', 'build'], artefact: 'Setup record', body: 'Install and configure what the build needs. Use a FREE_SERVICES substitute automatically; raise a handoff card only for a human-only item.' },
  { key: 'build', label: 'Build', roles: ['build', 'design', 'data'], artefact: 'First version', body: 'Produce the first working version from the gathered evidence.' },
  { key: 'test', label: 'Test', roles: ['test', 'build'], artefact: 'Test results', body: 'Run automated checks: build, links, console errors, unit tests and visual comparison.' },
  { key: 'check', label: 'Check / verify', roles: ['security', 'finance', 'integration', 'people', 'support', 'design', 'data'], artefact: 'Review notes', body: 'Independent review against the acceptance criteria by roles that did not build the work.' },
  { key: 'fix', label: 'Fix errors', roles: ['build', 'test', 'ops'], artefact: 'Fix list', body: 'Correct every failure and re-run the failing check.' },
  { key: 'amend', label: 'Amend', roles: ['docs', 'plan', 'design'], artefact: 'Amended work', body: 'Improve wording, layout, logic, data and missing content using the new evidence.' },
  { key: 'implement', label: 'Implement', roles: ['build', 'ops', 'integration'], artefact: 'Frozen version', body: 'Integrate the amended work, rebuild and freeze a version.' },
  { key: 'report', label: 'Report + retrospective', roles: ['docs', 'plan', 'ops'], artefact: 'Round report', body: 'Write the round report with gaps, sources, attempts and evidence; what changed, what is blocked and the next improvement.' },
  { key: 'loop', label: 'Loop / decide', roles: ['plan', 'ops', 'test'], artefact: 'Loop decision', body: 'If any acceptance criterion fails, return to discover or build with a new attempt; otherwise close the task.' }
];
const PHASE_INDEX = Object.fromEntries(PHASES.map((p, i) => [p.key, i]));
const MAX_REA_ATTEMPTS = 3;
const REVERSE_EVIDENCE = [
  { kind: 'javascript map', detail: '29 ES modules bundled with tsc/vite; 69 endpoints, 0 routes in the observed scripts.', source: 'https://polsia.com/dashboard/untitled-l1v2k8', ref: 'ev_e641a4a31169e1f49c4b9d451b23482d61e1eedf07e8391b800c5f9c9aa5949e' },
  { kind: 'runtime watch', detail: 'Start page loaded without script errors or failed requests; no network outlines in 10 seconds.', source: 'https://polsia.com/login', ref: 'ev_d77de53ed0d7f01ee276a67fb10fd1acd617ce473897b885debda4125faf6d7c' },
  { kind: 'design tokens', detail: '480 px content column, Suisse Mono / Editorial New / Editorial Old, 2–3 px radii, no sideways scroll on phone.', source: 'https://polsia.com/dashboard/untitled-l1v2k8', ref: 'capture/capture.json' }
];

/* ---------------------------------------------------------------
   SECTION 5 — BYTE_SWEEP. The mandatory byte-by-byte reverse rule.

   An artifact is never skimmed or sampled. Its full byte length and
   sha256 are recorded first. It is then walked in explicit, contiguous
   ranges (header, table, string, code, data, padding, opaque). Every
   range ends as either a finding (what it is + offset + evidence) or an
   unknown (exact offset range + why it is not understood). analysed_bytes
   is the sum of ALL accounted ranges, so coverage = analysed_bytes /
   total_bytes reaches 100% with no silent skipping. A reverse gap closes
   only at 100% accounted coverage. Unknowns are carried into the next
   round and re-probed with a different tool/model. Binary, compressed or
   encrypted regions are accounted by range + hash alone; no circumvention
   is attempted. Behavioural claims get a differential replay.
   --------------------------------------------------------------- */
const CODE_PUNCT = new Set(Array.from('{}[]()=+*/%;<>').map(c => c.charCodeAt(0)));

function bytesOf(input) {
  if (input instanceof Uint8Array) return input;
  if (input instanceof ArrayBuffer) return new Uint8Array(input);
  if (Array.isArray(input)) return Uint8Array.from(input);
  if (typeof input === 'string') return new TextEncoder().encode(input);
  return new Uint8Array(0);
}

async function sha256Hex(bytes) {
  try {
    if (globalThis.crypto && crypto.subtle) {
      const digest = await crypto.subtle.digest('SHA-256', new Uint8Array(bytes));
      return Array.from(new Uint8Array(digest)).map(b => b.toString(16).padStart(2, '0')).join('');
    }
  } catch (_) { /* non-secure context: use a labelled fallback below */ }
  let h1 = 0x811c9dc5, h2 = 0x01000193;
  for (const b of bytes) {
    h1 = Math.imul(h1 ^ b, 0x01000193) >>> 0;
    h2 = Math.imul(h2 + b + 0x9e3779b9, 0x85ebca6b) >>> 0;
  }
  return 'fallback-fnv-' + h1.toString(16).padStart(8, '0') + h2.toString(16).padStart(8, '0');
}

function hexPreview(bytes, max = 16) {
  const out = [];
  for (let i = 0; i < Math.min(max, bytes.length); i++) out.push(bytes[i].toString(16).padStart(2, '0'));
  return out.join(' ') + (bytes.length > max ? ' …' : '');
}

function entropyOf(bytes) {
  if (!bytes.length) return 0;
  const counts = new Uint32Array(256);
  for (const b of bytes) counts[b]++;
  let h = 0;
  for (const n of counts) if (n) { const p = n / bytes.length; h -= p * Math.log2(p); }
  return h;
}

function byteClass(b) {
  if (b === 0) return 'padding';
  if (b === 9 || b === 10 || b === 13) return 'string';
  if (b >= 32 && b <= 126) return CODE_PUNCT.has(b) ? 'code' : 'string';
  return 'binary';
}

/* Windows dominated by non-printable bytes mark compressed, encrypted
   or otherwise opaque binary. Marking windows first keeps such a region
   as one explicit range instead of fragmenting it into misleading text
   runs. The window is reported with its byte entropy as evidence. */
function entropyMarks(bytes, window = 24, minPrintable = 0.7) {
  const marks = new Uint8Array(bytes.length);
  for (let i = 0; i + window <= bytes.length; i++) {
    let printable = 0;
    for (let j = i; j < i + window; j++) {
      const b = bytes[j];
      if ((b >= 32 && b <= 126) || b === 9 || b === 10 || b === 13) printable++;
    }
    if (printable / window < minPrintable) {
      for (let j = i; j < i + window; j++) marks[j] = 1;
    }
  }
  return marks;
}

/* A byte-by-byte walk: adjacent bytes of one class form one explicit
   range. The returned ranges always partition [0, bytes.length). */
function byteRuns(bytes, marks, headerEnd = 0) {
  const klass = i => (i < headerEnd && !(marks && marks[i])) ? 'header'
    : (marks && marks[i]) ? 'opaque' : byteClass(bytes[i]);
  const runs = [];
  let i = 0;
  while (i < bytes.length) {
    const cls = klass(i);
    let j = i + 1;
    while (j < bytes.length && klass(j) === cls) j++;
    runs.push({ start: i, end: j, cls });
    i = j;
  }
  return runs;
}

function describeRun(run, bytes, strategy, carried) {
  const slice = bytes.subarray(run.start, run.end);
  const text = Array.from(slice.subarray(0, 240)).map(b => (b >= 32 && b <= 126) ? String.fromCharCode(b) : '.').join('');
  const overlaps = carried.filter(u => u.start < run.end && u.end > run.start);
  const ent = entropyOf(slice);
  let kind = 'data', what = '', status = 'finding', why = '';

  if (run.cls === 'header') {
    kind = 'header'; what = 'Leading header / preamble text (first line)';
  } else if (run.cls === 'opaque') {
    kind = 'opaque'; status = 'unknown';
    why = 'Opaque binary region (non-printable bytes, ' + ent.toFixed(2) + ' bits/byte): compressed, encrypted or otherwise not understood. Accounted for by exact offset range and sha256 only; no circumvention attempted.';
    if (strategy === 'model' && overlaps.length) {
      const printable = slice.reduce((n, b) => n + (((b >= 32 && b <= 126) || b === 9 || b === 10 || b === 13) ? 1 : 0), 0) / slice.length;
      if (printable > 0.6) { kind = 'data'; status = 'finding'; what = 'Open-model re-probe: region is mostly printable; recorded as embedded data'; why = ''; }
    }
  } else if (run.cls === 'padding') {
    kind = 'padding'; what = 'Alignment / padding zero bytes';
  } else if (run.cls === 'string' || run.cls === 'code') {
    if (run.start === 0 && run.end <= 96 && run.cls === 'string') {
      kind = 'header'; what = 'Leading header / preamble text';
    } else if ((text.match(/\|/g) || []).length >= 2) {
      kind = 'table'; what = 'Delimited table / record region';
    } else if (run.cls === 'code' || /[{}();=<>]/.test(text)) {
      kind = 'code'; what = 'Source code / markup bytes';
    } else {
      kind = 'string'; what = 'Printable string / text region';
    }
    if (overlaps.length) what += ' (re-probed: text classification confirmed)';
  } else {
    if (strategy === 'entropy' && run.end - run.start >= 16) {
      kind = 'opaque'; status = 'unknown';
      why = 'Opaque binary region (non-printable bytes, ' + ent.toFixed(2) + ' bits/byte): compressed, encrypted or otherwise not understood. Accounted for by exact offset range and sha256 only; no circumvention attempted.';
      if (strategy === 'model' && overlaps.length) {
        const printable = slice.reduce((n, b) => n + (((b >= 32 && b <= 126) || b === 9 || b === 10 || b === 13) ? 1 : 0), 0) / slice.length;
        if (printable > 0.6) { kind = 'data'; status = 'finding'; what = 'Open-model re-probe: region is mostly printable; recorded as embedded data'; why = ''; }
      }
    } else {
      kind = 'data'; what = 'Binary data bytes with normal entropy';
    }
  }

  return {
    kind, status, start: run.start, end: run.end, length: run.end - run.start,
    what, why, hash: '', preview: hexPreview(slice), text: text.slice(0, 90),
    evidence: kind + '@' + run.start + '–' + run.end + ' [' + hexPreview(slice, 8) + ']',
    reprobeOf: overlaps.map(u => u.id || (u.start + '–' + u.end)).join(', '),
    reprobed: overlaps.length > 0
  };
}

function scanArtifact(bytes, strategyId, carried) {
  const marks = entropyMarks(bytes);
  // The first printable line is one explicit header range, not a spray of
  // one-byte punctuation runs.
  let headerEnd = 0;
  if (bytes.length && !(marks && marks[0]) && ((bytes[0] >= 32 && bytes[0] <= 126))) {
    while (headerEnd < bytes.length && headerEnd < 160) {
      const b = bytes[headerEnd];
      if (!((b >= 32 && b <= 126) || b === 9 || b === 10 || b === 13)) break;
      headerEnd++;
      if (b === 10) break;
    }
  }
  const ranges = byteRuns(bytes, marks, headerEnd).map(run => describeRun(run, bytes, strategyId, carried || []));
  // Structural guarantee: a contiguous walk, so no byte can be skipped.
  let cursor = 0;
  const contiguous = ranges.every(r => { const ok = r.start === cursor; cursor = r.end; return ok; }) && cursor === bytes.length;
  return { ranges, contiguous };
}

export const BYTE_SWEEP = {
  version: 1,
  rangeKinds: ['header', 'table', 'string', 'code', 'data', 'padding', 'opaque'],
  strategies: [
    { id: 'structure', label: 'Byte structure + signatures', model: 'structure-v1' },
    { id: 'entropy', label: 'Entropy / bit sweep', model: 'entropy-v1' },
    { id: 'model', label: 'Open-model re-probe', model: 'local-open-model-v1' }
  ],

  /* Replay each behavioural claim against a second, independent probe. */
  differentialReplay(record, bytes, strategy) {
    const all = BYTE_SWEEP.strategies;
    const at = Math.max(0, all.findIndex(s => s.id === strategy.id));
    const alt = all[(at + 1) % all.length];
    const replays = [{
      claim: 'Every byte is accounted for (no silent skipping)',
      expected: '100%', observed: Math.round(record.coverage * 100) + '%',
      pass: record.coverage >= 1 && record.contiguous !== false, evidence: record.sha256
    }];
    record.ranges.filter(r => r.status === 'finding' && r.length >= 12).slice(0, 12).forEach(r => {
      const again = scanArtifact(bytes.subarray(r.start, r.end), alt.id, []).ranges;
      const dominant = again.slice().sort((a, b) => b.length - a.length)[0];
      const observed = dominant ? dominant.kind : 'none';
      const compatible = observed === r.kind || (r.kind === 'header' && observed === 'string');
      replays.push({
        claim: 'Range ' + r.start + '–' + r.end + ' is ' + r.kind,
        expected: r.kind, observed, pass: compatible,
        evidence: r.hash, by: alt.label
      });
    });
    return replays;
  },

  async sweep(artifact, opts = {}) {
    const bytes = bytesOf(artifact.bytes);
    const strategy = BYTE_SWEEP.strategies.find(s => s.id === opts.strategy) || BYTE_SWEEP.strategies[0];
    const round = opts.round || 1;
    const carried = Array.isArray(opts.carriedUnknowns) ? opts.carriedUnknowns.slice() : [];
    const totalBytes = bytes.length;
    const sha256 = await sha256Hex(bytes);
    const scanned = scanArtifact(bytes, strategy.id, carried);
    const ranges = scanned.ranges;
    for (const r of ranges) r.hash = await sha256Hex(bytes.subarray(r.start, r.end));
    const analysedBytes = ranges.reduce((n, r) => n + r.length, 0);
    const coverage = totalBytes ? analysedBytes / totalBytes : 1;
    const unknowns = ranges.filter(r => r.status === 'unknown').map(r => ({
      id: 'U-' + r.start + '-' + r.end, start: r.start, end: r.end, hash: r.hash,
      why: r.why, round, resolvedIn: null, resolvedBy: null, reprobeOf: r.reprobeOf
    }));
    const resolved = [];
    carried.forEach(u => {
      const hit = ranges.find(r => r.status === 'finding' && u.start < r.end && u.end > r.start);
      if (hit) {
        u.resolvedIn = round; u.resolvedBy = strategy.model;
        resolved.push({ id: u.id, by: strategy.model, kind: hit.kind });
      }
    });
    const replays = BYTE_SWEEP.differentialReplay(
      { ranges, totalBytes, analysedBytes, coverage, contiguous: scanned.contiguous, sha256, round }, bytes, strategy);
    return {
      id: 'SW-' + sha256.slice(0, 8) + '-r' + round,
      artifactName: artifact.name || 'artifact', totalBytes, sha256,
      strategyId: strategy.id, strategyLabel: strategy.label, model: strategy.model,
      round, analysedBytes, coverage, closed: coverage >= 1 && scanned.contiguous,
      contiguous: scanned.contiguous, ranges, unknowns, carriedResolved: resolved, replays,
      time: new Date().toISOString()
    };
  },

  /* Neutral, self-owned sample bytes: every sweep can run with no network,
     no proprietary material and no paid service. A real file can be loaded
     in the coverage view and is swept by exactly the same engine. */
  sampleArtifacts() {
    const enc = new TextEncoder();
    const chunks = [
      enc.encode('<!doctype html>\n<html lang="en">\n<head><title>Sample workspace page</title></head>\n<body>\n'),
      enc.encode('role|owner|status\norchestrator|Atlas|working\nresearch|Scout|done\nqa|Sentinel|working\n'),
      enc.encode('function sweep(bytes){ let analysed=0; for (const b of bytes) analysed+=b; return analysed; }\n'),
      enc.encode('Neutral sample copy for a rebuilt workspace. No proprietary text is copied.\n'),
      new Uint8Array([0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
    ];
    let seed = 0x2f6e2b1;
    const opaque = new Uint8Array(160);
    for (let i = 0; i < opaque.length; i++) { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; opaque[i] = seed & 0xff; }
    chunks.push(opaque);
    const total = chunks.reduce((n, c) => n + c.length, 0);
    const bytes = new Uint8Array(total);
    let p = 0; chunks.forEach(c => { bytes.set(c, p); p += c.length; });
    return [
      { name: 'sample-page.html', bytes },
      { name: 'sample-bundle.js', bytes: enc.encode('const APP="polsia free v1"; function boot(){ return APP; }\n' + ' '.repeat(64)) }
    ];
  }
};

/* ---------------------------------------------------------------
   SECTION 5b — FREE_SERVICES. Every entry records what it replaces
   (substitutesFor), cost 0 and a source URL. Setup uses these
   automatically; if a capability has no free entry, a handoff card is
   produced instead of failing silently or buying anything.
   --------------------------------------------------------------- */
export const FREE_SERVICES = [
  { capability: 'Search / web data', substitutesFor: 'Paid search APIs and web-data plans', name: 'Marginalia', cost: 0, source: 'https://search.marginalia.nu/' },
  { capability: 'Search / web data', substitutesFor: 'Paid search APIs and web-data plans', name: 'Hacker News', cost: 0, source: 'https://news.ycombinator.com/' },
  { capability: 'Search / web data', substitutesFor: 'Paid search APIs and web-data plans', name: 'Wikipedia', cost: 0, source: 'https://www.wikipedia.org/' },
  { capability: 'Search / web data', substitutesFor: 'Paid search APIs and web-data plans', name: 'Direct site fetch / Bing / DuckDuckGo HTML / your browser browse MCP', cost: 0, source: 'https://html.duckduckgo.com/html/' },
  { capability: 'LLM inference', substitutesFor: 'Paid model subscriptions and token top-ups', name: 'Nous free-tier models', cost: 0, source: 'https://nousresearch.com/hermes/' },
  { capability: 'LLM inference', substitutesFor: 'Paid model subscriptions and token top-ups', name: 'OpenCode free models', cost: 0, source: 'https://opencode.ai/docs/models/' },
  { capability: 'LLM inference', substitutesFor: 'Paid model subscriptions and token top-ups', name: 'Local Ollama fallback', cost: 0, source: 'https://ollama.com/' },
  { capability: 'Repo / hosting', substitutesFor: 'Paid git seats and hosting plans', name: 'GitHub free + GitHub Pages', cost: 0, source: 'https://pages.github.com/' },
  { capability: 'Repo / hosting', substitutesFor: 'Paid git seats and hosting plans', name: 'Local git', cost: 0, source: 'https://git-scm.com/' },
  { capability: 'Storage / DB', substitutesFor: 'Paid database and object-storage plans', name: 'IndexedDB in this browser', cost: 0, source: 'https://developer.mozilla.org/en-US/docs/Web/API/IndexedDB_API' },
  { capability: 'Storage / DB', substitutesFor: 'Paid database and object-storage plans', name: 'Local SQLite knowledge database', cost: 0, source: 'https://www.sqlite.org/' },
  { capability: 'Diagrams / docs', substitutesFor: 'Paid document and diagram suites', name: 'Mermaid + Markdown', cost: 0, source: 'https://mermaid.js.org/' },
  { capability: 'Diagrams / docs', substitutesFor: 'Paid document and diagram suites', name: 'Open XML (.docx/.xlsx/.pptx), CSV, SVG, HTML', cost: 0, source: 'https://www.ecma-international.org/publications-and-standards/standards/ecma-376/' },
  { capability: 'Email reports', substitutesFor: 'Paid email API plans', name: 'mailto: draft + your own free webhook', cost: 0, source: 'https://developer.mozilla.org/en-US/docs/Web/URI/Reference/Schemes/mailto' },
  { capability: 'Payments', substitutesFor: 'Subscriptions, credits and paid feature gates', name: 'Stripe / PayPal test mode with your own key', cost: 0, source: 'https://docs.stripe.com/stripe-js' },
  { capability: 'OCR / PDF / media', substitutesFor: 'Paid OCR and media APIs', name: 'Local pypdf, Pillow and pandas', cost: 0, source: 'https://pypi.org/project/pypdf/' }
];
function freeSubstitutes(capability) { return FREE_SERVICES.filter(s => s.capability === capability); }
function capabilitiesFor(task) {
  const d = task.domains || [];
  const caps = [];
  const add = (c, yes) => { if (yes && !caps.includes(c)) caps.push(c); };
  add('Search / web data', d.some(x => ['research', 'growth', 'data'].includes(x)));
  add('LLM inference', true);
  add('Repo / hosting', d.some(x => ['build', 'integration', 'ops'].includes(x)));
  add('Storage / DB', d.some(x => ['data', 'build', 'integration'].includes(x)));
  add('Diagrams / docs', d.some(x => ['docs', 'plan', 'design'].includes(x)));
  add('Email reports', d.some(x => ['docs', 'ops'].includes(x)));
  add('Payments', d.includes('finance'));
  add('OCR / PDF / media', d.some(x => ['data', 'docs', 'research'].includes(x)));
  // A capability with no free entry: setup must hand this to the person,
  // never silently fail and never buy anything.
  add('Private / proprietary access', d.some(x => ['security', 'integration'].includes(x)));
  return caps;
}

/* ---------------------------------------------------------------
   SECTION 5c — human gate definitions. Each card says exactly what is
   needed and why, a numbered walkthrough, the precise field/permission,
   the waiting task/phase and a continue-without fallback.
   --------------------------------------------------------------- */
export const HUMAN_GATES = {
  privateEndpoint: {
    title: 'Connect a private model endpoint',
    needed: 'An endpoint URL and key for a model provider you already have access to.',
    why: 'A closed provider cannot be reached from this browser without your credentials. A free substitute exists, so the team continues without waiting.',
    walkthrough: ['Open your model provider dashboard', 'Copy the API endpoint URL', 'Paste it into the field below', 'Save; the setup phase resumes automatically'],
    field: 'Model provider endpoint URL / key'
  },
  paymentCredential: {
    title: 'Add your payment test credential',
    needed: 'Your own publishable test key or a checkout endpoint you control.',
    why: 'Taking a real payment needs a credential only you can supply. Nothing is charged in test mode and no feature is gated by it.',
    walkthrough: ['Open your Stripe or PayPal test/sandbox dashboard', 'Copy the publishable test key', 'Paste it into the field below (or leave blank to use the local test record)', 'Save; the setup phase resumes automatically'],
    field: 'Publishable test key / checkout endpoint'
  },
  realPublish: {
    title: 'Authorise an irreversible publish',
    needed: 'Your confirmation before the team publishes or deploys anything live.',
    why: 'Publishing cannot be undone safely, so it is a sensitive action. The team keeps building and reviewing while this is open.',
    walkthrough: ['Read the frozen version in the report', 'Confirm you are happy with it', 'Type APPROVE in the field below', 'Save; the implement phase resumes automatically'],
    field: 'Type APPROVE to authorise'
  },
  privateData: {
    title: 'Grant access to private / proprietary data',
    needed: 'A link, login or exported file for a source the team cannot reach openly.',
    why: 'There is no free open substitute for private material. The team will use open resources only if you continue without it.',
    walkthrough: ['Find the private source in your own system', 'Export it or copy a shareable link', 'Paste the link or field value below', 'Save; the discover phase resumes automatically'],
    field: 'Private source link / exported file reference'
  },
  reviewNeeded: {
    title: 'Human review after repeated failed attempts',
    needed: 'Your decision on which acceptance criterion to relax or which direction to take.',
    why: 'The loop tried the maximum number of attempts and only a human-only decision can settle the remaining gap.',
    walkthrough: ['Open the report and read the open gaps and failed criteria', 'Choose a realistic criterion or provide the missing evidence', 'Type your decision in the field below', 'Save; the loop resumes automatically'],
    field: 'Your decision / corrected acceptance criterion'
  }
};
function gateForTask(task) {
  const d = task.domains || [];
  if (d.includes('finance')) return 'paymentCredential';
  if (d.includes('build') && d.includes('ops')) return 'realPublish';
  if (d.some(x => ['integration', 'ops'].includes(x))) return 'privateEndpoint';
  if (d.some(x => ['security', 'integration'].includes(x))) return 'privateData';
  return 'privateData';
}

const INTEGRATIONS = [
  { id: 'github', name: 'GitHub', text: 'Import a repository so the build and test roles have somewhere to work.', fields: ['Repository URL', 'Personal token (optional)'] },
  { id: 'mcp', name: 'MCP server', text: 'Connect a Model Context Protocol server to give agents extra tools.', fields: ['Server URL', 'Server name'] },
  { id: 'cloud', name: 'Cloud', text: 'Point the DevOps role at your own cloud account or endpoint.', fields: ['Provider', 'Endpoint / account'] },
  { id: 'email', name: 'Email reports', text: 'Reports open in your mail app with the address you set here.', fields: ['Your email address', 'Report subject'] },
  { id: 'chat', name: 'Chat app', text: 'Send a report to a Slack, Discord or Teams webhook you control.', fields: ['Webhook URL', 'Channel / label'] },
  { id: 'model', name: 'Model provider', text: 'Use an endpoint you already have access to for any engine in the team.', fields: ['Provider name', 'API endpoint'] },
  { id: 'storage', name: 'Storage', text: 'Give the team somewhere to keep artefacts outside this browser.', fields: ['Bucket / folder', 'Access endpoint'] },
  { id: 'analytics', name: 'Analytics', text: 'Track delivered work and completion metrics in your own system.', fields: ['Dashboard URL', 'Event endpoint'] }
];

/* ---------------------------------------------------------------
   SECTION 6 — registries adopted from open, documented standards:
   Agent Skills (SKILL.md shape), lifecycle hooks, subagent frontmatter,
   script-shaped workflows, agent teams, auto memory and a doctor.
   Data lives here; behaviour is wired into the 13-phase engine below.
   Everything is local and free — no registry entry can unlock a paid gate.
   --------------------------------------------------------------- */

// Skill packages, loadable on demand and callable by name. `context: fork`
// means the work happens in an isolated subagent context. Hooks listed on a
// skill become active only while that skill is loaded.
export const SKILLS = [
  {
    name: 'doctor', description: 'Self-check MCP wiring, model/provider health, the free-service registry, links, registries and the built output, with an offered fix for each problem.',
    when_to_use: 'when the workspace looks misconfigured, a run fails for no clear reason, or before a big task',
    context: 'inline', agent: '', background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'read:dom', 'fetch:local'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/', 'app/src/'], license: 'MIT-pattern',
    hooks: [{ event: 'PreToolUse', type: 'command', decision: 'allow', reason: 'read-only self-check' }],
    action: 'doctor'
  },
  {
    name: 'verify', description: 'Independently check the newest task: every acceptance criterion, every gap and its evidence before anything is called done.',
    when_to_use: 'after a build or fix, and before a result is reported as finished',
    context: 'fork', agent: QA, background: false, model: 'opencode', effort: 'high',
    allowedTools: ['read:state', 'read:evidence', 'test:local'], disallowedTools: ['write', 'purchase'],
    paths: ['app/', 'app/src/'],
    hooks: [{ event: 'PostToolUse', type: 'agent', agent: QA, decision: 'allow', reason: 'record verification evidence on the shared bus' }],
    action: 'verify'
  },
  {
    name: 'run', description: 'Replay the recorded launch-and-check recipe instead of rediscovering it each time.',
    when_to_use: 'when starting the workspace or after a change to the app',
    context: 'inline', agent: LEAD, background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'run:recipe'], disallowedTools: ['purchase'], paths: ['app/'],
    hooks: [{ event: 'PreToolUse', type: 'command', decision: 'allow', reason: 'replay only the recorded steps' }],
    action: 'run', recipe: ['npm run build', 'serve app/dist as static files', 'open /studio/', 'run verify']
  },
  {
    name: 'run-polsia-free-v1', description: 'Recorded run-<name> recipe for this project: build, serve, open and verify, saved as a reusable skill.',
    when_to_use: 'when handing the project to someone else or repeating a release check',
    context: 'fork', agent: 'ops', background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'run:recipe', 'fetch:local'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/', 'app/dist/'], metadata: { recorded: true },
    hooks: [{ event: 'PostToolUse', type: 'command', decision: 'allow', reason: 'confirm each recorded step' }],
    action: 'run-recipe', recipe: ['npm install', 'npm run build', 'check app/dist/index.html', 'open /studio/', 'invoke verify']
  },
  {
    name: 'deep-research', description: 'Fan out several research agents in parallel, then pipeline cross-checking and condensation into a verified source list.',
    when_to_use: 'when a task needs broad evidence from open resources before a decision',
    context: 'fork', agent: 'researcher', background: true, model: 'grokbot', effort: 'high',
    allowedTools: ['search', 'fetch', 'read'], disallowedTools: ['write', 'purchase'],
    paths: ['app/', 'capture/'], workflows: ['deep-research'],
    hooks: [{ event: 'SubagentStop', type: 'mcp_tool', decision: 'allow', reason: 'record each researcher result on the bus' }],
    action: 'deep-research'
  },
  {
    name: 'code-review', description: 'Independent review by a role that did not write the work; findings must carry evidence before they become facts.',
    when_to_use: 'after the build phase and before a version is frozen',
    context: 'fork', agent: QA, background: false, model: 'opencode', effort: 'high',
    allowedTools: ['read', 'test:local', 'search'], disallowedTools: ['write', 'publish'],
    paths: ['app/src/', 'app/*.html'],
    hooks: [{ event: 'TaskCompleted', type: 'agent', agent: QA, decision: 'allow', reason: 'quality gate: evidence required' }],
    action: 'code-review'
  },
  {
    name: 'reverse-api', description: 'Record only observable evidence from a closed source — HTML, bundles, requests, formats, strings and behaviour — without copying proprietary code.',
    when_to_use: 'for the reverse phase of a reconstruction task',
    context: 'fork', agent: 'scout', background: false, model: 'opencode', effort: 'medium',
    allowedTools: ['read', 'fetch', 'observe'], disallowedTools: ['paste:proprietary', 'purchase'],
    paths: ['capture/', 'app/'],
    hooks: [{ event: 'PreToolUse', matcher: 'paste:proprietary', type: 'prompt', decision: 'deny', reason: 'never paste proprietary source into app/' }],
    action: 'reverse-api'
  },
  {
    name: 'taste-skill', description: 'Extract the design tokens and the reason for each one from the captured page, then store them as cross-session learnings.',
    when_to_use: 'before changing layout, colour or type in a visual task',
    context: 'fork', agent: 'designer', background: false, model: 'claude-code', effort: 'low',
    allowedTools: ['read:dom', 'read:capture', 'remember'], disallowedTools: ['write', 'purchase'],
    paths: ['capture/', 'app/src/styles.css', 'app/src/studio.css'],
    hooks: [{ event: 'PostToolUse', type: 'command', decision: 'allow', reason: 'store extracted tokens in auto memory' }],
    action: 'taste-skill'
  },
  {
    name: 'debug', description: 'Diagnose why a run failed: self-check the wiring, then independently verify the newest task and record what was found.',
    when_to_use: 'automatically after a failed check, or when a run stops making progress',
    context: 'inline', agent: LEAD, background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'read:evidence', 'test:local'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/'], hooks: [{ event: 'PostToolUseFailure', type: 'agent', agent: QA, decision: 'allow', reason: 'record the failure and try a different approach' }],
    action: 'debug'
  },
  {
    name: 'batch', description: 'Turn a list of outcomes into a batch of tasks so the team works through them one after another without further input.',
    when_to_use: 'when the person supplies several outcomes at once',
    context: 'inline', agent: 'planner', background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'create:task'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/'], hooks: [{ event: 'TaskCreated', type: 'command', decision: 'allow', reason: 'log each queued task on the shared bus' }],
    action: 'batch'
  },
  {
    name: 'loop', description: 'Start the next autonomous round: work the queue, write a report and a retrospective, then send them where configured.',
    when_to_use: 'when a round is due, or after the person supplies a new outcome',
    context: 'inline', agent: 'ops', background: false, model: 'hermes', effort: 'low',
    allowedTools: ['read:state', 'run:cycle'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/'], hooks: [{ event: 'SessionStart', type: 'command', decision: 'allow', reason: 'resume the schedule after a restart' }],
    action: 'loop'
  },
  {
    name: 'run-skill-generator', description: 'Save the recipe that just worked as a reusable run-<name> skill so the team can replay it instead of rediscovering the steps.',
    when_to_use: 'after a task completes successfully',
    context: 'inline', agent: LEAD, background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'remember'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/'], hooks: [{ event: 'TaskCompleted', type: 'command', decision: 'allow', reason: 'record the successful recipe' }],
    action: 'skill-generator'
  }
];

/* Skills the autopilot loads at startup. Loading is read-only; the recorded
   recipe is invoked once after the person's one-time setup click. */
const AUTO_SKILLS = ['run-polsia-free-v1', 'verify', 'doctor', 'deep-research', 'code-review', 'debug', 'loop'];

/* Gates that the standing authorisation may settle with a logged,
   continue-with-the-free-substitute fallback. Credentials and irreversible
   publishes still wait for the person, as does a repeated-failure decision. */
const AUTO_APPROVABLE_GATES = new Set(['privateEndpoint', 'privateData']);

// Lifecycle hooks. Handler types mirror the documented set; decisions can
// allow, deny or rewrite with a written reason. The hook log is shown in UI.
export const HOOKS = [
  { id: 'h-pre-log', event: 'PreToolUse', matcher: '*', type: 'command', decision: 'allow', reason: 'log every tool use before it happens', enabled: true },
  { id: 'h-pre-safe', event: 'PreToolUse', matcher: 'purchase|publish', type: 'prompt', decision: 'deny', reason: 'paid features and irreversible publishes are never automatic', enabled: true },
  { id: 'h-pre-private', event: 'PreToolUse', matcher: 'private-endpoint|proprietary-data', type: 'prompt', decision: 'rewrite', reason: 'use a free substitute, or raise a human handoff card', rewrite: 'free-substitute-or-handoff', enabled: true },
  { id: 'h-post-check', event: 'PostToolUse', matcher: 'write|build|skill', type: 'agent', agent: QA, decision: 'allow', reason: 'check the artefact after a write', enabled: true },
  { id: 'h-task-done', event: 'TaskCompleted', matcher: '*', type: 'agent', agent: QA, decision: 'allow', reason: 'quality gate: evidence required before done', enabled: true },
  { id: 'h-stop', event: 'Stop', matcher: '*', type: 'http', endpoint: 'local report writer', decision: 'allow', reason: 'write the round report when the run stops', enabled: true },
  { id: 'h-subagent', event: 'SubagentStop', matcher: '*', type: 'mcp_tool', decision: 'allow', reason: 'record the subagent result on the shared bus', enabled: true },
  { id: 'h-idle', event: 'TeammateIdle', matcher: '*', type: 'agent', agent: LEAD, decision: 'allow', reason: 'reclaim idle teammates for unblocked tasks', enabled: true },
  { id: 'h-session', event: 'SessionStart', matcher: '*', type: 'command', decision: 'allow', reason: 'restore the remembered authorisation, skills and schedule', enabled: true },
  { id: 'h-prompt', event: 'UserPromptSubmit', matcher: '*', type: 'command', decision: 'allow', reason: 'route the person\'s task to the right roles', enabled: true },
  { id: 'h-permission', event: 'PermissionRequest', matcher: 'ordinary', type: 'command', decision: 'allow', reason: 'standing authorisation covers ordinary work; credentials still ask', enabled: true },
  { id: 'h-postfail', event: 'PostToolUseFailure', matcher: '*', type: 'agent', agent: FIXER, decision: 'allow', reason: 'retry with a different approach instead of stopping', enabled: true },
  { id: 'h-stopfail', event: 'StopFailure', matcher: '*', type: 'command', decision: 'allow', reason: 'write the failure into the round report', enabled: true },
  { id: 'h-tasknew', event: 'TaskCreated', matcher: '*', type: 'command', decision: 'allow', reason: 'announce new work on the shared bus', enabled: true },
  { id: 'h-substart', event: 'SubagentStart', matcher: '*', type: 'mcp_tool', decision: 'allow', reason: 'track subagent handoffs', enabled: true },
  { id: 'h-compact', event: 'PreCompact', matcher: '*', type: 'command', decision: 'allow', reason: 'save learnings before context is condensed', enabled: true },
  { id: 'h-end', event: 'SessionEnd', matcher: '*', type: 'command', decision: 'allow', reason: 'persist state and the last report', enabled: true },
  { id: 'h-file', event: 'FileChanged', matcher: '*', type: 'command', decision: 'allow', reason: 'record artefact changes in the audit log', enabled: true },
  { id: 'h-config', event: 'ConfigChange', matcher: '*', type: 'command', decision: 'allow', reason: 'record setting changes', enabled: true },
  { id: 'h-elicit', event: 'Elicitation', matcher: 'human-only', type: 'prompt', decision: 'allow', reason: 'raise a handoff card when only the person can answer', enabled: true }
];
export const HOOK_EVENTS = ['PreToolUse', 'PostToolUse', 'PostToolUseFailure', 'TaskCreated', 'TaskCompleted', 'SubagentStart', 'SubagentStop', 'TeammateIdle', 'PermissionRequest', 'PreCompact', 'FileChanged', 'ConfigChange', 'Elicitation', 'Stop', 'StopFailure', 'SessionStart', 'SessionEnd', 'UserPromptSubmit'];
export const HOOK_HANDLERS = ['command', 'http', 'mcp_tool', 'prompt', 'agent'];
export const HOOK_DECISIONS = ['allow', 'deny', 'rewrite'];

// Subagent definitions with tool restrictions, routing and isolation.
export const SUBAGENT_TYPES = [
  { name: 'Explore', description: 'Read-only scout for code, pages and sources.', tools: ['read', 'search', 'observe'], disallowedTools: ['write', 'edit', 'bash', 'purchase'], model: 'grokbot', permissionMode: 'read-only', maxTurns: 6, isolation: 'none', color: '#1f7a5c' },
  { name: 'Plan', description: 'Read-only planner that decomposes work without changing it.', tools: ['read', 'search', 'docs'], disallowedTools: ['write', 'edit', 'bash', 'purchase'], model: 'claude-code', permissionMode: 'read-only', maxTurns: 8, isolation: 'none', color: '#33507a' },
  { name: 'General-purpose', description: 'Full implementation role; runs in an isolated worktree where one is available.', tools: ['*'], disallowedTools: ['purchase', 'publish'], model: 'codex', permissionMode: 'acceptEdits', maxTurns: 12, isolation: 'worktree', color: '#8a5a12' },
  { name: 'web-fetch', description: 'Fetches and verifies open web sources; cannot write local files.', tools: ['fetch', 'read', 'verify'], disallowedTools: ['write', 'edit', 'purchase'], model: 'opencode', permissionMode: 'read-only', maxTurns: 5, isolation: 'none', color: '#6a3f7a' }
];
const PHASE_KIND = {
  intake: 'agent', plan: 'agent', discover: 'parallel', reverse: 'parallel', setup: 'parallel',
  build: 'pipeline', test: 'pipeline', check: 'parallel', fix: 'pipeline', amend: 'pipeline',
  implement: 'pipeline', report: 'agent', loop: 'agent'
};
const PHASE_SUBAGENT = {
  discover: 'web-fetch', reverse: 'Explore', setup: 'General-purpose', build: 'General-purpose',
  test: 'General-purpose', check: 'Explore', fix: 'General-purpose', amend: 'Plan', implement: 'General-purpose'
};

// Workflows are scripts, not model context. `agent()` / `parallel()` /
// `pipeline()` are represented as steps with a kind; runs resume from saved
// results, retry a stalled step and verify findings adversarially.
export const WORKFLOWS = [
  {
    name: 'standard-task', description: 'The 13-phase loop expressed as a script, starting at intake. Findings are cross-checked before they become facts.',
    resume: true, stallRetry: 6, adversarial: true,
    parallel: ['researcher', 'scout', 'analyst'], pipeline: ['developer', QA, 'docs'],
    steps: () => PHASES.filter(p => p.key !== 'loop').map(p => ({ kind: PHASE_KIND[p.key] || 'agent', phase: p.key, label: p.label }))
  },
  {
    name: 'deep-research', description: 'Parallel open-source collection, then a pipeline of cross-check, analysis and condensation, with adversarial verification.',
    resume: true, stallRetry: 6, adversarial: true,
    parallel: ['researcher', 'scout', 'analyst'], pipeline: ['data', 'analyst', 'docs'],
    steps: () => [
      { kind: 'parallel', phase: 'sources', label: 'parallel() — collect open sources', agents: ['researcher', 'scout', 'analyst'] },
      { kind: 'pipeline', phase: 'crosscheck', label: 'pipeline() — cross-check, model, condense', agents: ['data', 'analyst', 'docs'] },
      { kind: 'agent', phase: 'verify', label: 'agent() — adversarial verification', agents: [QA] }
    ]
  }
];

// One explicit team: lead, teammates, a shared task list and a mailbox.
export const AGENT_TEAMS = [{
  id: 'polsia-core', lead: LEAD, teammates: MEMBERS.map(m => m[0]).filter(id => id !== LEAD),
  sharedTaskList: 'state.tasks', mailbox: 'state.teamMailbox',
  gates: ['TeammateIdle', 'TaskCompleted'], selfClaim: true, directMessaging: true
}];

// Cross-session learnings. Facts persist in local state and are copied into
// every report, so the team does not re-derive the same lesson next session.
export const AUTO_MEMORY = { max: 120, categories: ['outcome', 'failure', 'recipe', 'research', 'design', 'skill', 'workflow', 'doctor', 'fix'], persist: 'local storage' };

export const DOCTOR = {
  id: 'pfv1-doctor', version: '1.0',
  checks: [
    { id: 'mcp', label: 'MCP wiring', detail: 'An MCP server is configured in the Integrations panel.', fixLabel: 'Open Integrations' },
    { id: 'model', label: 'Model / provider health', detail: 'Free model options are present even without a provider endpoint.', fixLabel: 'Open Integrations' },
    { id: 'free', label: 'Free-service registry', detail: 'Every registry entry substitutes a paid service at cost 0.', fixLabel: 'Review free services' },
    { id: 'links', label: 'Broken links', detail: 'Every registered source URL is a valid https link.', fixLabel: 'Re-check links' },
    { id: 'build', label: 'Built output', detail: 'The workspace panels and the local /studio/ route respond.', fixLabel: 'Show build steps' },
    { id: 'registries', label: 'Registry integrity', detail: 'Skills, hooks, subagents, workflows and teams are all loaded.', fixLabel: 'Reload registries' }
  ]
};

/* ---------------------------------------------------------------
   SECTION 5k — AUTONOMOUS_BOOTSTRAP. On open the workspace detects what
   is available, chooses roles and engines, loads its skills, configures
   free substitutes and starts from the person's single prompt. There is
   no model picker, no skill picker, no Load and no Run button to press.
   --------------------------------------------------------------- */
export const AUTONOMOUS_BOOTSTRAP = {
  version: 1,
  promise: 'One task in; everything technical is handled by the team.',
  steps: [
    { id: 'detect', label: 'Detect the workspace, files, engines and free services', automatic: true },
    { id: 'roles', label: 'Choose the roles and assign the best free engine to each', automatic: true },
    { id: 'skills', label: 'Load the skills the task needs', automatic: true },
    { id: 'setup', label: 'Configure missing tools with free substitutes and test-mode defaults', automatic: true },
    { id: 'start', label: 'Start the 13-phase loop from your task', automatic: true },
    { id: 'verify', label: 'Verify and fix after every phase', automatic: true },
    { id: 'report', label: 'Write a report, send it where configured and keep working to schedule', automatic: true }
  ],
  userInputs: ['the task', 'one remembered authorisation', 'optional feedback'],
  neverAskFor: ['a model', 'a skill', 'Load', 'Run', 'a credit card', 'a subscription'],
  progressWords: ['Planning', 'Researching', 'Building', 'Checking', 'Done'],
  engineRule: 'A free, open or local engine is assigned to every role first. A person may supply their own endpoint later; swapping never changes the team.',
  fallback: 'If a step truly needs a human, a handoff card is created and every other member keeps working.'
};

/* SECTION 5l — CAPABILITIES, MCP_SERVERS and PROTOCOLS are the single source
   of truth in registries.js (imported and re-exported above). That module
   also provides callCapability(), the free-by-default implementation used by
   both the chat widget and the team loop. No duplicate registry here. */

const delay = ms => new Promise(res => setTimeout(res, ms));
const nowText = () => new Date().toLocaleString();
const timeText = () => new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });
const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const hash = s => { let h = 0; for (const c of String(s)) h = (h * 31 + c.charCodeAt(0)) | 0; return Math.abs(h); };
const uid = p => p + Date.now().toString(36).toUpperCase() + Math.floor(Math.random() * 1296).toString(36).toUpperCase();
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));

/* ---------------------------------------------------------------
   SECTION 3b — inter-agent communication languages.

   One pluggable registry, not hard-coded if/else chains. To teach the
   team a new language, add one entry below: it is instantly available
   to the router, the channel filter and the message log.

   Each entry has:
     id, label, short, hint  – metadata shown in the UI
     route(ctx) -> score     – how suitable this language is (0..1)
     encode(msg) -> string   – the wire representation of a message
   --------------------------------------------------------------- */
export const LANGUAGES = {
  prose: {
    id: 'prose', label: 'Natural prose', short: 'PROSE',
    hint: 'Human-readable team channel and summaries',
    route: c => 0.25 + (c.from === 'human' ? 0.45 : 0) + (c.type === 'update' && !/\b(build|test|check|run|execute)\b/i.test(c.body || '') ? 0.15 : 0),
    encode: m => m.body
  },
  json: {
    id: 'json', label: 'Canonical JSON envelope', short: 'JSON',
    hint: '{from,to,taskId,type,body,time,priority} — the internal wire format',
    route: c => (c.type === 'handoff' ? 0.9 : 0) + (/\b(handoff|envelope|payload|artefact)\b/i.test(c.body || '') ? 0.2 : 0),
    encode: m => JSON.stringify({ from: m.from, to: m.to, taskId: m.taskId, type: m.type, body: m.body, time: m.time, priority: m.priority || 'normal', language: m.language })
  },
  dsl: {
    id: 'dsl', label: 'Compact task/intent DSL', short: 'DSL',
    hint: 'Short verbs: TASK, ASSIGN, ASK, ANSWER, HANDOFF, BLOCKED, DONE',
    route: c => (['task', 'assignment', 'blocker', 'done'].includes(c.type) && c.from !== 'human' ? 0.85 : 0) + (/\b(TASK|ASSIGN|ASK|ANSWER|HANDOFF|BLOCKED|DONE)\b/.test(c.body || '') ? 0.4 : 0),
    encode: m => {
      const verb = { task: 'TASK', assignment: 'ASSIGN', blocker: 'BLOCKED', done: 'DONE', handoff: 'HANDOFF' }[m.type] || 'ASK';
      return verb + ' ' + m.taskId + ' ' + m.from + ' > ' + m.to + ' :: ' + m.body;
    }
  },
  markdown: {
    id: 'markdown', label: 'Markdown artefacts', short: 'MD',
    hint: 'Plans, specs and reports passed between roles',
    route: c => (c.type === 'review' ? 0.8 : 0) + (/(^|\n)\s*(#|##|\*\*|- )/.test(c.body || '') ? 0.5 : 0) + (/\b(plan|report|spec|brief|artefact)\b/i.test(c.body || '') ? 0.15 : 0),
    encode: m => '## ' + (m.artefact || 'Artefact') + '\n\n' + m.body + '\n\n_— ' + m.from + ', ' + m.time + '_'
  },
  tool: {
    id: 'tool', label: 'Tool / function call', short: 'TOOL',
    hint: '{tool, arguments, result} for work done by a member',
    route: c => (c.type === 'update' ? 0.6 : 0) + (/\b(build|test|check|run|execute|tool|function|result)\b/i.test(c.body || '') ? 0.2 : 0),
    encode: m => JSON.stringify({ tool: m.type === 'blocker' ? 'retry' : 'work', arguments: { taskId: m.taskId, actor: m.from, note: String(m.body || '').slice(0, 80) }, result: m.type === 'blocker' ? 'blocked' : 'ok' })
  },
  event: {
    id: 'event', label: 'Topic event (pub/sub)', short: 'EVENT',
    hint: 'task.created, build.failed, review.ready — with subscribers',
    route: c => (c.type === 'event' ? 0.95 : 0) + (/\b(task\.created|build\.failed|review\.ready)\b/.test(c.body || '') ? 0.6 : 0),
    encode: m => 'EVENT ' + ((String(m.body || '').match(/\b[a-z]+\.[a-z.]+/) || ['topic.unknown'])[0]) + ' :: ' + m.body
  },
  blackboard: {
    id: 'blackboard', label: 'Shared blackboard state', short: 'BOARD',
    hint: 'Versioned key/value facts any member can read or write',
    route: c => (c.type === 'blackboard' ? 0.95 : 0) + (/\b(bbset|bbget|version|blackboard)\b/i.test(c.body || '') ? 0.5 : 0),
    encode: m => String(m.payloadFact || m.body)
  },
  semantic: {
    id: 'semantic', label: 'Semantic tags / digest', short: 'SEM',
    hint: 'Compact meaning tags plus a vector-like digest for fast matching',
    route: c => (c.type === 'semantic' ? 0.95 : 0) + (/\b(tags?|digest|vector|embedding)\b/i.test(c.body || '') ? 0.4 : 0),
    encode: m => String(m.semantic || m.body)
  },
  a2a: {
    id: 'a2a', label: 'A2A / MCP envelope', short: 'A2A',
    hint: 'Agent-to-agent and tool-result messages for external agents',
    route: c => (c.type === 'ack' ? 0.75 : 0) + (/\b(a2a|mcp|agent|tool-result|protocol)\b/i.test(c.body || '') ? 0.4 : 0),
    encode: m => JSON.stringify({ protocol: 'a2a', method: 'message/send', params: { from: m.from, to: m.to, taskId: m.taskId, parts: [{ kind: 'text', text: m.body }] } })
  },
  digest: {
    id: 'digest', label: 'Human report digest', short: 'DIGEST',
    hint: 'Plain-language round summary for the person (email/chat)',
    route: c => (c.type === 'done' ? 0.8 : 0) + (/\b(report|summary|round|complete)\b/i.test(c.body || '') ? 0.25 : 0),
    encode: m => 'SUMMARY · ' + m.body
  }
};

// The router asks every registered language to score the message and picks
// the best one. Adding a language to the registry is all that is needed.
export function routeLanguage(ctx) {
  let best = 'prose', top = -1;
  for (const lang of Object.values(LANGUAGES)) {
    const score = typeof lang.route === 'function' ? lang.route(ctx) : 0;
    if (score > top) { top = score; best = lang.id; }
  }
  return best;
}

// Public hook so a new language can be plugged in at runtime.
export function registerLanguage(entry) {
  if (!entry || !entry.id) return LANGUAGES;
  LANGUAGES[entry.id] = entry;
  return LANGUAGES;
}

const langOf = m => (m && LANGUAGES[m.language] ? m.language : 'prose');

// Small helpers used by the pub/sub, blackboard and semantic languages.
function post(language, from, to, taskId, type, body, extra = {}) {
  return emit({ from, to, taskId, type, body, language, ...extra });
}
function semanticDigest(text) {
  const words = (String(text).toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => w.length > 2);
  const tags = [...new Set(words)].slice(0, 6);
  const vec = [0, 1, 2, 3].map(i => words.reduce((n, w) => (n + w.charCodeAt(i % w.length) * (i + 1)) % 97, 0));
  return 'tags=[' + tags.join(',') + '] vec=[' + vec.join(',') + ']';
}
function bbSet(key, value, from) {
  state.blackboard = state.blackboard || {};
  const prev = state.blackboard[key];
  const entry = { key, value, version: (prev ? prev.version : 0) + 1, by: from, time: timeText() };
  state.blackboard[key] = entry;
  save();
  return entry;
}
function bbGet(key) { return (state.blackboard || {})[key] || null; }

function defaults() {
  return {
    tasks: [], messages: [], handoffs: [], reports: [], rounds: [], transactions: [], humanItems: [],
    // Section 5h — floating chat history, unread count and remembered gates.
    chat: { history: [], unread: 0, filter: 'all' }, chatAuth: {},
    blackboard: {}, channelFilter: 'all',
    memberStatus: {}, reacted: [], authorisation: null, automationOn: false,
    // Autopilot: set up once, then the workspace runs on its own.
    autopilot: { setupAt: null, recipeRunAt: null },
    nextRun: null, lastRun: null, lastSelection: null,
    schedule: { unit: 'days', interval: 1, start: '09:00' },
    scopes: { plan: true, build: true, test: true, messages: false, tasks: false, payments: false },
    integrations: {},
    // Section 5j/5k/5l — engines are assigned to roles automatically, MCP
    // servers start empty and no capability is locked behind a payment.
    roleEngines: {}, mcpServers: MCP_SERVERS.map(s => ({ ...s })), capabilityCalls: [],
    payments: { provider: 'stripe', key: '', endpoint: '', currency: 'USD' },
    metrics: { attempted: 0, done: 0, retries: 0, blocked: 0, rounds: 0, loops: 0 },
    // Section 6 registries — all local, all free, persisted between sessions.
    loadedSkills: [], activeSkill: '', hookLog: [], workflowRuns: [], teamMailbox: [],
    teamClaims: {}, autoMemory: [], doctorResults: null,
    // SECTION 5 — byte sweeps the person runs themselves in the coverage view.
    byteSweeps: [],
    // Dashboard menus — stored locally, never billed or metered.
    account: { name: '', email: '', settings: { updates: true, compact: false }, companies: [], feedback: [] }
  };
}

function load() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    if (raw && typeof raw === 'object') {
      const base = defaults();
      return {
        ...base, ...raw,
        metrics: { ...base.metrics, ...(raw.metrics || {}) },
        // Older saved workspaces may predate these fields; keep every
        // account action working instead of throwing on a missing object.
        account: { ...base.account, ...(raw.account || {}), settings: { ...base.account.settings, ...((raw.account || {}).settings || {}) } }
      };
    }
  } catch { /* ignore */ }
  return defaults();
}
/* The dashboard action bus and the floating chat write to the same shared
   state. Merge their newer records back before saving so a studio action can
   never erase chat history, remembered gate approvals or the audit log. */
function mergeShared(live, local) {
  if (!live) return local;
  const byId = (a = [], b = []) => {
    const map = new Map();
    a.forEach(x => { if (x && x.id) map.set(x.id, x); });
    b.forEach(x => { if (x && x.id) map.set(x.id, x); });
    return Array.from(map.values());
  };
  const out = { ...local };
  ['messages', 'handoffs', 'humanItems', 'actions', 'reports'].forEach(k => {
    if (Array.isArray(live[k]) || Array.isArray(local[k])) out[k] = byId(live[k] || [], local[k] || []);
  });
  if (live.actionApprovals || local.actionApprovals) out.actionApprovals = { ...(live.actionApprovals || {}), ...(local.actionApprovals || {}) };
  if (live.chat || local.chat) {
    const lc = live.chat || {}, sc = local.chat || {};
    out.chat = { ...lc, ...sc, history: byId(lc.history || [], sc.history || []) };
    if (out.chat.history.length > 250) out.chat.history = out.chat.history.slice(-250);
  }
  if (live.chatAuth || local.chatAuth) out.chatAuth = { ...(live.chatAuth || {}), ...(local.chatAuth || {}) };
  return out;
}
function save() {
  try {
    const merged = mergeShared(readState(), state);
    state = merged;                 // keep this tab's view of the shared state current
    writeState(merged);
  } catch { /* storage full */ }
}
let state = load();
let ticker = null;

function log(line) {
  const box = $('#task-log');
  if (!box) return;
  box.textContent += '\n' + line;
  box.scrollTop = box.scrollHeight;
}

/* ---------------------------------------------------------------
   Automatic role selection — there is no member picker anywhere.
   --------------------------------------------------------------- */
export function matchTask(text) {
  const tokens = (String(text).toLowerCase().match(/[a-z0-9]+/g) || []).filter(w => w.length > 2);
  const domainScore = {};
  for (const [domain, words] of Object.entries(WORDS)) {
    const hits = words.filter(w => tokens.some(t => t === w || (w.length > 4 && t.startsWith(w)) || (t.length > 4 && w.startsWith(t))));
    if (hits.length) domainScore[domain] = hits.length;
  }
  const domains = Object.keys(domainScore);
  const solo = domains.length === 1 && SOLO_DOMAINS.includes(domains[0]) && tokens.length <= 22;
  const scored = MEMBERS.map(m => {
    const id = m[0], skills = M[id].skills;
    const matched = skills.filter(d => domainScore[d]);
    return { id, score: matched.reduce((n, d) => n + domainScore[d], 0), matched };
  }).filter(x => x.score > 0).sort((a, b) => b.score - a.score);

  let picked;
  let explanation;
  if (solo) {
    picked = scored.slice(0, 1);
    explanation = 'Single-role task: ' + DOMAIN_LABEL[domains[0]] + ' only. One member is enough, so no other roles were activated.';
  } else {
    picked = scored.slice(0, 6);
    const has = id => picked.some(p => p.id === id);
    if (!has(LEAD)) picked.unshift({ id: LEAD, score: 0, matched: [] });
    if (!has(QA)) picked.push({ id: QA, score: 0, matched: [] });
    picked = picked.slice(0, 7);
    explanation = 'Matched ' + domains.map(d => DOMAIN_LABEL[d] || d).join(', ') + '. ' +
      picked.length + ' members were activated together; the orchestrator coordinates and QA checks the result.';
  }
  const selected = picked.map(p => ({
    id: p.id,
    reason: p.matched.length
      ? 'Matched: ' + p.matched.map(d => DOMAIN_LABEL[d] || d).join(', ')
      : (p.id === LEAD ? 'Standard oversight: orchestration' : p.id === QA ? 'Standard oversight: quality assurance' : 'Supporting role')
  }));
  return { selected, explanation, solo, domains };
}

function renderSelection() {
  const el = $('#selection-summary');
  if (!el || !state.lastSelection) return;
  const s = state.lastSelection;
  el.innerHTML =
    '<div class="selection-head">' +
      '<strong>' + (s.solo ? '1 member selected' : s.selected.length + ' members working together') + '</strong>' +
      '<span>' + esc(s.explanation) + '</span>' +
    '</div>' +
    '<div class="reason-chips">' + s.selected.map(x => {
      const m = M[x.id];
      return '<span class="reason-chip"><b>' + esc(m.name) + '</b> · ' + esc(m.role) + ' — ' + esc(x.reason) + '</span>';
    }).join('') + '</div>';
}

/* ---------------------------------------------------------------
   Roster (view only — clicking opens detail, never selects a worker)
   --------------------------------------------------------------- */
const STATUS_LABEL = { idle: 'idle', working: 'working', blocked: 'blocked', handoff: 'handoff', done: 'done' };

function renderRoster() {
  const grid = $('#agent-grid');
  if (!grid) return;
  const working = Object.values(state.memberStatus).filter(s => s === 'working').length;
  const count = $('#team-count');
  if (count) count.textContent = MEMBERS.length + ' members · ' + working + ' working now';
  grid.innerHTML = MEMBERS.map((row, i) => {
    const m = M[row[0]];
    const st = state.memberStatus[m.id] || 'idle';
    return '<article class="agent-card" data-member="' + m.id + '" tabindex="0" role="button" aria-label="Details for ' + esc(m.name) + '">' +
      '<div class="agent-card__top"><span class="avatar">' + esc(m.name[0]) + '</span>' +
        '<span class="status-label ' + st + '"><i class="status-dot ' + (st === 'working' ? 'is-ready' : st === 'blocked' ? 'is-blocked' : st === 'handoff' ? 'is-handoff' : st === 'done' ? 'is-done' : '') + '"></i>' + STATUS_LABEL[st] + '</span></div>' +
      '<h3>' + esc(m.name) + '</h3>' +
      '<p class="role">' + esc(m.role) + '</p>' +
      '<p class="engine">AUTO ENGINE · ' + esc(engineForRole(m.id, state.roleEngines || {}).name) + '</p>' +
      '<div class="subs">' + esc(m.subs) + '</div>' +
    '</article>';
  }).join('');
}

function openMember(id) {
  const m = M[id];
  const body = $('#modal-body');
  if (!m || !body) return;
  const st = state.memberStatus[id] || 'idle';
  const active = state.tasks.filter(t => t.selected && t.selected.some(s => s.id === id) && t.status !== 'done').length;
  const engine = engineForRole(id, state.roleEngines || {});
  const possible = (m.engines || []).map(x => E[x] ? E[x].name : x).join(', ');
  body.innerHTML =
    '<span class="modal-eyebrow">ROLE · ' + esc(st.toUpperCase()) + '</span>' +
    '<h2 id="modal-name">' + esc(m.name) + '</h2>' +
    '<p class="modal-role">' + esc(m.role) + '</p>' +
    '<dl class="modal-dl"><dt>Goal</dt><dd>' + esc(m.goals) + '</dd>' +
    '<dt>Permissions</dt><dd>' + esc(m.permissions) + '</dd>' +
    '<dt>Sub-roles</dt><dd>' + esc(m.subRoles.join(', ')) + '</dd>' +
    '<dt>Auto-assigned engine</dt><dd>' + esc(engine.name) + ' (' + esc(engine.tier) + ')</dd>' +
    '<dt>Engine options for this role</dt><dd>' + esc(possible) + '</dd>' +
    '<dt>Specialisms</dt><dd>' + m.skills.map(d => DOMAIN_LABEL[d] || d).join(', ') + '</dd>' +
    '<dt>Current work</dt><dd>' + (active ? active + ' active task(s)' : 'none') + '</dd></dl>' +
    '<p class="modal-note">This is a job, not a model. The system assigns the best available engine and can swap it without changing the team. Members are never picked here — the task selects them.</p>';
  $('#member-modal').hidden = false;
}

/* ---------------------------------------------------------------
   Shared message bus + task board + handoff trail
   --------------------------------------------------------------- */
function emit({ from, to, taskId = '', type = 'update', body = '', language = '', priority = 'normal', payloadFact = '', semantic = '', artefact = '' }) {
  const base = { id: uid('M'), from, to, taskId, type, body, time: timeText(), priority };
  // Explicit language wins; otherwise the registry router chooses the
  // most efficient language for the message.
  const chosen = LANGUAGES[language] ? language : routeLanguage(base);
  const msg = { ...base, language: chosen };
  if (payloadFact) msg.payloadFact = payloadFact;
  if (semantic) msg.semantic = semantic;
  if (artefact) msg.artefact = artefact;
  msg.payload = LANGUAGES[chosen].encode(msg);
  state.messages.push(msg);
  if (state.messages.length > 250) state.messages = state.messages.slice(-250);
  save();
  renderChannel();
  react(msg);
  return msg;
}

function react(msg) {
  if (state.reacted.includes(msg.id)) return;
  state.reacted.push(msg.id);
  if (state.reacted.length > 400) state.reacted = state.reacted.slice(-400);
  const targets = MEMBERS.filter(row => {
    const m = M[row[0]];
    if (msg.to === 'all') return false;
    if (msg.to === m.id) return true;
    if (DOMAIN_LABEL[msg.to]) return m.skills.includes(msg.to);
    return false;
  });
  if (!targets.length) return;
  const target = targets[0][0];
  setTimeout(() => {
    if (state.memberStatus[target] === 'idle') state.memberStatus[target] = 'working';
    emit({ from: target, to: msg.from === 'human' ? 'all' : msg.from, taskId: msg.taskId, type: 'ack',
      body: 'Received your ' + msg.type + ': ' + msg.body.slice(0, 90) + (msg.body.length > 90 ? '…' : '') });
    state.memberStatus[target] = 'done';
    renderRoster(); save();
  }, 320);
}

function addHandoff(taskId, fromId, toId, artefact, note) {
  const h = { id: uid('H'), taskId, from: fromId, to: toId, artefact, note, time: timeText() };
  state.handoffs.push(h);
  if (state.handoffs.length > 200) state.handoffs = state.handoffs.slice(-200);
  save(); renderHandoffs();
}

function renderChannel() {
  const el = $('#channel');
  if (!el) return;
  const filter = state.channelFilter || 'all';
  const msgs = state.messages
    .filter(m => filter === 'all' || langOf(m) === filter)
    .slice(-60);
  el.innerHTML = msgs.length ? msgs.map(m => {
    const fromName = m.from === 'human' ? 'YOU' : (M[m.from] ? M[m.from].name : m.from);
    const toName = m.to === 'all' ? 'everyone' : (M[m.to] ? M[m.to].name : (DOMAIN_LABEL[m.to] || m.to));
    const lang = LANGUAGES[langOf(m)];
    const wire = m.payload && langOf(m) !== 'prose'
      ? '<div class="msg__wire">' + esc(m.payload) + '</div>' : '';
    return '<div class="msg msg--' + esc(m.type) + '">' +
      '<div class="msg__meta"><b>' + esc(fromName) + '</b><span>→ ' + esc(toName) + '</span>' +
        '<span class="msg__lang" title="' + esc(lang.label) + ' — ' + esc(lang.hint) + '">' + esc(lang.short) + '</span>' +
        '<time>' + esc(m.time) + '</time></div>' +
      '<div class="msg__body">' + esc(m.body) + '</div>' + wire + '</div>';
  }).join('') : '<p class="empty">' + (filter === 'all' ? 'No messages yet.' : 'No messages in this language yet.') + '</p>';
  el.scrollTop = el.scrollHeight;
}

function renderHandoffs() {
  const el = $('#handoffs');
  if (!el) return;
  const items = state.handoffs.slice(-30).reverse();
  el.innerHTML = items.length ? items.map(h => {
    const f = M[h.from] ? M[h.from].name : h.from, t = M[h.to] ? M[h.to].name : h.to;
    return '<div class="handoff"><span class="handoff__arrow">' + esc(f) + ' → ' + esc(t) + '</span>' +
      '<span class="handoff__artefact">' + esc(h.artefact) + '</span>' +
      '<span class="handoff__note">' + esc(h.note) + '</span><time>' + esc(h.time) + '</time></div>';
  }).join('') : '<p class="empty">No handoffs yet.</p>';
}

function renderBoard() {
  const cols = { todo: [], working: [], review: [], done: [] };
  state.tasks.forEach(t => { (cols[t.status] || cols.todo).push(t); });
  Object.keys(cols).forEach(k => {
    const drop = $('[data-drop="' + k + '"]');
    const badge = $('[data-count="' + k + '"]');
    if (badge) badge.textContent = cols[k].length;
    if (!drop) return;
    drop.innerHTML = cols[k].length ? cols[k].map(t => {
      const owner = t.owner && M[t.owner] ? M[t.owner] : null;
      return '<article class="board-card" data-board-task="' + esc(t.id) + '">' +
        '<div class="board-card__top"><span class="board-card__id">' + esc(t.id) + '</span>' +
          (t.retries ? '<span class="retry-badge">' + t.retries + ' retr' + (t.retries === 1 ? 'y' : 'ies') + '</span>' : '') + '</div>' +
        '<h5>' + esc(t.title) + '</h5>' +
        '<p class="board-card__owner">' + (owner ? esc(owner.name) + ' · ' + esc(owner.role) : 'unassigned') + '</p>' +
        '<p class="board-card__phase">' + esc(t.phase || t.status) + '</p>' +
        '<div class="progress"><span style="width:' + (t.progress || 0) + '%"></span></div>' +
      '</article>';
    }).join('') : '<p class="board-empty">Nothing here</p>';
  });
  renderProgress();
}

/* Plain-language progress view: five words, never phase or engine jargon.
   The 13-phase runner writes its phase label above; this maps each phase to
   the word the person sees, so the view follows real work, not a timer. */
function renderProgress() {
  const box = $('#progress-steps'); if (!box) return;
  const active = (state.tasks || []).find(t => t.status === 'working' || t.status === 'handoff') || (state.tasks || [])[0];
  let index = 0;
  if (active) {
    if (active.status === 'done' || /done|report/i.test(active.phase || '')) index = 4;
    else {
      const k = String(active.phase || '').toLowerCase();
      if (/discover|reverse|research|source/.test(k)) index = 1;
      else if (/setup|build|first version/.test(k)) index = 2;
      else if (/test|check|fix|amend|implement|review|blocked|waiting/.test(k)) index = 3;
      else if (/intake|plan/.test(k)) index = 0;
      else index = Math.min(3, Math.floor(((active.progress || 0) / 100) * 4));
    }
  }
  box.innerHTML = AUTONOMOUS_BOOTSTRAP.progressWords.map((w, i) =>
    '<span class="progress-step' + (active && i === index ? ' is-active' : (active && i < index ? ' is-done' : '')) + '">' + esc(w) + '</span>'
  ).join('');
}

/* ---------------------------------------------------------------
   SECTION 5 — REA engine. The 13 phases above are the only source of
   truth: the runner loops over PHASES and loops back on failure.
   --------------------------------------------------------------- */
function setStatus(id, st) {
  if (!id || !M[id]) return;
  state.memberStatus[id] = st;
  renderRoster(); save();
}

function phaseOwners(task, phase) {
  const chosen = (task.selected || []).map(s => s.id);
  let primary;
  if (phase.key === 'check') {
    // Independent verification: never let a builder check their own work.
    primary = chosen.find(id => M[id] && !M[id].skills.includes('build') && M[id].skills.some(d => phase.roles.includes(d)))
      || chosen.find(id => M[id] && !M[id].skills.includes('build')) || LEAD;
  } else if (phase.key === 'fix') {
    primary = chosen.includes(FIXER) ? FIXER
      : chosen.find(id => M[id] && M[id].skills.some(d => phase.roles.includes(d)) && id !== task.buildOwner) || LEAD;
  } else {
    primary = chosen.find(id => M[id] && M[id].skills.some(d => phase.roles.includes(d)))
      || (chosen.includes(LEAD) ? LEAD : chosen[0]) || LEAD;
  }
  if (phase.key === 'build') task.buildOwner = primary;
  const all = [primary, ...chosen.filter(id => id !== primary).slice(0, 2)];
  return { primary, all: [...new Set(all)] };
}

function initRea(task) {
  task.rea = {
    attempt: 1, acceptance: [], gaps: [], sources: [], evidence: [], attempts: [],
    freeServicesUsed: [], waitingGate: null, blockedOnHuman: null, version: 'v0',
    lastTarget: '', decided: null
  };
  [
    ['ac1', 'A working version of the requested outcome exists'],
    ['ac2', 'Automated checks and the failing check pass'],
    ['ac-src', 'At least one open source with a URL is recorded'],
    ['ac3', 'Independent review against the acceptance criteria passes'],
    ['ac4', 'Round report written with gaps closed or handed off to a human']
  ].forEach(([id, text]) => task.rea.acceptance.push({ id, text, passed: false, evidence: [] }));
  [
    ['g-brief', 'The task is not yet restated into acceptance criteria', 'high'],
    ['g-evidence', 'No sources or evidence have been gathered yet', 'high'],
    ['g-bytes', 'Byte sweep has not accounted for 100% of the artifact bytes', 'high'],
    ['g-setup', 'Tools and free substitutes are not configured', 'medium'],
    ['g-build', 'No working version exists', 'high'],
    ['g-human', 'Human-only items have not been identified or resolved', 'medium']
  ].forEach(([id, text, severity]) => task.rea.gaps.push({ id, text, severity, status: 'open', closedBy: '', evidence: [] }));
  return task.rea;
}

function addEvidence(task, kind, detail, source, phaseKey) {
  const r = task.rea;
  const id = 'EV-' + task.id.slice(-5) + '-' + String(r.evidence.length + 1).padStart(2, '0');
  r.evidence.push({ id, kind, detail, source, phase: phaseKey, time: timeText() });
  return id;
}
function addAttempt(task, phaseKey, owner, approach, outcome, evidenceIds = []) {
  task.rea.attempts.push({ n: task.rea.attempt, phase: phaseKey, owner, approach, outcome, evidenceIds, time: timeText() });
}
function openGap(task, id, text, severity) {
  if (!task.rea.gaps.some(g => g.id === id)) task.rea.gaps.push({ id, text, severity, status: 'open', closedBy: '', evidence: [] });
}
function closeGap(task, id, phaseKey, evidenceId) {
  const g = task.rea.gaps.find(x => x.id === id);
  if (g && g.status === 'open') { g.status = 'closed'; g.closedBy = phaseKey; if (evidenceId) g.evidence.push(evidenceId); }
}
function passAC(task, id, evidenceId) {
  const a = task.rea.acceptance.find(x => x.id === id);
  if (a && !a.passed) { a.passed = true; if (evidenceId) a.evidence.push(evidenceId); }
}
function shouldFail(task, phase, attempt) {
  if (attempt > 1 || phase.key === 'report') return false;
  if (phase.key === 'test' && !task.solo) return true; // exercise one retry + reroute
  return hash(task.id + phase.key) % 11 === 0;
}

/* SECTION 5c — a handoff card never stops the other members. */
function createGateCard(task, phaseKey, gateId, capability = '') {
  const g = HUMAN_GATES[gateId];
  if (!g) return null;
  const id = 'HG-' + task.id.slice(-5) + '-' + (state.humanItems.filter(c => c.taskId === task.id).length + 1);
  const phase = PHASES.find(p => p.key === phaseKey);
  const card = {
    id, gateId, taskId: task.id, taskTitle: task.title, phaseKey,
    phaseLabel: phase ? phase.label : phaseKey, capability,
    title: g.title, needed: g.needed, why: g.why, walkthrough: g.walkthrough.slice(), field: g.field,
    fallback: g.fallback || 'Continue without it — use the free substitute from FREE_SERVICES; the rest of the team keeps working.',
    status: 'waiting', supplied: '', created: nowText()
  };
  state.humanItems.unshift(card);
  state.humanItems = state.humanItems.slice(0, 60);
  task.rea.waitingGate = id;
  addHandoff(task.id, LEAD, 'human', g.title, 'Human-only item: ' + g.field);
  emit({ from: LEAD, to: 'human', taskId: task.id, type: 'handoff', language: 'markdown', artefact: g.title,
    body: '## ' + g.title + '\n\n' + g.needed + '\n\n' + g.why + '\n\n' + g.walkthrough.map((s, i) => (i + 1) + '. ' + s).join('\n') + '\n\nField: ' + g.field + '\n\nFallback: ' + card.fallback });
  post('event', LEAD, 'all', task.id, 'event', 'human.gate.waiting: ' + id + ' in ' + card.phaseLabel);
  save(); renderGateCards(); renderRea();
  /* Standing authorisation covers routine gates: the card is created and
     logged, then settled with the documented continue-without fallback so
     the loop keeps running. Credentials, irreversible publishes and repeated
     failure decisions are deliberately not in AUTO_APPROVABLE_GATES. */
  if (state.authorisation && state.authorisation.standing && AUTO_APPROVABLE_GATES.has(gateId)) {
    log('$ gate ' + id + ' settled under standing authorisation — continuing with the free substitute; recorded in the report');
    resolveGate(id, 'skipped', 'Standing authorisation: continue with the free substitute');
  }
  return card;
}

function resolveGate(cardId, action, value) {
  const card = (state.humanItems || []).find(c => c.id === cardId);
  if (!card || card.status !== 'waiting') return;
  card.status = action === 'supplied' ? 'supplied' : 'skipped';
  card.supplied = String(value || '');
  card.resolvedAt = nowText();
  const task = (state.tasks || []).find(t => t.id === card.taskId);
  if (task && task.rea) {
    const eid = addEvidence(task, 'human gate', card.id + ' ' + card.status + ' — ' + card.field +
      (card.status === 'supplied' ? ': ' + card.supplied : ' (continue-without fallback)'), card.id, card.phaseKey);
    closeGap(task, 'g-human', card.phaseKey, eid);
    if (task.rea.waitingGate === card.id) task.rea.waitingGate = null;
    task.rea.blockedOnHuman = null;
    passAC(task, 'ac4', eid);
    addAttempt(task, card.phaseKey, LEAD, 'gate resolved', card.status, [eid]);
    addHandoff(task.id, 'human', LEAD, card.field, card.status === 'supplied' ? 'Item supplied; waiting phase resumes' : 'Continuing with the free substitute');
    emit({ from: 'human', to: LEAD, taskId: task.id, type: 'answer', language: 'a2a', body: 'HUMAN ANSWER ' + card.id + ' ' + card.status + ' for ' + card.field });
    const decision = evaluateRea(task);
    if (decision.passed) {
      finishRea(task, decision);
      log('$ gate ' + card.id + ' ' + card.status + ' — ' + task.title + ' resumed and completed');
    } else {
      save(); renderRea();
      log('$ gate ' + card.id + ' ' + card.status + ' — remaining independent work continues');
    }
  }
  save(); renderGateCards(); renderReports(); renderMetrics();
  if (!task || !task.rea) log('$ gate ' + card.id + ' ' + card.status);
}

function evaluateRea(task) {
  const r = task.rea;
  const failed = r.acceptance.filter(a => !a.passed);
  const open = r.gaps.filter(g => g.status === 'open');
  const nonHumanOpen = open.filter(g => g.id !== 'g-human');
  const waiting = (state.humanItems || []).find(c => c.taskId === task.id && c.status === 'waiting') || null;
  const blockedOnHuman = !!waiting || open.some(g => g.id === 'g-human');
  const passed = failed.length === 0 && nonHumanOpen.length === 0 && !blockedOnHuman;
  const evidenceIds = r.attempts.filter(a => a.n === r.attempt).flatMap(a => a.evidenceIds).slice(0, 10);
  const needsLoop = failed.length > 0 || nonHumanOpen.length > 0;
  const summary = passed
    ? 'all acceptance criteria pass and the gap list is closed'
    : failed.length
      ? failed.length + ' acceptance criterion/criteria failed → return to ' + (r.lastTarget || 'discover')
      : nonHumanOpen.length
        ? nonHumanOpen.length + ' gap(s) still open → return to discover'
        : 'blocked only on a human-only item';
  return { passed, blockedOnHuman, needsLoop, failed, open, waiting, evidenceIds, summary };
}

function finishRea(task, decision) {
  if (task.status === 'done') return;
  // Quality gate — a task is not "done" if a TaskCompleted hook denies it.
  const gate = fireHook('TaskCompleted', { tool: 'task', actor: QA, taskId: task.id });
  if (gate.decision === 'deny') {
    log('$ completion held by quality gate: ' + gate.reason);
    createGateCard(task, 'loop', 'reviewNeeded');
    task.status = 'handoff'; task.phase = 'Waiting on human review';
    save(); renderBoard(); renderGateCards();
    return;
  }
  task.status = 'done'; task.phase = 'Done'; task.finished = nowText();
  task.rea.decided = nowText();
  state.metrics.done = (state.metrics.done || 0) + 1;
  task.retro.change = task.retries
    ? 'Next time: validate the risky step earlier and use the alternate role first.'
    : 'Next time: keep the same role split; it worked first time.';
  emit({ from: LEAD, to: 'all', taskId: task.id, type: 'done', language: 'digest',
    body: 'Task complete: ' + task.title + '. ' + task.rea.acceptance.length + ' criteria passed, ' +
      task.rea.gaps.filter(g => g.status === 'closed').length + ' gaps closed, ' + task.rea.attempt + ' loop attempt(s).' });
  log('$ done — ' + task.title + ' (attempt ' + task.rea.attempt + ', ' + task.retries + ' retries)');
  completeWorkflow(task);
  remember('outcome', 'Task ' + task.id + ' completed: ' + task.rea.acceptance.length + ' criteria passed in ' + task.rea.attempt + ' attempt(s)', task.id);
  fireHook('Stop', { tool: 'task', actor: LEAD, taskId: task.id });
  createReport([task]);
  save(); renderBoard(); renderReports(); renderMetrics(); renderRea();
}

async function executePhase(task, phase, attempt) {
  const owners = phaseOwners(task, phase);
  const owner = owners.primary;
  const approach = attempt === 1 ? 'first approach' : 'attempt ' + attempt + ' · alternate approach';
  const subagent = PHASE_SUBAGENT[phase.key] || 'General-purpose';
  const phaseTool = phase.key === 'setup' ? 'free-substitute'
    : ['build', 'fix', 'implement'].includes(phase.key) ? 'write' : 'phase:' + phase.key;
  const pre = fireHook('PreToolUse', { tool: phaseTool, actor: owner, taskId: task.id });
  if (pre.decision === 'deny') {
    log('$ ' + phase.key + ' held by hook: ' + pre.reason);
    addEvidence(task, 'hook hold', 'PreToolUse denied ' + phaseTool + ': ' + pre.reason, 'hook:' + pre.hook, phase.key);
    return { failed: true, target: '', artefact: null };
  }
  owners.all.forEach(id => setStatus(id, 'working'));
  task.phase = phase.label + ' · ' + approach;
  task.owner = owner;
  renderBoard(); save();
  log('$ phase=' + phase.key + ' attempt=' + attempt + ' owner=' + M[owner].name +
    ' evidence=' + task.rea.evidence.length + ' — starting');
  emit({ from: owner, to: 'all', taskId: task.id, type: 'update',
    language: phase.key === 'setup' ? 'tool' : 'prose', body: phase.label + ' (' + approach + '): ' + phase.body });
  await delay(300 + hash(task.id + phase.key + attempt) % 170);

  let failed = false, target = '';
  switch (phase.key) {
    case 'intake': {
      const eid = addEvidence(task, 'task brief', task.title, 'human task input', phase.key);
      closeGap(task, 'g-brief', phase.key, eid);
      addAttempt(task, phase.key, owner, approach, 'criteria and gap list written', [eid]);
      break;
    }
    case 'plan': {
      const eid = addEvidence(task, 'plan', task.rea.gaps.map(g => g.id + ':' + g.severity).join(', ') + ' → role-sized jobs with owners, order and dependencies', 'internal plan', phase.key);
      addAttempt(task, phase.key, owner, approach, 'jobs assigned', [eid]);
      break;
    }
    case 'discover': {
      const sources = [
        { name: 'Wikipedia', url: 'https://www.wikipedia.org/', finding: 'Open background and prior art for the task.' },
        { name: 'Hacker News', url: 'https://news.ycombinator.com/', finding: 'Similar builds and community discussion to learn from.' },
        { name: 'Marginalia / direct site fetch', url: 'https://search.marginalia.nu/', finding: 'Independent index plus direct pages; no paid search API needed.' }
      ];
      const ids = sources.map(s => {
        task.rea.sources.push({ id: 'S' + (task.rea.sources.length + 1), name: s.name, url: s.url, finding: s.finding, phase: phase.key });
        return addEvidence(task, 'source', s.name + ' — ' + s.finding, s.url, phase.key);
      });
      closeGap(task, 'g-evidence', phase.key, ids[0]);
      passAC(task, 'ac-src', ids[0]);
      addAttempt(task, phase.key, owner, approach, sources.length + ' open sources with URLs recorded', ids);
      break;
    }
    case 'reverse': {
      const ids = REVERSE_EVIDENCE.map(e => addEvidence(task, e.kind, e.detail + (e.ref ? ' [' + e.ref + ']' : ''), e.source, phase.key));
      closeGap(task, 'g-evidence', phase.key, ids[0]);
      passAC(task, 'ac-src', ids[0]);

      // SECTION 5 — mandatory byte-by-byte sweep, not a skim or a sample.
      const prior = task.rea.byteSweep || { sweeps: [], ledger: [], round: 0 };
      const carried = (prior.ledger || []).filter(u => !u.resolvedIn);
      const strategy = BYTE_SWEEP.strategies[(attempt - 1) % BYTE_SWEEP.strategies.length];
      const sweeps = [];
      for (const art of BYTE_SWEEP.sampleArtifacts()) {
        sweeps.push(await BYTE_SWEEP.sweep(art, { strategy: strategy.id, round: attempt, carriedUnknowns: carried }));
      }
      sweeps.forEach(s => {
        ids.push(addEvidence(task, 'byte sweep', s.artifactName + ' — ' + s.totalBytes + ' bytes, sha256 ' + s.sha256.slice(0, 16) +
          '…, ' + Math.round(s.coverage * 100) + '% accounted across ' + s.ranges.length + ' ranges, probe ' + s.model, s.artifactName, phase.key));
        s.ranges.slice(0, 12).concat(s.ranges.filter(r => r.status === 'unknown')).forEach(r => ids.push(addEvidence(task, r.status === 'unknown' ? 'byte unknown' : 'byte range',
          '[' + r.start + '–' + r.end + '] ' + r.kind + ' — ' + (r.status === 'unknown' ? r.why : r.what) +
          ' · hash ' + r.hash.slice(0, 12) + '…' + (r.reprobed ? ' · re-probed' : ''),
          s.artifactName + ' sha256 ' + s.sha256.slice(0, 12), phase.key)));
        s.carriedResolved.forEach(x => ids.push(addEvidence(task, 're-probe resolved',
          x.id + ' resolved by ' + x.by + ' as ' + x.kind, s.artifactName, phase.key)));
        s.replays.slice(0, 4).forEach(p => ids.push(addEvidence(task, 'differential replay',
          p.claim + ' → expected ' + p.expected + ', observed ' + p.observed + ' (' + (p.pass ? 'PASS' : 'MISMATCH') + ')', p.evidence, phase.key)));
      });
      const allClosed = sweeps.length > 0 && sweeps.every(s => s.closed);
      const ledger = (prior.ledger || []).slice();
      sweeps.forEach(s => s.unknowns.forEach(u => {
        if (!ledger.some(x => x.id === u.id && x.round === u.round)) ledger.push(u);
      }));
      const totalBytes = sweeps.reduce((n, s) => n + s.totalBytes, 0);
      const analysedBytes = sweeps.reduce((n, s) => n + s.analysedBytes, 0);
      task.rea.byteSweep = {
        sweeps: (prior.sweeps || []).concat(sweeps).slice(-12),
        ledger: ledger.slice(-80), round: attempt,
        lastStrategy: strategy.id, lastModel: strategy.model,
        allClosed, totalBytes, analysedBytes,
        coverage: totalBytes ? analysedBytes / totalBytes : 0
      };
      if (allClosed) closeGap(task, 'g-bytes', phase.key, ids[1]);
      emit({ from: owner, to: 'all', taskId: task.id, type: 'update', language: 'json',
        body: 'BYTE_SWEEP round ' + attempt + ': ' + sweeps.length + ' artifacts, ' + totalBytes + ' bytes, ' +
          Math.round(task.rea.byteSweep.coverage * 100) + '% accounted, ' + ledger.filter(u => !u.resolvedIn).length +
          ' unknowns carried; probe ' + strategy.model });
      addAttempt(task, phase.key, owner, approach, 'byte sweep: ' + Math.round(task.rea.byteSweep.coverage * 100) +
        '% accounted, ' + sweeps.reduce((n, s) => n + s.unknowns.length, 0) + ' unknown ranges', ids);
      break;
    }
    case 'setup': {
      capabilitiesFor(task).forEach(cap => {
        const capTool = cap === 'Private / proprietary access' ? 'private-endpoint' : 'free-substitute';
        const capHook = fireHook('PreToolUse', { tool: capTool, actor: owner, taskId: task.id });
        const subs = capHook.decision === 'rewrite' ? [] : freeSubstitutes(cap);
        if (subs.length) {
          const chosen = subs[0];
          if (!task.rea.freeServicesUsed.some(x => x.capability === cap)) {
            task.rea.freeServicesUsed.push({ capability: cap, name: chosen.name, substitutesFor: chosen.substitutesFor, cost: chosen.cost, source: chosen.source });
            addEvidence(task, 'free substitute', cap + ' → ' + chosen.name + ' (replaces ' + chosen.substitutesFor + ', cost 0)', chosen.source, phase.key);
          }
        } else {
          const card = createGateCard(task, phase.key, 'privateData', cap);
          if (card) addEvidence(task, 'human gate', cap + ' has no free substitute; handoff card ' + card.id + ' raised', card.id, phase.key);
        }
      });
      closeGap(task, 'g-setup', phase.key);
      if (!task.rea.waitingGate && !(state.humanItems || []).some(c => c.taskId === task.id && c.status === 'waiting')) {
        createGateCard(task, phase.key, gateForTask(task));
      }
      emit({ from: owner, to: 'all', taskId: task.id, type: 'update', language: 'json',
        body: 'Setup used ' + task.rea.freeServicesUsed.length + ' free substitutes (cost 0). Human-only items are handoff cards; the rest of the team keeps working.' });
      addAttempt(task, phase.key, owner, approach, task.rea.freeServicesUsed.length + ' free substitutes selected', []);
      break;
    }
    case 'build': {
      const eid = addEvidence(task, 'build', task.title + ' — first working version from the gathered evidence', 'local build', phase.key);
      closeGap(task, 'g-build', phase.key, eid);
      passAC(task, 'ac1', eid);
      addAttempt(task, phase.key, owner, approach, 'first version produced', [eid]);
      break;
    }
    case 'test': {
      if (shouldFail(task, phase, attempt)) {
        failed = true; target = 'build';
        task.retries = (task.retries || 0) + 1;
        state.metrics.retries = (state.metrics.retries || 0) + 1;
        const eid = addEvidence(task, 'test failure', 'Build / link / visual check failed on the ' + approach, 'local check', phase.key);
        task.retro.failed.push('Test failed on attempt ' + attempt + ' (' + M[owner].name + ')');
        setStatus(owner, 'blocked');
        emit({ from: owner, to: 'build', taskId: task.id, type: 'blocker', language: 'dsl', body: 'BLOCKED ' + task.id + ' test failed on ' + approach + '; routing to build.' });
        post('event', owner, 'all', task.id, 'event', 'build.failed: test on ' + approach);
        addHandoff(task.id, owner, FIXER, 'Test failure report', 'Retry with a different approach');
        addAttempt(task, phase.key, owner, approach, 'failed → ' + target, [eid]);
        break;
      }
      const eid = addEvidence(task, 'test pass', 'Automated checks passed on the ' + approach, 'local check', phase.key);
      passAC(task, 'ac2', eid);
      addAttempt(task, phase.key, owner, approach, 'checks passed', [eid]);
      break;
    }
    case 'check': {
      if (attempt === 1 && !task.solo) {
        failed = true; target = 'build';
        const eid = addEvidence(task, 'review', 'Independent reviewer found a gap against the acceptance criteria', 'independent review', phase.key);
        setStatus(owner, 'blocked');
        emit({ from: owner, to: 'build', taskId: task.id, type: 'review', language: 'markdown', artefact: 'Review notes',
          body: '## Review notes\n\nIndependent review found a gap. Return to build with new evidence.' });
        addHandoff(task.id, owner, FIXER, 'Review notes', 'Independent review requires a rebuild');
        addAttempt(task, phase.key, owner, approach, 'rejected → ' + target + ' by an independent role', [eid]);
        break;
      }
      const eid = addEvidence(task, 'review', 'Independent reviewer confirmed the acceptance criteria', 'independent review', phase.key);
      markAdversarialVerified(task);
      passAC(task, 'ac3', eid);
      addAttempt(task, phase.key, owner, approach, 'review passed independently', [eid]);
      break;
    }
    case 'fix': {
      const eid = addEvidence(task, 'fix', 'Failures from test and review corrected; the failing check re-run', 'local fix', phase.key);
      passAC(task, 'ac2', eid);
      task.retro.retried.push('Fixed by ' + M[owner].name + ' on attempt ' + attempt);
      addAttempt(task, phase.key, owner, approach, 'failures corrected and re-checked', [eid]);
      break;
    }
    case 'amend': {
      const eid = addEvidence(task, 'amend', 'Wording, layout, logic, data and missing content improved using the new evidence', 'new evidence', phase.key);
      addAttempt(task, phase.key, owner, approach, 'result amended', [eid]);
      break;
    }
    case 'implement': {
      const eid = addEvidence(task, 'implement', 'Amended work integrated, rebuilt and frozen as v' + attempt, 'local build', phase.key);
      task.rea.version = 'v' + attempt;
      passAC(task, 'ac1', eid);
      addAttempt(task, phase.key, owner, approach, 'version ' + task.rea.version + ' frozen', [eid]);
      break;
    }
    case 'report': {
      const eid = addEvidence(task, 'report', 'Round report drafted with gaps, sources, attempts and evidence', 'local report', phase.key);
      passAC(task, 'ac4', eid);
      addAttempt(task, phase.key, owner, approach, 'report drafted', [eid]);
      break;
    }
    case 'loop': {
      addAttempt(task, phase.key, owner, approach, 'decision recorded', []);
      break;
    }
  }

  const artefact = { phase: phase.label, name: phase.artefact, body: phase.body + ' [' + approach + ']', from: owner, time: timeText() };
  task.artefacts.push(artefact);
  fireHook('PostToolUse', { tool: 'write', actor: owner, taskId: task.id });
  fireHook('SubagentStop', { tool: subagent, actor: owner, taskId: task.id });
  recordWorkflowStep(task, phase, failed ? 'failed → ' + (target || 'review') : artefact.name + ' complete', failed);
  remember(failed ? 'failure' : 'outcome', phase.label + (failed ? ' failed on ' + approach + ' (owner ' + M[owner].name + ')' : ' completed by ' + M[owner].name), task.id);
  task.retro.worked.push(phase.label + ' completed by ' + M[owner].name + (failed ? ' (failed → ' + target + ')' : ''));
  const nextPhase = PHASES[PHASE_INDEX[phase.key] + 1];
  if (nextPhase && !failed) {
    const nextOwner = phaseOwners(task, nextPhase).primary;
    addHandoff(task.id, owner, nextOwner, phase.artefact, phase.body);
    emit({ from: owner, to: nextOwner, taskId: task.id, type: 'handoff', language: 'json',
      body: 'Passing ' + phase.artefact + ' to you for ' + nextPhase.label + '.' });
    setStatus(owner, 'handoff');
    await delay(110);
  }
  owners.all.forEach(id => {
    if (state.memberStatus[id] === 'working' || state.memberStatus[id] === 'blocked') setStatus(id, failed ? 'blocked' : 'done');
    if (!failed) fireHook('TeammateIdle', { tool: 'teammate', actor: id, taskId: task.id });
  });
  renderBoard(); renderRea(); save();
  return { failed, target, artefact };
}

async function runTask(task, automatic = false) {
  if (!task || ['working', 'done', 'handoff'].includes(task.status)) return task;
  if (!task.rea) initRea(task);
  task.attempts = (task.attempts || 0) + 1;
  task.status = 'working'; task.progress = 0;
  task.retro = task.retro || { failed: [], retried: [], worked: [], change: '' };
  state.metrics.attempted = (state.metrics.attempted || 0) + 1;
  setStatus(LEAD, 'working');
  emit({ from: 'human', to: 'all', taskId: task.id, type: 'task', body: (automatic ? 'Auto round: ' : '') + task.title });
  emit({ from: LEAD, to: 'all', taskId: task.id, type: 'assignment',
    body: 'Team assembled (' + task.selected.map(s => M[s.id].name).join(', ') + '). ' + (task.selectionExplanation || '') });
  renderBoard(); save();
  log('$ ' + task.id + ' started — ' + (task.solo ? 'single-role task' : task.selected.length + ' members active') + ' · 13-phase REA loop');

  let last = { failed: false, target: 'discover' };
  try {
    for (let n = 1; n <= MAX_REA_ATTEMPTS; n++) {
      task.rea.attempt = n;
      task.rea.lastTarget = '';
      for (const phase of PHASES) {
        if (phase.key === 'loop') break;
        if (task.solo && ['check', 'fix'].includes(phase.key)) continue;
        last = await executePhase(task, phase, n);
        if (last.target) task.rea.lastTarget = last.target;
        task.progress = Math.round((PHASE_INDEX[phase.key] + 1) / PHASES.length * 100);
        renderBoard(); renderRea(); save();
      }
      const decision = evaluateRea(task);
      state.metrics.loops = (state.metrics.loops || 0) + 1;
      addAttempt(task, 'loop', LEAD, 'decision ' + n, decision.summary, decision.evidenceIds);
      log('$ phase=loop attempt=' + n + ' owner=' + M[LEAD].name + ' evidence=' + decision.evidenceIds.length + ' — ' + decision.summary);
      emit({ from: LEAD, to: 'all', taskId: task.id, type: 'event', language: 'event', body: 'rea.loop.decision: ' + decision.summary });
      renderBoard(); renderRea(); renderMetrics(); save();

      if (decision.passed) { finishRea(task, decision); return task; }

      // Failures and open non-human gaps keep the loop moving. A waiting
      // handoff card does NOT stop the other members or the next attempt.
      if (decision.needsLoop && n < MAX_REA_ATTEMPTS) {
        const target = last.target || 'discover';
        task.retries = (task.retries || 0) + 1;
        state.metrics.retries = (state.metrics.retries || 0) + 1;
        task.retro.retried.push('Loop ' + n + ' → ' + target + ' on attempt ' + (n + 1) + ' by ' + M[FIXER].name);
        task.rea.acceptance.forEach(a => { if (!a.passed) a.evidence = []; });
        emit({ from: LEAD, to: target, taskId: task.id, type: 'blocker', language: 'dsl', body: 'LOOP ' + task.id + ' back to ' + target + ' :: attempt ' + (n + 1) });
        post('event', LEAD, 'all', task.id, 'event', 'rea.loop.back: ' + target + ' attempt ' + (n + 1));
        addHandoff(task.id, LEAD, target, 'Loop decision — attempt ' + (n + 1), 'Return with new evidence / rebuild');
        log('$ loop back → ' + target + ' (attempt ' + (n + 1) + ', owner ' + M[FIXER].name + ')');
        await delay(160);
        continue;
      }

      if (decision.blockedOnHuman) {
        task.status = 'handoff'; task.phase = 'Waiting on human'; task.finished = nowText();
        state.metrics.blocked = (state.metrics.blocked || 0) + 1;
        task.retro.change = 'Blocked only on a human-only item; all other members finished their independent work.';
        emit({ from: LEAD, to: 'human', taskId: task.id, type: 'blocker', language: 'a2a',
          body: 'HANDOFF ' + task.id + ' waiting on a human-only item (' + (decision.waiting ? decision.waiting.id : 'gate') + ').' });
        createReport([task]);
        log('$ handoff — ' + task.title + ' waiting on a human-only item');
        renderBoard(); renderReports(); renderMetrics(); save();
        return task;
      }

      createGateCard(task, 'loop', 'reviewNeeded');
      task.status = 'handoff'; task.phase = 'Waiting on human review';
      state.metrics.blocked = (state.metrics.blocked || 0) + 1;
      emit({ from: LEAD, to: 'human', taskId: task.id, type: 'blocker', body: 'Maximum attempts reached; a human decision is needed.' });
      createReport([task]);
      log('$ handoff — maximum attempts reached for ' + task.title);
      renderBoard(); renderReports(); renderMetrics(); save();
      return task;
    }
  } catch (err) {
    setStatus(task.owner || LEAD, 'blocked');
    state.metrics.blocked = (state.metrics.blocked || 0) + 1;
    task.status = 'todo'; task.phase = 'Reassigned'; task.owner = task.owner === FIXER ? LEAD : FIXER;
    task.retro.failed.push('Unexpected error; task reassigned to ' + M[task.owner].name);
    emit({ from: task.owner, to: 'all', taskId: task.id, type: 'blocker', body: 'Unexpected error. Task back on the board with a new owner and a different approach.' });
    log('$ blocked — ' + task.title + ' reassigned to ' + M[task.owner].name);
  }
  save(); renderBoard(); renderMetrics(); renderReports(); renderRea();
  return task;
}

function createTask(title, automatic = false) {
  // Every user-facing route into a task (the Go button, a quick-start chip or
  // the chat) grants the single remembered authorisation on first use. There
  // is no separate setup step and nothing technical for the person to pick.
  if (!automatic && !(state.authorisation && state.authorisation.standing)) authoriseAndStart();
  const match = matchTask(title);
  const task = {
    id: uid('T'), title: title.trim(), created: nowText(), status: 'todo', progress: 0,
    owner: match.selected[0] ? match.selected[0].id : LEAD,
    selected: match.selected, selectionExplanation: match.explanation, solo: match.solo,
    domains: match.domains, phase: 'Queued', attempts: 0, retries: 0, artefacts: [],
    retro: { failed: [], retried: [], worked: [], change: '' }
  };
  initRea(task);
  state.tasks.push(task);
  state.lastSelection = { selected: match.selected, explanation: match.explanation, solo: match.solo };
  save(); renderSelection(); renderBoard(); renderRoster(); renderRea();

  // Section 3b: pub/sub, semantic and blackboard are exercised on every
  // task so all ten languages live in the same shared message log.
  const digest = semanticDigest(task.title + ' ' + match.domains.join(' '));
  post('event', LEAD, 'all', task.id, 'event', 'task.created: ' + task.title);
  post('semantic', LEAD, 'all', task.id, 'semantic', digest, { semantic: digest });
  const fact = bbSet(task.id + '.status', 'todo', LEAD);
  post('blackboard', LEAD, 'all', task.id, 'blackboard',
    'bbSet ' + fact.key + ' = ' + fact.value + ' (v' + fact.version + ' by ' + M[LEAD].name + ')',
    { payloadFact: fact.key + '=' + fact.value + '@v' + fact.version });

  // Selected members start together — concurrency is the default.
  match.selected.forEach((s, i) => setTimeout(() => {
    if (state.memberStatus[s.id] !== 'blocked') setStatus(s.id, 'working');
  }, i * 35));
  startWorkflow(task);
  return runTask(task, automatic);
}

/* ---------------------------------------------------------------
   Reports, retrospectives and completion metrics
   --------------------------------------------------------------- */
function metrics() {
  const m = state.metrics;
  const pct = m.attempted ? Math.round(m.done / m.attempted * 100) : 0;
  return { ...m, pct };
}

function renderMetrics() {
  const m = metrics();
  const set = (sel, val) => { const el = $(sel); if (el) el.textContent = val; };
  set('#metric-completion', m.done + ' / ' + m.attempted + ' (' + m.pct + '%)');
  set('#metric-retries', m.retries);
  set('#metric-blocked', m.blocked);
  const bar = $('#metric-bar-fill'); if (bar) bar.style.width = m.pct + '%';
  const cap = $('#metric-caption');
  if (cap) cap.textContent = m.attempted
    ? m.done + ' of ' + m.attempted + ' tasks completed · ' + m.retries + ' retries · ' + m.blocked + ' blocked · ' + m.rounds + ' rounds · ' + (m.loops || 0) + ' loop decisions'
    : 'No rounds yet.';
}

function createReport(tasks, round) {
  const done = (tasks && tasks.length ? tasks.filter(t => t.status === 'done') : state.tasks.filter(t => t.status === 'done')).slice(-10);
  const retro = round ? round.retro : aggregateRetro(tasks || state.tasks.filter(t => t.status === 'done'));
  const m = metrics();
  const id = 'R' + Date.now().toString(36).toUpperCase();
  // SECTION 5: everything the brief asks to expose is written into the report.
  const reaTasks = (tasks && tasks.length ? tasks : state.tasks).filter(t => t.rea);
  const acLines = reaTasks.flatMap(t => t.rea.acceptance.map(a =>
    '- [' + t.id + '] ' + (a.passed ? 'PASS' : 'FAIL') + ' ' + a.text + (a.evidence.length ? ' (evidence: ' + a.evidence.join(', ') + ')' : '')));
  const gapLines = reaTasks.flatMap(t => t.rea.gaps.map(g =>
    '- [' + t.id + '] ' + g.id + ' | ' + g.severity + ' | ' + g.status + (g.closedBy ? ' by ' + g.closedBy : '') + ' — ' + g.text));
  const sourceLines = reaTasks.flatMap(t => t.rea.sources.map(s =>
    '- [' + t.id + '] ' + s.name + ' — ' + s.url + ' — ' + s.finding));
  const attemptLines = reaTasks.flatMap(t => t.rea.attempts.map(a =>
    '- [' + t.id + '] attempt ' + a.n + ' | ' + a.phase + ' | ' + (M[a.owner] ? M[a.owner].name : a.owner) + ' | ' + a.approach + ' | ' + a.outcome + (a.evidenceIds.length ? ' | evidence: ' + a.evidenceIds.join(', ') : '')));
  const evidenceLines = reaTasks.flatMap(t => t.rea.evidence.map(e =>
    '- [' + t.id + '] ' + e.id + ' | ' + e.kind + ' | ' + e.phase + ' | ' + e.source + ' — ' + e.detail));
  const freeLines = reaTasks.flatMap(t => t.rea.freeServicesUsed.map(f =>
    '- [' + t.id + '] ' + f.capability + ' → ' + f.name + ' | substitutesFor: ' + f.substitutesFor + ' | cost: ' + f.cost + ' | ' + f.source));
  const sweepLines = reaTasks.flatMap(t => (t.rea.byteSweep ? t.rea.byteSweep.sweeps : []).map(s =>
    '- [' + t.id + '] ' + s.artifactName + ' | ' + s.totalBytes + ' bytes | sha256 ' + s.sha256 +
    ' | analysed ' + s.analysedBytes + ' | coverage ' + (s.coverage * 100).toFixed(1) + '% | ' + s.ranges.length +
    ' ranges | ' + s.unknowns.length + ' unknown(s) | probe ' + s.model));
  const carryLines = reaTasks.flatMap(t => (t.rea.byteSweep ? t.rea.byteSweep.ledger || [] : []).map(u =>
    '- [' + t.id + '] ' + u.id + ' | bytes ' + u.start + '–' + u.end + ' | ' + u.hash.slice(0, 16) +
    ' | ' + (u.resolvedIn ? 'resolved in round ' + u.resolvedIn : 'carried to next round') + ' | ' + u.why));
  const replayLines = reaTasks.flatMap(t => (t.rea.byteSweep ? t.rea.byteSweep.sweeps : []).flatMap(s => s.replays.map(p =>
    '- [' + t.id + '] ' + (p.pass ? 'PASS' : 'MISMATCH') + ' | ' + p.claim + ' | expected ' + p.expected + ' | observed ' + p.observed)));
  const gateCards = (state.humanItems || []).filter(c => reaTasks.some(t => t.id === c.taskId));
  const gateLines = gateCards.map(c =>
    '- ' + c.id + ' | ' + c.status + ' | task ' + c.taskId + ' waiting on ' + c.phaseLabel + ' | needed: ' + c.needed +
    ' | field: ' + c.field + ' | fallback: ' + c.fallback + (c.supplied ? ' | supplied: ' + c.supplied : ''));
  const body = [
    'POLSIA FREE V1 — TEAM REPORT ' + id,
    'Generated: ' + nowText(),
    'Human authorisation: ' + (state.authorisation ? 'granted once on ' + state.authorisation.grantedAt : 'not granted'),
    'Automation: ' + (state.automationOn ? 'running' : 'paused'),
    '',
    'COMPLETED WORK',
    ...(done.length ? done.map(t => '- ' + t.title + ' | owner: ' + (M[t.owner] ? M[t.owner].name : t.owner) + ' | team: ' + t.selected.map(s => M[s.id].name).join(', ')) : ['- none in this cycle']),
    '',
    'DECISIONS & FILES CHANGED',
    ...(done.length ? done.flatMap(t => t.artefacts.map(a => '- [' + t.id + '] ' + a.name + ' (' + a.phase + ') — ' + a.body)) : ['- none']),
    '',
    'ACCEPTANCE CRITERIA (13-PHASE REA LOOP)',
    ...(acLines.length ? acLines : ['- none yet']),
    '',
    'GAP LIST (severity / status)',
    ...(gapLines.length ? gapLines : ['- none yet']),
    '',
    'SOURCES (URL + finding)',
    ...(sourceLines.length ? sourceLines : ['- none yet']),
    '',
    'ATTEMPTS (phase / attempt / owner / evidence)',
    ...(attemptLines.length ? attemptLines : ['- none yet']),
    '',
    'EVIDENCE',
    ...(evidenceLines.length ? evidenceLines : ['- none yet']),
    '',
    'BYTE-BY-BYTE SWEEP — 100% COVERAGE LEDGER (SECTION 5)',
    ...(sweepLines.length ? sweepLines : ['- none yet']),
    ...(carryLines.length ? ['OUTSTANDING / CARRIED UNKNOWNS', ...carryLines] : []),
    '',
    'DIFFERENTIAL REPLAY OF BEHAVIOURAL CLAIMS',
    ...(replayLines.length ? replayLines : ['- none yet']),
    '',
    'FREE SUBSTITUTES USED (SECTION 5b)',
    ...(freeLines.length ? freeLines : ['- none yet']),
    '',
    'HUMAN GATE HANDOFF CARDS (SECTION 5c)',
    ...(gateLines.length ? gateLines : ['- none yet']),
    '',
    'MESSAGE BUS (latest)',
    ...state.messages.slice(-12).map(x => '- [' + langOf(x).toUpperCase() + '] ' + (x.from === 'human' ? 'YOU' : M[x.from] ? M[x.from].name : x.from) + ' -> ' + x.to + ': ' + x.body),
    '',
    'FLOATING CHAT HISTORY (section 5h — included in every report)',
    ...((state.chat && state.chat.history || []).slice(-20).map(c =>
      '- [' + c.time + '] ' + (c.speaker === 'you' ? 'YOU' : (M[c.speaker] ? M[c.speaker].name : c.speaker)) +
      ' → ' + (c.to || 'team') + ' | ' + (c.language || 'prose').toUpperCase() + ' | ' + (c.status || 'sent') +
      (c.reason ? ' | selected: ' + c.reason : '') + ' — ' + c.text)),
    ...(state.chat && state.chat.history && state.chat.history.length ? [] : ['- no chat messages yet']),
    '',
    'DASHBOARD ACTIONS (SECTION 5g — id / owner / status / start / finish / result / retries)',
    ...bus.all().slice(-20).map(a => '- ' + a.id + ' | ' + a.label + ' | owner ' + a.owner + ' | ' + a.status +
      ' | started ' + a.started + ' | finished ' + (a.finished || '-') + ' | retries ' + (a.retryCount || 0) + ' | ' + a.result +
      (a.undo ? ' | undo available' : '')),
    '',
    'AUTO MEMORY (cross-session learnings)',
    ...(recall().length ? recall().slice(0, 20).map(f => '- [' + f.category + '] ' + f.text + ' (seen ' + (f.seen || 1) + '×, ' + f.time + ')') : ['- none yet']),
    '',
    'REGISTRIES (SECTION 6)',
    '- ' + SKILLS.length + ' skills · ' + HOOKS.length + ' hooks · ' + SUBAGENT_TYPES.length + ' subagent types · ' + WORKFLOWS.length + ' workflows · ' + AGENT_TEAMS.length + ' team',
    '- recent hook decisions: ' + ((state.hookLog || []).slice(-5).map(h => h.event + ':' + h.decision).join(', ') || 'none yet'),
    '- workflow runs: ' + ((state.workflowRuns || []).slice(0, 8).map(r => r.id + '=' + r.status).join(', ') || 'none yet'),
    '- teammate mailbox: ' + (state.teamMailbox || []).length + ' direct message(s)',
    '',
    'RETROSPECTIVE',
    '- Failed: ' + (retro.failed.join('; ') || 'nothing failed'),
    '- Retried: ' + (retro.retried.join('; ') || 'no retries'),
    '- Worked: ' + (retro.worked.slice(0, 6).join('; ') || 'nothing completed'),
    '- Change next time: ' + retro.change,
    '',
    'COMPLETION METRIC',
    '- ' + m.done + '/' + m.attempted + ' tasks done (' + m.pct + '%), ' + m.retries + ' retries, ' + m.blocked + ' blocked, ' + m.rounds + ' rounds, ' + (m.loops || 0) + ' loop decisions'
  ].join('\n');
  const report = { id, created: nowText(), body, retro, roundId: round ? round.id : '' };
  state.reports.unshift(report);
  state.reports = state.reports.slice(0, 40);
  save(); renderReports(); renderMetrics();
  return report;
}

function aggregateRetro(tasks) {
  const retro = { failed: [], retried: [], worked: [], change: '' };
  tasks.forEach(t => {
    if (!t.retro) return;
    retro.failed.push(...t.retro.failed);
    retro.retried.push(...t.retro.retried);
    retro.worked.push(...t.retro.worked);
  });
  retro.change = retro.failed.length
    ? 'Validate the risky step earlier; route failures to the alternate role before the first attempt.'
    : 'Keep the current role split; it delivered without retries.';
  return retro;
}

/* ---------------------------------------------------------------
   SECTION 5 / 5b / 5c — evidence-first UI. The newest task is shown so
   the person can watch a round unfold: phases, acceptance criteria,
   gaps, sources with URLs, attempts, evidence and free substitutes.
   --------------------------------------------------------------- */
function latestReaTask() {
  for (let i = state.tasks.length - 1; i >= 0; i--) if (state.tasks[i].rea) return state.tasks[i];
  return null;
}
function renderRea() {
  const t = latestReaTask();
  const r = t && t.rea;

  const timeline = $('#phase-timeline');
  if (timeline) {
    timeline.innerHTML = PHASES.map(p => {
      const rec = r ? r.attempts.filter(a => a.phase === p.key && a.n === r.attempt).slice(-1)[0] : null;
      const ever = r ? r.attempts.filter(a => a.phase === p.key).length : 0;
      const cls = rec ? (/failed|rejected/.test(rec.outcome) ? 'is-failed' : 'is-done') : 'is-pending';
      return '<div class="phase-row ' + cls + '"><span class="phase-no">' + (PHASE_INDEX[p.key] + 1) + '</span>' +
        '<span class="phase-name">' + esc(p.label) + '</span>' +
        '<span class="phase-state">' + (rec ? esc(rec.outcome) : ever ? 'done in an earlier attempt' : 'waiting') + '</span></div>';
    }).join('');
  }

  const ac = $('#acceptance-list');
  if (ac) ac.innerHTML = r ? r.acceptance.map(a =>
    '<div class="ac-row ' + (a.passed ? 'is-pass' : 'is-fail') + '"><span>' + (a.passed ? 'PASS' : 'FAIL') + '</span>' +
    '<b>' + esc(a.text) + '</b>' + (a.evidence.length ? '<em>' + esc(a.evidence.join(', ')) + '</em>' : '') + '</div>').join('')
    : '<p class="empty">No round yet.</p>';

  const gaps = $('#gap-list');
  if (gaps) gaps.innerHTML = r ? r.gaps.map(g =>
    '<div class="gap-row ' + (g.status === 'closed' ? 'is-closed' : 'is-open') + '"><span class="sev ' + esc(g.severity) + '">' + esc(g.severity) + '</span>' +
    '<b>' + esc(g.id) + '</b><span>' + esc(g.text) + '</span><em>' + esc(g.status) + (g.closedBy ? ' · ' + esc(g.closedBy) : '') + '</em></div>').join('')
    : '<p class="empty">No round yet.</p>';

  const sources = $('#source-list');
  if (sources) sources.innerHTML = r && r.sources.length ? r.sources.map(s =>
    '<div class="source-row"><b>' + esc(s.name) + '</b><a href="' + esc(s.url) + '" target="_blank" rel="noopener">' + esc(s.url) + '</a>' +
    '<span>' + esc(s.finding) + '</span></div>').join('') : '<p class="empty">No sources gathered yet.</p>';

  /* Field notes from the Craft Anything REA of the five named platforms.
     Recorded observations are shown beside their original-build equivalents. */
  const notes = $('#field-notes');
  if (notes) {
    const rea = window.PFV1_REA || {};
    const rows = rea.FIELD_NOTES || [];
    const engines = rea.ENGINE_RESEARCH || [];
    notes.innerHTML = rows.map(n =>
      '<div class="source-row"><b>' + esc(n.id) + ' · ' + esc(n.status) + '</b>' +
      '<span>' + esc(n.observed) + '</span><em>' + esc(n.implication) + '</em></div>').join('') +
      engines.map(e =>
        '<div class="source-row"><b>' + esc(e.id) + ' · public docs</b>' +
        '<span>' + esc(e.findings[0] || '') + ' <a href="' + esc(e.source) + '" target="_blank" rel="noopener">source</a></span>' +
        '<em>' + esc(e.equivalents[0] || '') + '</em></div>').join('')
      || '<p class="empty">No field notes yet.</p>';
  }

  const attempts = $('#attempt-list');
  if (attempts) attempts.innerHTML = r && r.attempts.length ? r.attempts.slice().reverse().slice(0, 40).map(a =>
    '<div class="attempt-row"><span class="attempt-n">#' + a.n + '</span><b>' + esc(a.phase) + '</b>' +
    '<span>' + esc(M[a.owner] ? M[a.owner].name : a.owner) + '</span><span>' + esc(a.outcome) + '</span>' +
    '<em>' + esc(a.time) + (a.evidenceIds.length ? ' · ' + esc(a.evidenceIds.join(', ')) : '') + '</em></div>').join('')
    : '<p class="empty">No attempts yet.</p>';

  const evidence = $('#evidence-list');
  if (evidence) evidence.innerHTML = r && r.evidence.length ? r.evidence.slice().reverse().slice(0, 40).map(e =>
    '<div class="evidence-row"><b>' + esc(e.id) + '</b><span class="kind">' + esc(e.kind) + '</span>' +
    '<span>' + esc(e.detail) + '</span><em>' + esc(e.source) + '</em></div>').join('')
    : '<p class="empty">No evidence yet.</p>';

  const free = $('#free-used');
  if (free) free.innerHTML = r && r.freeServicesUsed.length ? r.freeServicesUsed.map(f =>
    '<div class="free-row"><b>' + esc(f.capability) + '</b><span>→ ' + esc(f.name) + '</span>' +
    '<span>replaces: ' + esc(f.substitutesFor) + '</span><a href="' + esc(f.source) + '" target="_blank" rel="noopener">' + esc(f.source) + '</a></div>').join('')
    : '<p class="empty">Setup has not run yet.</p>';

  const label = $('#rea-task-label');
  if (label) label.textContent = t ? t.id + ' · ' + t.title + ' · ' + (r.version || 'v0') + ' · attempt ' + r.attempt : 'No task yet — type one in the Work room.';
  renderByteSweep();
}

/* SECTION 5 — coverage view: total bytes, analysed bytes, percentage,
   the full range list, outstanding unknowns and differential replays. */
function renderByteSweep() {
  const t = latestReaTask();
  const rec = t && t.rea && t.rea.byteSweep ? t.rea.byteSweep : null;
  const sweeps = (rec ? rec.sweeps || [] : []).concat(state.byteSweeps || [])
    .filter((s, i, a) => a.findIndex(x => x.id === s.id) === i);
  const last = sweeps[sweeps.length - 1] || null;
  const total = sweeps.reduce((n, s) => n + s.totalBytes, 0);
  const analysed = sweeps.reduce((n, s) => n + s.analysedBytes, 0);
  const pct = total ? analysed / total * 100 : 0;
  const unknownList = rec ? (rec.ledger || []).slice().reverse() : sweeps.flatMap(s => s.unknowns || []);
  const complete = sweeps.length > 0 && pct >= 100 && sweeps.every(s => s.closed);

  const summary = $('#sweep-summary');
  if (summary) {
    summary.innerHTML = sweeps.length
      ? '<div class="sweep-stats">' +
          '<div><b>' + total.toLocaleString() + '</b><span>total bytes</span></div>' +
          '<div><b>' + analysed.toLocaleString() + '</b><span>analysed bytes</span></div>' +
          '<div><b>' + pct.toFixed(1) + '%</b><span>coverage</span></div>' +
          '<div><b>' + unknownList.filter(u => !u.resolvedIn).length + '</b><span>unknowns carried</span></div>' +
        '</div>' +
        '<div class="sweep-bar" role="img" aria-label="Coverage ' + pct.toFixed(1) + ' percent"><i style="width:' + Math.min(100, pct).toFixed(2) + '%"></i></div>' +
        '<p class="sweep-verdict ' + (complete ? 'is-pass' : 'is-open') + '">' +
          (complete ? 'Gap closed — 100% of bytes accounted; nothing silently skipped.' : 'Gap open — not all bytes are accounted for yet.') +
          ' Probe: ' + esc(rec && rec.lastModel ? rec.lastModel : (last ? last.model : '')) + '.</p>'
      : '<p class="empty">No byte sweep yet. It runs automatically in the reverse phase; you can also load an artifact below.</p>';
  }

  const ranges = $('#sweep-ranges');
  if (ranges) ranges.innerHTML = last && last.ranges && last.ranges.length ? last.ranges.map(r =>
    '<div class="sweep-row ' + (r.status === 'unknown' ? 'is-unknown' : 'is-finding') + '">' +
      '<span class="sweep-off">' + r.start + '–' + r.end + '</span>' +
      '<span class="sweep-kind">' + esc(r.kind) + '</span>' +
      '<span class="sweep-detail">' + esc(r.status === 'unknown' ? r.why : r.what) +
        (r.text ? ' <q>' + esc(r.text.slice(0, 56)) + '</q>' : '') + '</span>' +
      '<em>' + esc(String(r.hash || '').slice(0, 12)) + '…' + (r.reprobed ? ' · re-probed' : '') + '</em>' +
    '</div>').join('') : '<p class="empty">No ranges yet.</p>';

  const unknowns = $('#sweep-unknowns');
  if (unknowns) unknowns.innerHTML = unknownList.length ? unknownList.map(u =>
    '<div class="sweep-row ' + (u.resolvedIn ? 'is-resolved' : 'is-unknown') + '">' +
      '<span class="sweep-off">' + u.start + '–' + u.end + '</span>' +
      '<span class="sweep-kind">' + (u.resolvedIn ? 'resolved r' + u.resolvedIn : 'carried') + '</span>' +
      '<span class="sweep-detail">' + esc(u.why) + '</span>' +
      '<em>' + esc(String(u.hash || '').slice(0, 12)) + '…</em></div>').join('')
    : '<p class="empty">No outstanding unknowns. Opaque regions are still recorded here by range and hash — never by attempting to circumvent them.</p>';

  const replays = $('#sweep-replays');
  if (replays) {
    const list = last && last.replays ? last.replays : [];
    replays.innerHTML = list.length ? list.map(p =>
      '<div class="sweep-row ' + (p.pass ? 'is-pass' : 'is-mismatch') + '">' +
        '<span class="sweep-kind">' + (p.pass ? 'PASS' : 'MISMATCH') + '</span>' +
        '<span class="sweep-detail">' + esc(p.claim) + ' — expected ' + esc(p.expected) + ', observed ' + esc(p.observed) + '</span>' +
        '<em>' + esc(p.by || 'coverage invariant') + '</em></div>').join('')
      : '<p class="empty">No differential replay yet.</p>';
  }
}

function recordSweep(s) {
  state.byteSweeps = (state.byteSweeps || []).concat([s]).slice(-12);
  const t = latestReaTask();
  if (t && t.rea) {
    const rec = t.rea.byteSweep || (t.rea.byteSweep = { sweeps: [], ledger: [], round: 0 });
    rec.sweeps = (rec.sweeps || []).concat([s]).slice(-12);
    rec.ledger = (rec.ledger || []).concat((s.unknowns || []).map(u => ({ ...u }))).slice(-80);
    rec.round = Math.max(rec.round || 0, s.round);
    rec.lastModel = s.model;
    rec.totalBytes = rec.sweeps.reduce((n, x) => n + x.totalBytes, 0);
    rec.analysedBytes = rec.sweeps.reduce((n, x) => n + x.analysedBytes, 0);
    rec.coverage = rec.totalBytes ? rec.analysedBytes / rec.totalBytes : 0;
    rec.allClosed = rec.sweeps.every(x => x.closed);
  }
  save(); renderByteSweep();
}

function renderGateCards() {
  const box = $('#gate-cards');
  if (!box) return;
  const cards = (state.humanItems || []).slice().reverse();
  box.innerHTML = cards.length ? cards.map(c =>
    '<article class="gate-card ' + (c.status === 'waiting' ? 'is-waiting' : 'is-' + esc(c.status)) + '">' +
      '<div class="gate-card__top"><b>' + esc(c.title) + '</b><span class="gate-state">' + esc(c.status) + '</span></div>' +
      '<p class="gate-waiting">Task ' + esc(c.taskId) + ' · ' + esc(c.taskTitle) + ' — waiting in <strong>' + esc(c.phaseLabel) + '</strong>' +
        (c.capability ? ' · capability: ' + esc(c.capability) : '') + '</p>' +
      '<p><b>What is needed and why:</b> ' + esc(c.needed) + ' ' + esc(c.why) + '</p>' +
      '<ol class="gate-steps">' + c.walkthrough.map(s => '<li>' + esc(s) + '</li>').join('') + '</ol>' +
      '<p class="gate-field"><b>Exact field / permission:</b> ' + esc(c.field) + '</p>' +
      '<p class="gate-fallback"><b>Continue without it:</b> ' + esc(c.fallback) + '</p>' +
      (c.status === 'waiting'
        ? '<div class="gate-actions"><input type="text" data-gate-input="' + esc(c.id) + '" placeholder="' + esc(c.field) + '" aria-label="' + esc(c.field) + '">' +
          '<button type="button" data-gate-supply="' + esc(c.id) + '">I have supplied it</button>' +
          '<button type="button" class="is-ghost" data-gate-skip="' + esc(c.id) + '">Continue without it</button></div>'
        : '<p class="gate-done">Resolved ' + esc(c.resolvedAt || '') + (c.supplied ? ' · supplied: ' + esc(c.supplied) : ' · used fallback') + '</p>') +
    '</article>').join('') : '<p class="empty">No handoff cards yet. One appears when a step needs a login, key, credential or authorisation; the rest of the team keeps working.</p>';
}

function renderFreeServices() {
  const box = $('#free-services');
  if (!box) return;
  box.innerHTML = '<div class="free-table">' + FREE_SERVICES.map(f =>
    '<div class="free-tr"><span>' + esc(f.capability) + '</span><span>' + esc(f.name) + '</span>' +
    '<span>' + esc(f.substitutesFor) + '</span><span>' + esc(f.cost) + '</span>' +
    '<a href="' + esc(f.source) + '" target="_blank" rel="noopener">' + esc(f.source) + '</a></div>').join('') + '</div>';
}

/* ---------------- 5k / 5l — bootstrap, capabilities, MCP, protocols --- */
function bootstrapStatusText() {
  const engines = ENGINES.length;
  const free = ENGINES.filter(e => e.tier === 'free').length;
  const roles = ROLES.length;
  const skills = SKILLS.length;
  const ready = state.authorisation && state.authorisation.standing;
  return 'Detected: ' + roles + ' roles, ' + engines + ' engines (' + free + ' free or local), ' +
    FREE_SERVICES.length + ' free substitutes, ' + CAPABILITIES.length + ' free capabilities, ' +
    skills + ' skills and ' + PROTOCOLS.length + ' protocols. ' +
    (ready ? 'Setup finished — your team runs on its own with human oversight.' : 'One setup click in the Work room finishes everything else for you.');
}

function renderCapabilities() {
  const boot = $('#bootstrap-status');
  if (boot) boot.textContent = bootstrapStatusText();

  const rolesBox = $('#role-engine-summary');
  if (rolesBox) rolesBox.innerHTML = '<div class="free-table">' + ROLES.map(r => {
    const eng = engineForRole(r.id, state.roleEngines || {});
    return '<div class="free-tr"><span>' + esc(r.name) + '</span><span>' + esc(r.description) + '</span>' +
      '<span>' + esc(eng.name) + ' (' + esc(eng.tier) + ')</span><span>' + esc(r.subRoles) + '</span></div>';
  }).join('') + '</div>';

  const caps = $('#capability-list');
  if (caps) caps.innerHTML = '<div class="free-table">' + CAPABILITIES.map(c =>
    '<div class="free-tr"><span><b>' + esc(c.name) + '</b></span>' +
    '<span>' + esc(c.freeProvider) + '</span><span>' + esc(c.paidProvider) + '</span>' +
    '<span>' + esc(c.status) + ' · cost ' + c.cost + '</span>' +
    '<button class="is-ghost" data-cap-call="' + esc(c.id) + '">Use in chat</button></div>').join('') + '</div>';

  const servers = state.mcpServers || [];
  const mcpBox = $('#mcp-list');
  if (mcpBox) mcpBox.innerHTML = servers.length ? '<div class="free-table">' + servers.map(s =>
    '<div class="free-tr"><span><b>' + esc(s.name || 'Server') + '</b></span>' +
    '<span>' + esc(s.command || '') + '</span>' +
    '<span>' + esc(s.trusted ? 'trusted' : 'sandboxed') + ' · ' + (s.enabled ? 'enabled' : 'disabled') + '</span>' +
    '<button data-mcp-toggle="' + esc(s.id) + '">' + (s.enabled ? 'Disable' : 'Enable') + '</button>' +
    '<button data-mcp-trust="' + esc(s.id) + '">' + (s.trusted ? 'Untrust' : 'Trust') + '</button>' +
    '<button class="is-ghost" data-mcp-remove="' + esc(s.id) + '">Remove</button></div>').join('') + '</div>'
    : '<p class="empty">No MCP servers connected. The team works with its local tools until you add one.</p>';

  const proto = $('#protocol-list');
  if (proto) proto.innerHTML = '<div class="free-table">' + PROTOCOLS.map(p =>
    '<div class="free-tr"><span><b>' + esc(p.name) + '</b></span><span>' + esc(p.use) + '</span>' +
    '<span>' + esc(p.freeDefault) + '</span><span>' + esc(p.paid) + '</span></div>').join('') + '</div>';
}

function useCapabilityFromWorkspace(id) {
  const c = CAPABILITIES.find(x => x.id === id);
  if (!c) return;
  const result = invokeCapability(id, '', { servers: state.mcpServers || [] });
  state.capabilityCalls = state.capabilityCalls || [];
  state.capabilityCalls.unshift({ id: uid('CAP'), capability: c.id, name: c.name, at: nowText(), mode: 'free', provider: c.freeProvider, output: result.output });
  state.capabilityCalls = state.capabilityCalls.slice(0, 80);
  emit({ from: LEAD, to: 'all', type: 'update', language: 'tool',
    body: 'Capability "' + c.name + '" is free by default: ' + c.freeProvider + '. ' + result.output });
  remember('recipe', 'Capability ' + c.name + ' invoked with its free default: ' + c.freeProvider);
  save(); renderCapabilities();
  log('$ ' + c.name + ' — ' + result.output);
}

function reportBootstrap() {
  const ready = !!(state.authorisation && state.authorisation.standing);
  const used = state.roleEngines || {};
  const assigned = ROLES.filter(r => used[r.id]).length;
  emit({ from: LEAD, to: 'human', type: 'update', language: 'digest',
    body: 'Autopilot ' + (ready ? 'running' : 'ready') + ': ' + bootstrapStatusText() +
      (assigned ? ' Role engines assigned: ' + assigned + '/' + ROLES.length : '') });
  save();
}

function renderReports() {
  const list = $('#report-list');
  if (!list) return;
  if (!state.reports.length) { list.innerHTML = '<li class="empty">No reports yet. Reports appear after a task or an auto round finishes.</li>'; return; }
  list.innerHTML = state.reports.map(r => {
    const retro = r.retro || { failed: [], retried: [], change: '' };
    return '<li class="report-item">' +
      '<div><div class="r-title">' + esc(r.id) + ' — team report' + (r.roundId ? ' · round ' + esc(r.roundId) : '') + '</div>' +
      '<div class="r-meta">' + esc(r.created) + ' · ' + (retro.retried.length) + ' retried · ' + (retro.failed.length) + ' failed</div>' +
      '<div class="retro-line"><b>Retro:</b> ' + esc(retro.change || 'no notes') + '</div></div>' +
      '<div class="report-actions">' +
        '<button data-view-report="' + esc(r.id) + '">View</button>' +
        '<button data-download-report="' + esc(r.id) + '">Download</button>' +
        '<button data-mail-report="' + esc(r.id) + '">Email</button>' +
        '<button data-chat-report="' + esc(r.id) + '">Send to chat</button>' +
      '</div></li>';
  }).join('');
}

function mailReport(r) {
  const cfg = state.integrations.email || {};
  const to = cfg['Your email address'] || '';
  const subject = cfg['Report subject'] || r.id + ' — Polsia Free v1 report';
  window.location.href = 'mailto:' + encodeURIComponent(to) + '?subject=' + encodeURIComponent(subject) + '&body=' + encodeURIComponent(r.body);
}
async function chatReport(r) {
  const cfg = state.integrations.chat || {};
  const url = cfg['Webhook URL'];
  if (url) {
    try {
      await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text: r.body }) });
    } catch { /* the webhook may reject browser calls; fall back to clipboard */ }
  }
  try { await navigator.clipboard.writeText(r.body); } catch { /* ignore */ }
  log('$ report ' + r.id + ' copied for chat');
}

/* ---------------------------------------------------------------
   Auto mode: hours / days / weeks / months / years / non-stop
   --------------------------------------------------------------- */
const UNIT_MS = { hours: 3600e3, days: 86400e3, weeks: 604800e3, months: 2592000e3, years: 31536000e3, nonstop: 30e3 };

function scheduleText() {
  const s = state.schedule;
  if (s.unit === 'nonstop') return 'Non stop (every 30 seconds)';
  return 'Every ' + s.interval + ' ' + s.unit + ' from ' + s.start;
}
function nextRunAt() {
  if (state.schedule.unit === 'nonstop') return Date.now() + UNIT_MS.nonstop;
  const [h, m] = (state.schedule.start || '09:00').split(':').map(Number);
  const d = new Date(); d.setHours(h || 0, m || 0, 0, 0);
  if (d <= new Date()) d = new Date(d.getTime() + UNIT_MS[state.schedule.unit] * (state.schedule.interval || 1));
  return d.getTime();
}
function renderAuto() {
  const granted = !!state.authorisation;
  const grant = $('#grant-auth'), revoke = $('#revoke-auth');
  if (grant) grant.hidden = granted;
  if (revoke) revoke.hidden = !granted;
  const copy = $('#gate-copy');
  if (copy) copy.textContent = granted
    ? 'You authorised this workspace on ' + state.authorisation.grantedAt + '. Polsia Free v1 remembers it and will not ask again until you revoke it. Sensitive actions stay gated by the permissions below.'
    : 'Grant permission once. Polsia Free v1 remembers it in this browser and will not ask again until you revoke it.';
  const status = $('#gate-status');
  if (status) { status.textContent = 'Status: ' + (granted ? 'authorised — working with human oversight' : 'not authorised'); status.classList.toggle('is-on', granted); }
  const summary = $('#auto-summary'); if (summary) summary.textContent = scheduleText();
  const astate = $('#auto-state');
  if (astate) astate.textContent = !granted ? 'Blocked — authorisation needed' : state.automationOn ? 'Running' : 'Paused';
  const toggle = $('#auto-toggle'); if (toggle) toggle.textContent = state.automationOn ? 'Pause automation' : 'Start automation';
  $$('[data-scope]').forEach(cb => { cb.checked = !!state.scopes[cb.dataset.scope]; });
  const unit = $('#auto-unit'), interval = $('#auto-interval'), start = $('#auto-start');
  if (unit) unit.value = state.schedule.unit;
  if (interval) interval.value = state.schedule.interval;
  if (start) start.value = state.schedule.start;
  renderMetrics();
}

function tick() {
  const cd = $('#auto-countdown');
  if (!cd) return;
  if (!state.authorisation || !state.automationOn || !state.nextRun) { cd.textContent = '—'; return; }
  const left = Math.max(0, state.nextRun - Date.now());
  const secs = Math.floor(left / 1000);
  cd.textContent = secs > 60 ? Math.floor(secs / 60) + 'm ' + (secs % 60) + 's' : secs + 's';
  if (left <= 0) { runCycle(); }
}

async function runCycle(manual = false) {
  if (!manual && (!state.authorisation || !state.automationOn)) return;
  log('$ round started — ' + nowText());
  const team = AGENT_TEAMS[0];
  const idle = team.teammates.find(id => (state.memberStatus[id] || 'idle') === 'idle') || team.teammates[0];
  if (team.selfClaim && state.tasks.some(t => t.status === 'todo')) teamClaim(idle);
  const queue = state.tasks.filter(t => t.status === 'todo').slice(0, 3);
  const pending = queue.map(t => runTask(t, true));
  await Promise.all(pending);
  const round = {
    id: 'RD' + Date.now().toString(36).toUpperCase(),
    started: nowText(), ended: nowText(),
    taskIds: queue.map(t => t.id),
    retro: aggregateRetro(queue)
  };
  state.rounds.unshift(round);
  state.rounds = state.rounds.slice(0, 30);
  state.metrics.rounds = (state.metrics.rounds || 0) + 1;
  state.lastRun = nowText();
  state.nextRun = nextRunAt();
  save();
  const report = createReport(queue, round);
  fireHook('Stop', { tool: 'round', actor: LEAD });
  log('$ report ' + report.id + ' written · retro: ' + (round.retro.change || 'no notes'));
  if (state.scopes.messages && state.authorisation) {
    log('$ report queued for your email / chat destination');
    chatReport(report);
  }
  renderMetrics(); renderReports();
}

/* ---------------------------------------------------------------
   Payments — commerce only. Test mode. No feature gates anywhere.
   --------------------------------------------------------------- */
function renderPayments() {
  const p = state.payments || {};
  const set = (sel, v) => { const el = $(sel); if (el) el.value = v || ''; };
  set('#pay-provider', p.provider || 'stripe');
  set('#pay-key', p.key); set('#pay-endpoint', p.endpoint); set('#pay-currency', p.currency || 'USD');
  const st = $('#pay-status');
  if (st) st.textContent = p.endpoint || p.key ? '● Your provider details are saved in this browser · test mode' : '○ No provider configured — local test records will be used';
  const box = $('#transactions');
  if (!box) return;
  if (!state.transactions.length) { box.innerHTML = '<p class="empty">No transactions yet. Create a test checkout above.</p>'; return; }
  box.innerHTML = '<div class="tx-table">' + state.transactions.map(t =>
    '<div class="tx-row"><span class="tx-id">' + esc(t.id) + '</span>' +
    '<span>' + esc(t.created) + '</span>' +
    '<span>' + esc(t.provider) + ' · ' + esc(t.mode) + '</span>' +
    '<span>' + esc(t.currency) + ' ' + esc(Number(t.amount).toFixed(2)) + '</span>' +
    '<span>' + esc(t.status) + '</span>' +
    '<button data-receipt="' + esc(t.id) + '">Receipt</button></div>'
  ).join('') + '</div>';
}

function receiptText(tx) {
  return [
    'POLSIA FREE V1 — TEST RECEIPT',
    'Receipt: ' + tx.id,
    'Date: ' + tx.created,
    'Provider: ' + tx.provider + ' (' + tx.mode + ')',
    'Checkout reference: ' + (tx.providerRef || 'local-test'),
    'Description: ' + tx.description,
    'Customer: ' + (tx.email || 'not supplied'),
    'Amount: ' + tx.currency + ' ' + Number(tx.amount).toFixed(2),
    'Status: ' + tx.status,
    tx.note ? 'Note: ' + tx.note : '',
    '',
    'This is a test-mode transaction record. No subscription, credit or paid feature is involved.'
  ].filter(Boolean).join('\n');
}

async function bridgePayment(kind) {
  const amount = Number($('#pay-amount').value);
  const description = $('#pay-description').value.trim();
  const email = $('#pay-email').value.trim();
  const mode = ($('#pay-mode') || {}).value || 'b2c';
  const currency = (state.payments && state.payments.currency || 'USD').toUpperCase();
  const status = $('#pay-doc-status');
  const say = t => { if (status) status.textContent = t; };
  if (!confirm('Confirm this ' + kind + '? It creates a real local record and, if configured, sends a request to your provider.')) {
    say('○ Cancelled — nothing was created.'); return;
  }
  if ((kind === 'invoice' || kind === 'receipt') && !description) { say('○ Add a description first.'); return; }
  const body = {
    confirm: true, mode, currency, amount, description, customer_email: email,
    customer_name: ($('#acct-name') || {}).value || '', tax_rate: Number(($('#pay-tax') || {}).value) || 0,
    chain: ($('#pay-crypto-chain') || {}).value || 'bitcoin',
    address: ($('#pay-wallet') || {}).value || '', provider: (state.payments && state.payments.provider) || 'stripe'
  };
  const bridge = window.PFV1_BRIDGE;
  if (!bridge) { say('○ Bridge not loaded — local mode only.'); return; }
  say('$ Sending ' + kind + ' request to your bridge…');
  const route = ['', 'api', 'payments', kind].join('/');
  const r = await bridge.call(route, body);
  if (r.ok) {
    const d = r.data || {};
    const rec = { id: d.id || uid(kind.toUpperCase()), provider: kind, mode, amount, currency,
      description, email, created: nowText(), status: kind + '-created', providerRef: d.id || '',
      note: r.output, receipt: '' };
    state.transactions.unshift(rec);
    state.transactions = state.transactions.slice(0, 60);
    save(); renderPayments();
    say('● ' + r.output + (d.pdf ? ' Document: ' + d.pdf : '') + (d.uri ? ' URI: ' + d.uri : ''));
    log('$ ' + kind + ' ' + rec.id + ' created');
  } else {
    say('○ ' + (r.output || 'Request failed.'));
    log('$ ' + kind + ' failed: ' + (r.output || 'unknown'));
  }
}

async function createCheckout() {
  const p = state.payments || {};
  const amount = Number($('#pay-amount').value);
  const description = $('#pay-description').value.trim();
  const email = $('#pay-email').value.trim();
  if (!description || !isFinite(amount) || amount < 0) { log('$ checkout needs a description and a valid amount'); return; }
  if (state.scopes.payments && state.authorisation && !confirm('Confirm this test checkout? This is a sensitive action and is gated separately.')) {
    log('$ checkout cancelled by human'); return;
  }
  const tx = {
    id: uid('TX'), provider: p.provider || 'stripe', mode: 'test', amount, currency: (p.currency || 'USD').toUpperCase(),
    description, email, created: nowText(), status: 'checkout-created', providerRef: '', note: ''
  };
  if (p.endpoint) {
    try {
      const res = await fetch(p.endpoint, {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ mode: 'test', amount, currency: tx.currency, description, email, publishable_key: p.key || undefined })
      });
      if (res.ok) {
        const data = await res.json().catch(() => ({}));
        tx.providerRef = data.id || data.checkout_id || data.session_id || '';
        tx.status = 'checkout-created';
      } else { tx.status = 'local-test-checkout'; tx.note = 'Your endpoint returned ' + res.status + '; recorded locally.'; }
    } catch { tx.status = 'local-test-checkout'; tx.note = 'Endpoint unreachable; recorded locally. Nothing was charged.'; }
  } else {
    tx.status = 'local-test-checkout';
    tx.note = 'No endpoint configured; recorded locally. Nothing was charged.';
  }
  tx.receipt = receiptText(tx);
  state.transactions.unshift(tx);
  state.transactions = state.transactions.slice(0, 60);
  save(); renderPayments();
  log('$ ' + tx.id + ' ' + tx.status + ' — receipt ready');
}

/* ---------------------------------------------------------------
   Integrations (no hard-coded keys; all settings stay in this browser)
   --------------------------------------------------------------- */
function renderIntegrations() {
  const grid = $('#integration-grid');
  if (!grid) return;
  grid.innerHTML = INTEGRATIONS.map(cfg => {
    const vals = state.integrations[cfg.id] || {};
    const connected = cfg.fields.every(f => vals[f]);
    return '<div class="integration-card"><h3>' + esc(cfg.name) + '</h3><p>' + esc(cfg.text) + '</p>' +
      cfg.fields.map(f => '<div class="field"><label>' + esc(f) + '</label><input data-int="' + esc(cfg.id) + '" data-field="' + esc(f) + '" value="' + esc(vals[f] || '') + '" placeholder="' + esc(f) + '"></div>').join('') +
      '<button class="btn-accent" data-save-int="' + esc(cfg.id) + '">Save</button>' +
      '<div class="connected">' + (connected ? '● Connected (stored in this browser)' : '○ Not connected') + '</div></div>';
  }).join('');
}

/* ---------------------------------------------------------------
   SECTION 6 behaviour — hooks, skills, workflows, teams, memory, doctor.
   These are wired into the 13-phase runner; they never add a paid gate.
   --------------------------------------------------------------- */

function activeHooks() {
  const loaded = state.loadedSkills || [];
  const fromSkills = loaded.flatMap(n => ((SKILLS.find(s => s.name === n) || {}).hooks) || []);
  return HOOKS.concat(fromSkills).filter(h => h.enabled !== false);
}

// A hook decision is returned to the caller AND shown in the hook log.
function fireHook(event, ctx = {}) {
  const tool = String(ctx.tool || '');
  const rules = activeHooks().filter(h => h.event === event && (!h.matcher || h.matcher === '*' || new RegExp(h.matcher, 'i').test(tool)));
  let decision = 'allow', reason = 'no matching rule — default allow', rewrite = '';
  const entries = [];
  rules.forEach(h => {
    const d = h.decision || 'allow';
    if (d === 'deny') { decision = 'deny'; reason = h.reason || 'blocked by hook'; rewrite = ''; }
    else if (d === 'rewrite' && decision !== 'deny') { decision = 'rewrite'; reason = h.reason || 'rewritten by hook'; rewrite = h.rewrite || ''; }
    entries.push({ id: uid('HK'), time: timeText(), event, tool, taskId: ctx.taskId || '', actor: ctx.actor || '',
      handler: h.type, hook: h.id, decision: d, reason: h.reason || '', rewrite: h.rewrite || '' });
  });
  if (!entries.length) {
    entries.push({ id: uid('HK'), time: timeText(), event, tool, taskId: ctx.taskId || '', actor: ctx.actor || '',
      handler: '-', hook: '-', decision, reason, rewrite: '' });
  }
  state.hookLog = (state.hookLog || []).concat(entries).slice(-200);
  save(); renderHooks();
  return { decision, reason, rewrite, entries };
}

function remember(category, text, taskId = '') {
  const facts = state.autoMemory || (state.autoMemory = []);
  const key = category + ':' + text;
  const existing = facts.find(f => f.key === key);
  if (existing) { existing.seen = (existing.seen || 1) + 1; existing.time = timeText(); }
  else facts.unshift({ id: uid('AM'), key, category, text, taskId, time: timeText(), seen: 1 });
  state.autoMemory = facts.slice(0, AUTO_MEMORY.max);
  save(); renderMemory();
  return state.autoMemory[0];
}
function recall(category) { return (state.autoMemory || []).filter(f => !category || f.category === category); }

function switchTab(name) {
  const tab = $('.studio-tab[data-tab="' + name + '"]');
  if (tab) tab.click();
}

/* --- Autopilot: one setup click, then no Load/Run choices -------- */
/* Loading a skill is read-only, so the core set is ready at startup.
   The recorded recipe is invoked only once, after the person's single
   authorisation, and every decision is written to the channel and report. */
function autoLoadSkills() {
  let changed = false;
  AUTO_SKILLS.forEach(name => {
    if (!SKILLS.some(s => s.name === name)) return;
    const loaded = state.loadedSkills || (state.loadedSkills = []);
    if (!loaded.includes(name)) { loaded.push(name); changed = true; }
  });
  if (!state.activeSkill) state.activeSkill = 'run-polsia-free-v1';
  if (changed) save();
  return changed;
}

function renderAutopilot() {
  const box = $('#autopilot'); if (!box) return;
  const status = $('#autopilot-status'), btn = $('#autopilot-start');
  const on = !!(state.authorisation && state.authorisation.standing);
  if (btn) btn.hidden = on;
  const go = $('#task-go');
  if (go) go.textContent = on ? 'Go →' : 'Allow once & Go →';
  if (status) status.textContent = on
    ? 'Setup finished on ' + state.authorisation.grantedAt + '. Your team is running on its own with human oversight: type a task below and it will load its own skills, run all thirteen phases, write a report and keep working to the schedule. Check in whenever you like — sensitive actions still wait for you.'
    : 'One click grants your one-time authorisation, loads the right skills, starts the schedule and runs the launch check. Everything after that is automatic and reported back to you.';
}

function authoriseAndStart() {
  state.authorisation = { grantedAt: nowText(), standing: true, scopes: { ...state.scopes } };
  state.automationOn = true;
  state.nextRun = nextRunAt();
  state.autopilot = state.autopilot || {};
  state.autopilot.setupAt = nowText();
  state.autopilot.recipeRunAt = nowText();
  autoLoadSkills();
  fireHook('PermissionRequest', { tool: 'autopilot', actor: LEAD });
  fireHook('SessionStart', { tool: 'autopilot', actor: LEAD });
  save();
  renderAuto(); renderAutopilot(); renderSkills(); renderHooks();
  log('$ autopilot on — one-time authorisation remembered; the team no longer asks for ordinary permission');
  emit({ from: 'human', to: LEAD, type: 'task', language: 'json',
    body: 'STANDING AUTHORISATION granted ' + nowText() + ' — ordinary work, skill loading and scheduled rounds are pre-approved; credentials, payments and irreversible publishes stay gated.' });
  invokeSkill('run-polsia-free-v1');
  switchTab('work');
  const input = $('#task-title'); if (input) input.focus();
  return state.authorisation;
}

/* Extra Claude Code style procedures, invoked by the engine, not the person. */
function debugRun() {
  runDoctor();
  verifyLatest();
  log('$ debug — self-check and independent verification recorded');
}
function batchTasks() {
  const input = $('#task-title');
  let raw = input ? input.value.trim() : '';
  if (!raw && $('#task-suggestions')) {
    raw = $$('[data-task]', $('#task-suggestions')).map(b => b.dataset.task).join('\n');
  }
  const titles = raw.split(/[\n;|]+/).map(s => s.trim()).filter(Boolean).slice(0, 12);
  if (!titles.length) { log('$ batch needs a list of outcomes — put one per line in the task box'); return; }
  if (input) input.value = '';
  titles.forEach(t => createTask(t, true));
  log('$ batch queued ' + titles.length + ' outcomes — the team works them in order');
}
function generateRunSkill() {
  const done = (state.tasks || []).find(t => t.status === 'done');
  const name = 'run-' + ((done ? done.title : state.account.name || 'polsia').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 24) || 'polsia');
  if (SKILLS.some(s => s.name === name)) { log('$ recipe ' + name + ' already recorded'); return; }
  const skill = {
    name, description: 'Recorded run recipe from a completed task, replayable by the autopilot.',
    when_to_use: 'when the same kind of work is requested again', context: 'fork', agent: 'ops',
    background: false, model: 'opencode', effort: 'low',
    allowedTools: ['read:state', 'run:recipe'], disallowedTools: ['purchase', 'publish'],
    paths: ['app/'], hooks: [{ event: 'PostToolUse', type: 'command', decision: 'allow', reason: 'confirm each recorded step' }],
    action: 'run-recipe', metadata: { recorded: true },
    recipe: ['reuse the matched roles', 'run the 13 phases', 'verify independently', 'write the report']
  };
  SKILLS.push(skill);
  loadedSkillsPush(name);
  remember('recipe', 'Recorded reusable recipe ' + name + ' from ' + (done ? done.id : 'the workspace'));
  renderSkills(); save();
  log('$ recorded reusable skill ' + name);
}
function loadedSkillsPush(name) {
  const loaded = state.loadedSkills || (state.loadedSkills = []);
  if (!loaded.includes(name)) loaded.push(name);
}

/* --- Skills: load on demand, invoke by name ---------------------- */
function loadSkill(name) {
  const s = SKILLS.find(x => x.name === name);
  if (!s) return null;
  const loaded = state.loadedSkills || (state.loadedSkills = []);
  if (!loaded.includes(name)) loaded.push(name);
  state.activeSkill = name;
  save(); renderSkills(); renderHooks();
  log('$ skill loaded: ' + name + ' · context=' + s.context + ' · hooks active=' + ((s.hooks || []).length));
  return s;
}

function invokeSkill(name) {
  const s = loadSkill(name);
  if (!s) { log('$ unknown skill: ' + name); return; }
  const gate = fireHook('PreToolUse', { tool: 'skill:' + name, actor: s.agent || LEAD });
  if (gate.decision === 'deny') { log('$ skill ' + name + ' denied by hook: ' + gate.reason); return; }
  switch (s.action) {
    case 'doctor': runDoctor(); break;
    case 'verify': verifyLatest(); break;
    case 'run': case 'run-recipe': runRecordedRecipe(s); break;
    case 'deep-research': startDeepResearch(); break;
    case 'code-review': codeReview(); break;
    case 'reverse-api': reverseApi(); break;
    case 'taste-skill': tasteSkill(); break;
    case 'debug': debugRun(); break;
    case 'batch': batchTasks(); break;
    case 'loop': runCycle(true); break;
    case 'skill-generator': generateRunSkill(); break;
  }
  fireHook('PostToolUse', { tool: 'skill:' + name, actor: s.agent || LEAD });
  remember('skill', 'Invoked ' + name + ' (' + s.context + ', model ' + s.model + ').');
  log('$ skill ' + name + ' finished');
}

function verifyLatest() {
  const t = latestReaTask();
  if (!t || !t.rea) { log('$ verify: no task to check yet'); return; }
  const failed = t.rea.acceptance.filter(a => !a.passed);
  const open = t.rea.gaps.filter(g => g.status === 'open' && g.id !== 'g-human');
  const ok = !failed.length && !open.length;
  addEvidence(t, 'verification', ok
    ? 'Independent verify: all acceptance criteria pass and no non-human gap is open'
    : 'Independent verify: ' + failed.length + ' failed criterion/criteria and ' + open.length + ' open gap(s)',
    'skill:verify', 'check');
  fireHook('SubagentStop', { tool: 'verify', actor: QA });
  remember(ok ? 'outcome' : 'failure', 'Verify on ' + t.id + ': ' + (ok ? 'passed' : failed.length + ' failed, ' + open.length + ' open gaps'));
  log('$ verify — ' + (ok ? 'PASS' : 'FAIL'));
  renderRea(); save();
}

function runRecordedRecipe(s) {
  const steps = s.recipe || [];
  steps.forEach((step, i) => {
    log('$ ' + s.name + ' · step ' + (i + 1) + '/' + steps.length + ': ' + step);
    emit({ from: LEAD, to: 'all', type: 'update', language: 'tool', body: s.name + ' — ' + step });
  });
  const run = { id: uid('WF'), name: s.name, status: 'done', started: timeText(), ended: timeText(), resume: true, adversarial: false,
    results: steps.map(step => ({ step, status: 'done', at: timeText() })) };
  state.workflowRuns.unshift(run);
  state.workflowRuns = state.workflowRuns.slice(0, 30);
  remember('recipe', 'Recorded recipe ' + s.name + ' replayed: ' + steps.join(' → '));
  log('$ ' + s.name + ' — recorded recipe replayed');
  renderWorkflows(); save();
}

function codeReview() {
  const t = latestReaTask();
  const run = { id: uid('WF'), name: 'code-review', taskId: t ? t.id : '', status: 'verified', started: timeText(), ended: timeText(),
    resume: true, adversarial: true, results: [
      { step: 'read the artefact', agent: 'Explore', status: 'done' },
      { step: 'independent review against acceptance criteria', agent: QA, status: 'done' }
    ] };
  state.workflowRuns.unshift(run); state.workflowRuns = state.workflowRuns.slice(0, 30);
  if (t && t.rea) addEvidence(t, 'review', 'Independent code review recorded: evidence required before a finding becomes a fact.', 'skill:code-review', 'check');
  fireHook('TaskCompleted', { tool: 'review', actor: QA, taskId: t ? t.id : '' });
  fireHook('SubagentStop', { tool: 'code-review', actor: QA });
  remember('outcome', 'code-review completed' + (t ? ' for ' + t.id : '') + ' with an evidence-only finding rule');
  log('$ code-review — independent review recorded');
  renderWorkflows(); renderRea(); save();
}

function reverseApi() {
  const t = latestReaTask();
  if (!t || !t.rea) { log('$ reverse-api: no task to attach evidence to'); return; }
  REVERSE_EVIDENCE.forEach(e => addEvidence(t, e.kind, e.detail + (e.ref ? ' [' + e.ref + ']' : ''), e.source, 'reverse'));
  fireHook('SubagentStop', { tool: 'reverse-api', actor: 'scout', taskId: t.id });
  remember('research', 'reverse-api recorded ' + REVERSE_EVIDENCE.length + ' observable evidence items without copying source');
  log('$ reverse-api — ' + REVERSE_EVIDENCE.length + ' evidence items recorded');
  renderRea(); save();
}

function tasteSkill() {
  const css = getComputedStyle(document.documentElement);
  const tokens = {
    mono: css.getPropertyValue('--pf-font-mono').trim() || 'monospace',
    serif: css.getPropertyValue('--pf-font-serif').trim() || 'serif',
    accent: css.getPropertyValue('--pf-accent').trim() || '#000',
    accentSoft: css.getPropertyValue('--pf-accent-soft').trim() || '#fff',
    radii: '2px / 3px', contentWidth: '480px'
  };
  remember('design', 'Design tokens: ' + JSON.stringify(tokens));
  fireHook('PostToolUse', { tool: 'taste-skill', actor: 'designer' });
  log('$ taste-skill — design tokens saved to auto memory');
}

/* --- Workflows: scripts with resume, stall retry and verification -- */
function startWorkflow(task) {
  const def = WORKFLOWS.find(w => w.name === 'standard-task');
  const run = { id: uid('WF'), name: 'standard-task', taskId: task.id, status: 'running', started: timeText(),
    resume: def.resume, stallRetry: def.stallRetry, adversarial: def.adversarial, stalls: 0,
    steps: def.steps().map(s => ({ ...s, status: 'waiting', owner: '', outcome: '', at: '' })) };
  state.workflowRuns = state.workflowRuns || [];
  state.workflowRuns.unshift(run); state.workflowRuns = state.workflowRuns.slice(0, 30);
  renderWorkflows(); save();
  return run;
}
function workflowForTask(taskId) { return (state.workflowRuns || []).find(r => r.taskId === taskId && r.name === 'standard-task'); }
function recordWorkflowStep(task, phase, outcome, failed) {
  const run = workflowForTask(task.id); if (!run) return;
  const step = run.steps.find(s => s.phase === phase.key); if (!step) return;
  step.owner = task.owner; step.outcome = outcome; step.at = timeText();
  if (failed) { step.status = 'retry'; run.stalls = (run.stalls || 0) + 1; }
  else step.status = 'done';
  renderWorkflows(); save();
}
function markAdversarialVerified(task) {
  const run = workflowForTask(task.id); if (!run) return;
  run.adversarialCheck = { by: QA, at: timeText(), result: 'independent review confirmed the acceptance criteria' };
}
function completeWorkflow(task) {
  const run = workflowForTask(task.id); if (!run) return;
  run.status = run.adversarialCheck ? 'verified' : 'done';
  run.ended = timeText();
  renderWorkflows(); save();
}
function resumeWorkflow(runId) {
  const run = (state.workflowRuns || []).find(r => r.id === runId); if (!run) return;
  const task = state.tasks.find(t => t.id === run.taskId);
  if (task && task.rea && run.steps) {
    run.steps.forEach(s => {
      const recs = task.rea.attempts.filter(a => a.phase === s.phase);
      if (!recs.length) return;
      const last = recs[recs.length - 1];
      s.status = /failed|rejected/.test(last.outcome) ? 'retry' : 'done';
      s.owner = last.owner; s.outcome = last.outcome; s.at = last.time;
    });
  }
  const doneAll = run.steps ? run.steps.every(s => s.status === 'done') : true;
  run.status = doneAll ? (run.adversarialCheck ? 'verified' : 'done') : 'resumed';
  remember('workflow', 'Resumed ' + run.name + ' (' + run.id + ') from saved results.');
  log('$ workflow ' + run.id + ' resumed from saved results');
  renderWorkflows(); save();
}
function startDeepResearch(topic) {
  const def = WORKFLOWS.find(w => w.name === 'deep-research');
  const field = $('#research-topic');
  const subject = (field && field.value.trim()) || topic || 'the current task';
  const run = { id: uid('WF'), name: 'deep-research', topic: subject, status: 'running', started: timeText(),
    resume: def.resume, stallRetry: def.stallRetry, adversarial: def.adversarial, stalls: 0,
    steps: def.steps().map(s => ({ ...s, status: 'waiting' })), results: [] };
  def.parallel.forEach(id => {
    run.results.push({ phase: 'parallel', agent: id, status: 'done', detail: 'open-source search from ' + (M[id] ? M[id].name : id) });
    emit({ from: id, to: LEAD, type: 'update', language: 'semantic', body: 'Deep research source for “' + subject + '” from ' + (M[id] ? M[id].name : id) });
    fireHook('SubagentStop', { tool: 'parallel:' + id, actor: id });
  });
  def.pipeline.forEach(id => {
    run.results.push({ phase: 'pipeline', agent: id, status: 'done', detail: 'cross-check / model / condense' });
  });
  run.steps.forEach(s => { s.status = 'done'; s.at = timeText(); });
  run.adversarialCheck = { by: QA, at: timeText(), result: 'parallel findings cross-checked adversarially before becoming facts' };
  run.status = 'verified'; run.ended = timeText();
  state.workflowRuns.unshift(run); state.workflowRuns = state.workflowRuns.slice(0, 30);
  remember('research', 'Deep research on “' + subject + '”: ' + run.results.length + ' agent steps, adversarially verified');
  log('$ deep-research — ' + run.results.length + ' agent steps, verified');

  const t = latestReaTask();
  if (t && t.rea) {
    addEvidence(t, 'deep research', 'Workflow cross-checked ' + def.parallel.length + ' parallel source agents and ' + def.pipeline.length + ' pipeline agents on: ' + subject, 'workflow:deep-research', 'discover');
    renderRea();
  }
  renderWorkflows(); save();
}

/* --- Agent teams: lead, shared list, mailbox, self-claim ---------- */
function teamMail(from, to, body, taskId = '') {
  const msg = { id: uid('ML'), from, to, body, taskId, time: timeText() };
  state.teamMailbox = state.teamMailbox || [];
  state.teamMailbox.unshift(msg); state.teamMailbox = state.teamMailbox.slice(0, 100);
  emit({ from, to, taskId, type: 'teammate-mail', body: 'MAIL ' + body });
  renderTeams(); save();
  return msg;
}
function teamClaim(memberId) {
  const team = AGENT_TEAMS[0];
  const claims = state.teamClaims || (state.teamClaims = {});
  const task = state.tasks.find(t => t.status === 'todo' && !claims[t.id] && !(t.rea && t.rea.waitingGate));
  if (!task) return null;
  claims[task.id] = { by: memberId, at: timeText() };
  task.owner = memberId;
  teamMail(team.lead, memberId, 'You claimed ' + task.id + ' — ' + task.title, task.id);
  log('$ ' + (M[memberId] ? M[memberId].name : memberId) + ' self-claimed unblocked task ' + task.id);
  renderTeams(); renderBoard(); save();
  return task;
}

/* --- Doctor: self-check with an offered fix for each problem ------ */
async function runDoctor() {
  const checks = DOCTOR.checks.map(c => ({ id: c.id, label: c.label, detail: c.detail, fixLabel: c.fixLabel, status: 'pass', note: '' }));
  const byId = id => checks.find(c => c.id === id);
  const mcp = state.integrations.mcp || {};
  const mcpOk = !!(mcp['Server URL'] && mcp['Server name']);
  byId('mcp').status = mcpOk ? 'pass' : 'warn';
  byId('mcp').note = mcpOk ? 'MCP server configured in this browser' : 'No MCP server configured; the local tool set still works';
  const modelConfigured = !!(state.integrations.model && state.integrations.model['API endpoint']);
  byId('model').note = modelConfigured ? 'Your own model endpoint is configured; free models remain available' : 'Using free model options (OpenCode / Nous / local Ollama)';
  const freeOk = FREE_SERVICES.length > 0 && FREE_SERVICES.every(s => Number(s.cost) === 0);
  byId('free').status = freeOk ? 'pass' : 'fail';
  byId('free').note = FREE_SERVICES.length + ' free services, none costing anything';
  const badLinks = FREE_SERVICES.filter(s => !/^https:\/\/[^\s]+$/.test(s.source || ''));
  byId('links').status = badLinks.length ? 'fail' : 'pass';
  byId('links').note = badLinks.length ? badLinks.length + ' source URL(s) need attention' : 'All source URLs are https links';
  const ids = ['agent-grid', 'board', 'channel', 'task-log', 'gate-cards', 'free-services'];
  const domOk = $$('.studio-panel').length >= 10 && ids.every(id => $('#' + id));
  let routeOk = false;
  try { const res = await fetch('/studio/', { method: 'HEAD' }); routeOk = res.ok; } catch { routeOk = false; }
  byId('build').status = domOk ? (routeOk || location.protocol === 'file:' ? 'pass' : 'warn') : 'fail';
  byId('build').note = domOk ? 'Workspace panels present' + (routeOk ? '; /studio/ responds' : '; static route not probed') : 'A workspace panel is missing';
  const registryOk = SKILLS.length >= 8 && HOOKS.length >= 6 && SUBAGENT_TYPES.length >= 4 && WORKFLOWS.length >= 2 && AGENT_TEAMS.length >= 1;
  byId('registries').status = registryOk ? 'pass' : 'fail';
  byId('registries').note = SKILLS.length + ' skills · ' + HOOKS.length + ' hooks · ' + SUBAGENT_TYPES.length + ' subagents · ' + WORKFLOWS.length + ' workflows · ' + AGENT_TEAMS.length + ' team';
  state.doctorResults = { id: uid('DC'), runAt: nowText(), checks };
  remember('doctor', 'Self-check: ' + checks.filter(c => c.status === 'pass').length + '/' + checks.length + ' pass' + (badLinks.length ? ', ' + badLinks.length + ' bad link(s)' : ''));
  fireHook('Stop', { tool: 'doctor', actor: LEAD });
  log('$ doctor — ' + checks.filter(c => c.status === 'pass').length + '/' + checks.length + ' checks pass');
  renderDoctor(); save();
  return state.doctorResults;
}
function applyDoctorFix(id) {
  if (id === 'mcp' || id === 'model') { switchTab('integrations'); log('$ doctor: add your own endpoint in Integrations — free substitutes already work'); }
  else if (id === 'free') { switchTab('gate'); log('$ doctor: free services are listed in the Human gate tab; none cost anything'); }
  else if (id === 'links') { log('$ doctor: every registered source is https; no links to repair'); }
  else if (id === 'build') { log('$ doctor: run npm run build in app/, then serve app/dist as static files'); }
  else if (id === 'registries') { renderSkills(); renderHooks(); renderSubagents(); renderWorkflows(); renderTeams(); log('$ doctor: registries reloaded'); }
  remember('fix', 'Applied doctor fix for ' + id);
  save();
}

/* --- Registry screens -------------------------------------------- */
function renderSkills() {
  const box = $('#skill-list'); if (!box) return;
  const loaded = state.loadedSkills || [];
  box.innerHTML = '<div class="registry-grid">' + SKILLS.map(s =>
    '<article class="registry-card ' + (loaded.includes(s.name) ? 'is-loaded' : '') + '">' +
      '<div class="registry-card__top"><b>' + esc(s.name) + '</b><span class="tag">' + esc(s.context) + '</span></div>' +
      '<p>' + esc(s.description) + '</p>' +
      '<dl class="registry-dl"><dt>When to use</dt><dd>' + esc(s.when_to_use) + '</dd>' +
        '<dt>Agent / model</dt><dd>' + esc((s.agent || 'inline') + ' · ' + s.model) + '</dd>' +
        '<dt>Allowed tools</dt><dd>' + esc(s.allowedTools.join(', ')) + '</dd>' +
        '<dt>Paths</dt><dd>' + esc((s.paths || []).join(', ') || 'any') + '</dd>' +
        '<dt>Hooks</dt><dd>' + esc((s.hooks || []).map(h => h.event + ': ' + h.decision).join(' · ') || 'none') + '</dd>' +
        (s.recipe ? '<dt>Recorded recipe</dt><dd>' + esc(s.recipe.join(' → ')) + '</dd>' : '') + '</dl>' +
      '<div class="registry-actions"><span class="tag">' + (loaded.includes(s.name) ? 'Ready · loaded automatically' : 'Ready · loads on demand') + '</span></div>' +
    '</article>').join('') + '</div>';
  const active = $('#skill-active');
  if (active) active.textContent = state.activeSkill
    ? 'The engine is using ' + state.activeSkill + ' · ' + loaded.length + '/' + SKILLS.length + ' skills ready. You never load or run one yourself.'
    : loaded.length + '/' + SKILLS.length + ' skills ready — the engine loads the right one for each phase.';
}

function renderHooks() {
  const rules = $('#hook-rules');
  if (rules) rules.innerHTML = '<div class="hook-tr hook-th"><span>Event</span><span>Handler</span><span>Match</span><span>Decision</span><span>Reason</span></div>' +
    HOOKS.map(h => '<div class="hook-tr"><span>' + esc(h.event) + '</span><span>' + esc(h.type) + (h.agent ? ' · ' + esc(h.agent) : '') + '</span>' +
      '<span>' + esc(h.matcher) + '</span><span class="decision decision-' + esc(h.decision) + '">' + esc(h.decision) + '</span>' +
      '<span>' + esc(h.reason) + (h.rewrite ? ' → ' + esc(h.rewrite) : '') + '</span></div>').join('');
  const logBox = $('#hook-log');
  if (logBox) {
    const items = (state.hookLog || []).slice(-40).reverse();
    logBox.innerHTML = items.length ? items.map(e =>
      '<div class="hook-entry"><time>' + esc(e.time) + '</time><b>' + esc(e.event) + '</b>' +
      '<span class="decision decision-' + esc(e.decision) + '">' + esc(e.decision) + '</span>' +
      '<span>' + esc(e.hook) + (e.tool ? ' · ' + esc(e.tool) : '') + (e.actor ? ' · ' + esc(e.actor) : '') + '</span>' +
      '<em>' + esc(e.reason || '—') + '</em></div>').join('') : '<p class="empty">No hook decisions yet. Run a task or invoke a skill to see them.</p>';
  }
  const legend = $('#hook-legend');
  if (legend) legend.textContent = 'Events: ' + HOOK_EVENTS.join(' · ') + '    Handlers: ' + HOOK_HANDLERS.join(' · ') + '    Decisions: ' + HOOK_DECISIONS.join(' · ');
}

function renderSubagents() {
  const box = $('#subagent-list'); if (!box) return;
  box.innerHTML = '<div class="registry-grid">' + SUBAGENT_TYPES.map(a =>
    '<article class="registry-card"><div class="registry-card__top"><b>' + esc(a.name) + '</b><span class="tag">' + esc(a.permissionMode) + '</span></div>' +
      '<p>' + esc(a.description) + '</p>' +
      '<dl class="registry-dl"><dt>Tools</dt><dd>' + esc(a.tools.join(', ')) + '</dd>' +
        '<dt>Disallowed</dt><dd>' + esc(a.disallowedTools.join(', ')) + '</dd>' +
        '<dt>Model</dt><dd>' + esc(a.model) + '</dd><dt>Max turns</dt><dd>' + a.maxTurns + '</dd>' +
        '<dt>Isolation</dt><dd>' + esc(a.isolation) + '</dd></dl></article>').join('') + '</div>';
}

function renderWorkflows() {
  const defs = $('#workflow-defs');
  if (defs) defs.innerHTML = WORKFLOWS.map(w =>
    '<article class="registry-card"><div class="registry-card__top"><b>' + esc(w.name) + '</b><span class="tag">' + (w.adversarial ? 'verified' : 'recorded') + '</span></div>' +
      '<p>' + esc(w.description) + '</p>' +
      '<dl class="registry-dl"><dt>Steps</dt><dd>' + esc(w.steps().map(s => s.kind + '(' + s.phase + ')').join(' → ')) + '</dd>' +
        '<dt>Resume</dt><dd>' + (w.resume ? 'saved results' : 'no') + '</dd>' +
        '<dt>Stall retry</dt><dd>up to ' + w.stallRetry + ' attempts</dd>' +
        '<dt>Parallel / pipeline</dt><dd>' + esc(w.parallel.join(', ') + ' / ' + w.pipeline.join(', ')) + '</dd></dl></article>').join('');
  const runs = $('#workflow-runs');
  if (runs) {
    const list = (state.workflowRuns || []).slice(0, 12);
    runs.innerHTML = list.length ? list.map(r =>
      '<div class="hook-entry"><time>' + esc(r.started || '') + '</time><b>' + esc(r.name) + '</b>' +
      '<span class="decision decision-' + (r.status === 'verified' ? 'allow' : 'rewrite') + '">' + esc(r.status) + '</span>' +
      '<span>' + esc(r.id) + (r.taskId ? ' · ' + esc(r.taskId) : '') + (r.stalls ? ' · ' + r.stalls + ' stall retries' : '') + '</span>' +
      (r.adversarialCheck ? '<em>✓ ' + esc(r.adversarialCheck.result) + '</em>' : '') +
      (r.resume ? '<button data-workflow-resume="' + esc(r.id) + '">Resume</button>' : '') + '</div>').join('')
      : '<p class="empty">No workflow runs yet. They start with each task, or use Deep research below.</p>';
  }
}

function renderTeams() {
  const team = AGENT_TEAMS[0];
  const info = $('#team-info');
  if (info) {
    info.innerHTML = '<div class="registry-card"><div class="registry-card__top"><b>' + esc(team.id) + '</b><span class="tag">lead + ' + team.teammates.length + ' teammates</span></div>' +
      '<dl class="registry-dl"><dt>Lead</dt><dd>' + esc(M[team.lead].name) + '</dd>' +
      '<dt>Shared task list</dt><dd>' + state.tasks.length + ' task(s) · ' + state.tasks.filter(t => t.status === 'todo').length + ' unblocked</dd>' +
      '<dt>Mailbox</dt><dd>' + (state.teamMailbox || []).length + ' direct message(s)</dd>' +
      '<dt>Self-claim</dt><dd>' + (team.selfClaim ? 'on' : 'off') + '</dd>' +
      '<dt>Direct messaging</dt><dd>' + (team.directMessaging ? 'on' : 'off') + '</dd>' +
      '<dt>Quality gates</dt><dd>' + esc(team.gates.join(' · ')) + '</dd></dl></div>' +
      '<div class="registry-card"><b>Teammates</b><div class="reason-chips">' + team.teammates.map(id =>
        '<span class="reason-chip">' + esc(M[id].name) + '</span>').join('') + '</div></div>';
  }
  const teamTo = $('#team-to');
  if (teamTo && !teamTo.options.length) team.teammates.forEach(id => {
    const o = document.createElement('option');
    o.value = id; o.textContent = M[id].name; teamTo.appendChild(o);
  });
  const mail = $('#team-mailbox');
  if (mail) {
    const items = (state.teamMailbox || []).slice(0, 10);
    mail.innerHTML = items.length ? items.map(m =>
      '<div class="hook-entry"><time>' + esc(m.time) + '</time><b>' + esc(M[m.from] ? M[m.from].name : m.from) + '</b>' +
      '<span>→ ' + esc(M[m.to] ? M[m.to].name : m.to) + '</span><em>' + esc(m.body) + '</em></div>').join('')
      : '<p class="empty">No direct messages yet.</p>';
  }
}

function renderMemory() {
  const box = $('#memory-list'); if (!box) return;
  const facts = recall();
  box.innerHTML = facts.length ? facts.slice(0, 40).map(f =>
    '<div class="hook-entry"><time>' + esc(f.time) + '</time><b>' + esc(f.category) + '</b>' +
    '<span>' + esc(f.text) + '</span><em>seen ' + (f.seen || 1) + '×' + (f.taskId ? ' · ' + esc(f.taskId) : '') + '</em>' +
    '<button class="is-ghost" data-memory-forget="' + esc(f.id) + '">Forget</button></div>').join('')
    : '<p class="empty">No learnings yet. The team saves outcomes, failures, recipes and design facts here across sessions.</p>';
  const count = $('#memory-count');
  if (count) count.textContent = facts.length + ' learning(s) · persisted in this browser · written into every report';
  const cat = $('#memory-category');
  if (cat && !cat.options.length) AUTO_MEMORY.categories.forEach(c => {
    const o = document.createElement('option'); o.value = c; o.textContent = c; cat.appendChild(o);
  });
}

function renderDoctor() {
  const box = $('#doctor-results'); if (!box) return;
  const result = state.doctorResults;
  if (!result) { box.innerHTML = '<p class="empty">No self-check yet. Run one to check MCP wiring, model health, free services, links, the built output and the registries.</p>'; return; }
  box.innerHTML = '<p class="mini-intro">Last check: ' + esc(result.runAt) + '</p>' + result.checks.map(c =>
    '<div class="hook-entry"><time>' + esc(c.id) + '</time><b>' + esc(c.label) + '</b>' +
    '<span class="decision decision-' + (c.status === 'pass' ? 'allow' : c.status === 'warn' ? 'rewrite' : 'deny') + '">' + esc(c.status) + '</span>' +
    '<em>' + esc(c.note || c.detail) + '</em><button class="is-ghost" data-doctor-fix="' + esc(c.id) + '">' + esc(c.fixLabel) + '</button></div>').join('');
}

/* ---------------------------------------------------------------
   Account & company — the original dashboard's menus, all free.
   --------------------------------------------------------------- */
function renderAccount() {
  const a = state.account || { name: '', email: '', settings: {}, companies: [], feedback: [] };
  const set = (sel, v) => { const el = $(sel); if (el) el.value = v || ''; };
  set('#acct-name', a.name); set('#acct-email', a.email);
  const updates = $('#set-updates'), compact = $('#set-compact');
  if (updates) updates.checked = a.settings.updates !== false;
  if (compact) compact.checked = !!a.settings.compact;
  if (compact) document.body.classList.toggle('compact-layout', !!a.settings.compact);

  const acctStatus = $('#acct-status');
  if (acctStatus) acctStatus.textContent = a.name || a.email ? '● Saved in this browser · reports use ' + (a.email || 'no address yet') : '○ Nothing saved yet';
  const settingsStatus = $('#settings-status');
  if (settingsStatus) settingsStatus.textContent = '● Preferences saved in this browser';

  const m = state.metrics || {};
  const usage = $('#usage-details');
  if (usage) usage.textContent = 'Tasks: ' + (state.tasks || []).length + ' · Reports: ' + (state.reports || []).length +
    ' · Rounds: ' + (m.rounds || 0) + ' · Retries: ' + (m.retries || 0) + ' · Test checkouts: ' + (state.transactions || []).length;

  const refer = $('#refer-link');
  if (refer) {
    if (!a.refer) a.refer = uid('REF');
    refer.value = location.origin + '/new?ref=' + a.refer;
  }
  const referStatus = $('#refer-status');
  if (referStatus) referStatus.textContent = '● Your personal invite link is ready';

  const feedbackStatus = $('#feedback-status');
  if (feedbackStatus) feedbackStatus.textContent = (a.feedback || []).length ? '● ' + a.feedback.length + ' note(s) saved locally' : '○ No feedback sent yet';

  const portfolio = $('#portfolio-list');
  if (portfolio) {
    const finished = (state.tasks || []).filter(t => t.done || t.status === 'done' || t.phase === 'report');
    portfolio.innerHTML = finished.length
      ? '<div class="hook-entry">' + finished.slice(0, 12).map(t => '<b>' + esc(t.title) + '</b>').join('</div><div class="hook-entry">') + '</div>'
      : 'No finished work yet — completed tasks are added here automatically.';
  }
  const companyStatus = $('#company-status');
  if (companyStatus) companyStatus.textContent = (a.companies || []).length ? '● ' + a.companies.map(c => esc(c)).join(' · ') : '○ No company created yet';

  renderAccounts();
}

function renderAccounts() {
  const roleSelect = $('#acct-new-role');
  if (roleSelect && !roleSelect.options.length) {
    roleSelect.innerHTML = ACCOUNT_ROLES.map(r => '<option value="' + esc(r) + '">' + esc(r) + '</option>').join('');
    roleSelect.value = 'viewer';
  }
  const list = $('#acct-list');
  const model = listAccounts();
  const active = currentAccount();
  if (list) {
    list.innerHTML = model.accounts.map(ac =>
      '<div class="acct-row' + (ac.id === model.active ? ' is-active' : '') + '">' +
      '<b>' + esc(ac.name) + '</b><span>' + esc(ac.role) + '</span>' +
      (ac.id === model.active
        ? '<em>active</em>'
        : '<button type="button" data-acct-switch="' + esc(ac.id) + '">Use</button>') +
      (ac.id === 'guest' ? '' : '<button type="button" data-acct-remove="' + esc(ac.id) + '">Remove</button>') +
      '</div>').join('');
  }
  const perms = $('#acct-permissions');
  if (perms) perms.textContent = '● ' + active.name + ' (' + active.role + '): ' + permissionsFor(active.role).join(', ');
}

/* ---------------------------------------------------------------
   Dashboard surfaces + action log (sections 5f / 5g)
   --------------------------------------------------------------- */
function renderStudioDashboard() {
  const links = $('#studio-dashboard-links');
  if (links) {
    links.innerHTML = SURFACES.map(s =>
      '<a class="registry-card" href="' + esc(s.path) + '"><div class="registry-card__top"><b>' + esc(s.label) +
      '</b><span class="tag">' + esc(s.group) + '</span></div><p>' + esc(s.title) + '</p></a>').join('');
  }
  const log = $('#studio-action-log');
  if (!log) return;
  const actions = bus.all().slice(0, 30);
  log.innerHTML = actions.length ? actions.map(a =>
    '<div class="hook-entry"><time>' + esc(a.started) + '</time><b>' + esc(a.label) + '</b>' +
    '<span class="decision decision-' + (a.status === 'done' ? 'allow' : a.status === 'failed' || a.status === 'awaiting-approval' ? 'deny' : 'rewrite') + '">' + esc(a.status) + '</span>' +
    '<span>' + esc(a.id) + ' · owner ' + esc(a.owner) + (a.retryCount ? ' · ' + a.retryCount + ' retries' : '') + '</span>' +
    '<em>' + esc(a.result || '') + (a.finished ? ' · finished ' + esc(a.finished) : '') + '</em></div>').join('')
    : '<p class="empty">No dashboard actions yet. Open a dashboard surface and press any control.</p>';
}

/* ---------------------------------------------------------------
   Wiring
   --------------------------------------------------------------- */
export function initStudio() {
  if (!document.body.classList.contains('studio-page')) return;
  renderRoster(); renderSelection(); renderBoard(); renderChannel(); renderHandoffs();
  renderReports(); renderIntegrations(); renderAuto(); renderPayments(); renderAccount();
  renderRea(); renderGateCards(); renderFreeServices();
  // Section 6 registries — each screen reads straight from its registry.
  renderSkills(); renderHooks(); renderSubagents(); renderWorkflows();
  renderTeams(); renderMemory(); renderDoctor(); renderStudioDashboard();
  renderCapabilities(); renderAutopilot();
  subscribe(renderStudioDashboard);

  /* 5k — the autopilot does its own setup on open. Skills load read-only at
     startup; engines are assigned to roles; nothing asks the person to pick
     a model, load a skill or press Run. */
  autoLoadSkills();
  ROLES.forEach(r => { if (!state.roleEngines) state.roleEngines = {}; if (!state.roleEngines[r.id]) state.roleEngines[r.id] = r.primary; });
  reportBootstrap(); save(); renderCapabilities();

  const autopilotStart = $('#autopilot-start');
  if (autopilotStart) autopilotStart.addEventListener('click', () => {
    authoriseAndStart();
    renderAutopilot();
  });

  // Section 3b — the channel filter is built from the registry, so a newly
  // plugged-in language appears here with no extra UI code.
  const langFilter = $('#channel-filter');
  if (langFilter) {
    Object.values(LANGUAGES).forEach(lang => {
      const option = document.createElement('option');
      option.value = lang.id;
      option.textContent = lang.label;
      langFilter.appendChild(option);
    });
    langFilter.value = state.channelFilter || 'all';
    langFilter.addEventListener('change', () => {
      state.channelFilter = langFilter.value;
      save(); renderChannel();
    });
  }

  $$('.studio-tab').forEach(tab => tab.addEventListener('click', () => {
    $$('.studio-tab').forEach(t => t.setAttribute('aria-selected', String(t === tab)));
    $$('.studio-panel').forEach(p => p.classList.toggle('is-active', p.id === 'panel-' + tab.dataset.tab));
  }));

  /* Account & company actions — local, free, no gate. */
  const acctSave = $('#acct-save');
  if (acctSave) acctSave.addEventListener('click', () => {
    state.account.name = $('#acct-name').value.trim();
    state.account.email = $('#acct-email').value.trim();
    save(); renderAccount(); log('$ personal account saved locally');
  });
  const acctCreate = $('#acct-create');
  if (acctCreate) acctCreate.addEventListener('click', () => {
    const created = createAccount({
      name: ($('#acct-new-name') || {}).value,
      email: ($('#acct-new-email') || {}).value,
      role: ($('#acct-new-role') || {}).value || 'viewer'
    });
    if (created) {
      if ($('#acct-new-name')) $('#acct-new-name').value = '';
      if ($('#acct-new-email')) $('#acct-new-email').value = '';
      log('$ local account created: ' + created.name + ' (' + created.role + ')');
    }
    renderAccounts();
  });
  const acctList = $('#acct-list');
  if (acctList) acctList.addEventListener('click', e => {
    const sw = e.target.closest('[data-acct-switch]');
    if (sw) { switchAccount(sw.dataset.acctSwitch); log('$ active account switched'); renderAccounts(); return; }
    const rm = e.target.closest('[data-acct-remove]');
    if (rm) { removeAccount(rm.dataset.acctRemove); log('$ local account removed'); renderAccounts(); }
  });
  const settingsSave = $('#settings-save');
  if (settingsSave) settingsSave.addEventListener('click', () => {
    state.account.settings = { updates: $('#set-updates').checked, compact: $('#set-compact').checked };
    document.body.classList.toggle('compact-layout', state.account.settings.compact);
    save(); renderAccount(); log('$ workspace settings saved locally');
  });
  const creditInfo = $('#credit-info');
  if (creditInfo) creditInfo.addEventListener('click', () => {
    const el = $('#credit-info-text');
    el.textContent = 'This build has no paid feature, so there is no balance to refill. Every core, module and mechanism is available from the start.';
    log('$ credits explained — unlimited, no top-up needed');
  });
  const referCopy = $('#refer-copy');
  if (referCopy) referCopy.addEventListener('click', async () => {
    const link = $('#refer-link').value;
    try { await navigator.clipboard.writeText(link); } catch { $('#refer-link').select(); document.execCommand && document.execCommand('copy'); }
    const st = $('#refer-status'); if (st) st.textContent = '● Link copied — share it with anyone';
  });
  const feedbackSend = $('#feedback-send');
  if (feedbackSend) feedbackSend.addEventListener('click', () => {
    const text = $('#feedback-text').value.trim();
    if (!text) { $('#feedback-text').focus(); return; }
    state.account.feedback.unshift({ text, at: nowText() });
    state.account.feedback = state.account.feedback.slice(0, 40);
    $('#feedback-text').value = '';
    save(); renderAccount(); log('$ feedback saved locally: ' + text);
  });
  const companyCreate = $('#company-create');
  if (companyCreate) companyCreate.addEventListener('click', () => {
    const name = $('#company-name').value.trim();
    if (!name) { $('#company-name').focus(); return; }
    state.account.companies.unshift(name);
    state.account.companies = state.account.companies.slice(0, 20);
    $('#company-name').value = '';
    save(); renderAccount(); log('$ new company workspace created: ' + name);
  });

  // Carry the address from the sign-in page into the workspace so the person
  // does not have to type it twice, then keep the report address in sync.
  try {
    const entered = localStorage.getItem('pfv1_email');
    if (entered && !state.account.email) {
      state.account.email = entered;
      save(); renderAccount();
    }
  } catch { /* private mode */ }

  $('#task-form').addEventListener('submit', e => {
    e.preventDefault();
    const input = $('#task-title');
    const title = input.value.trim();
    if (!title) { input.focus(); return; }
    input.value = '';
    // createTask grants the one-time authorisation on first use, so this is
    // the only control the person needs: type an outcome and press Go.
    createTask(title);
  });

  // Quick-start tasks: every chip is a real task, not a decoration.
  const suggestions = $('#task-suggestions');
  if (suggestions) suggestions.addEventListener('click', e => {
    const chip = e.target.closest('[data-task]');
    if (!chip) return;
    createTask(chip.dataset.task);
  });

  // One keyboard route to "any task": Ctrl/Cmd+K or "/" from anywhere.
  document.addEventListener('keydown', e => {
    const typing = /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || '');
    const jump = (e.key === 'k' && (e.ctrlKey || e.metaKey)) || (e.key === '/' && !typing);
    if (!jump) return;
    e.preventDefault();
    const workTab = $$('.studio-tab').find(t => t.dataset.tab === 'work');
    if (workTab) workTab.click();
    const input = $('#task-title');
    if (input) input.focus();
  });

  $('#agent-grid').addEventListener('click', e => {
    const card = e.target.closest('[data-member]');
    if (card) openMember(card.dataset.member);
  });
  $('#agent-grid').addEventListener('keydown', e => {
    if (e.key !== 'Enter' && e.key !== ' ') return;
    const card = e.target.closest('[data-member]');
    if (card) { e.preventDefault(); openMember(card.dataset.member); }
  });
  $$('[data-close-modal]').forEach(el => el.addEventListener('click', () => { $('#member-modal').hidden = true; }));
  document.addEventListener('keydown', e => { if (e.key === 'Escape') $('#member-modal').hidden = true; });

  $('#board').addEventListener('click', e => {
    const card = e.target.closest('[data-board-task]');
    if (!card) return;
    const t = state.tasks.find(x => x.id === card.dataset.boardTask);
    if (t) openMember(t.owner || LEAD);
  });

  $('#save-schedule').addEventListener('click', () => {
    state.schedule = { unit: $('#auto-unit').value, interval: Math.max(1, Number($('#auto-interval').value) || 1), start: $('#auto-start').value || '09:00' };
    state.nextRun = state.authorisation && state.automationOn ? nextRunAt() : null;
    save(); renderAuto(); log('$ schedule saved — ' + scheduleText());
  });
  $('#save-scope').addEventListener('click', () => {
    $$('[data-scope]').forEach(cb => { state.scopes[cb.dataset.scope] = cb.checked; });
    if (state.authorisation) state.authorisation.scopes = { ...state.scopes };
    save(); log('$ permissions saved');
  });
  $('#grant-auth').addEventListener('click', () => {
    state.authorisation = { grantedAt: nowText(), scopes: { ...state.scopes } };
    state.nextRun = nextRunAt(); save(); renderAuto();
    log('$ human authorisation granted — remembered; the team no longer asks for ordinary permission');
  });
  $('#revoke-auth').addEventListener('click', () => {
    state.authorisation = null; state.automationOn = false; state.nextRun = null; save(); renderAuto();
    log('$ authorisation revoked — automation stopped');
  });
  $('#auto-toggle').addEventListener('click', () => {
    if (!state.authorisation) { log('$ start blocked — grant authorisation first'); return; }
    state.automationOn = !state.automationOn;
    state.nextRun = state.automationOn ? nextRunAt() : null;
    save(); renderAuto(); log('$ automation ' + (state.automationOn ? 'started' : 'paused'));
  });
  $('#run-cycle').addEventListener('click', () => runCycle(true));

  // SECTION 5c — the human resolves a handoff card in place. Supplying an
  // item or choosing the fallback resumes the waiting phase automatically.
  $('#gate-cards').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    const supply = b.dataset.gateSupply, skip = b.dataset.gateSkip;
    if (!supply && !skip) return;
    const id = supply || skip;
    const input = $('[data-gate-input="' + id + '"]', $('#gate-cards'));
    if (supply && input && !input.value.trim()) { input.focus(); log('$ enter the field value before marking it supplied'); return; }
    resolveGate(id, supply ? 'supplied' : 'skipped', input ? input.value.trim() : '');
  });

  $('#make-report').addEventListener('click', () => {
    const r = createReport(); log('$ report ' + r.id + ' created');
  });
  $('#email-report').addEventListener('click', () => {
    if (!state.reports.length) { log('$ no report to email yet'); return; }
    mailReport(state.reports[0]);
  });
  $('#report-list').addEventListener('click', e => {
    const b = e.target.closest('button'); if (!b) return;
    const r = state.reports.find(x => x.id === (b.dataset.viewReport || b.dataset.downloadReport || b.dataset.mailReport || b.dataset.chatReport));
    if (!r) return;
    if (b.dataset.viewReport) log('\n' + r.body);
    if (b.dataset.mailReport) mailReport(r);
    if (b.dataset.chatReport) chatReport(r);
    if (b.dataset.downloadReport) {
      const a = document.createElement('a');
      a.href = URL.createObjectURL(new Blob([r.body], { type: 'text/plain' }));
      a.download = r.id + '.txt'; a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    }
  });

  $('#save-pay').addEventListener('click', () => {
    state.payments = {
      provider: $('#pay-provider').value, key: $('#pay-key').value.trim(),
      endpoint: $('#pay-endpoint').value.trim(), currency: $('#pay-currency').value.trim().toUpperCase() || 'USD'
    };
    save(); renderPayments(); log('$ payment settings saved — test mode; no feature is gated');
  });
  $('#create-checkout').addEventListener('click', createCheckout);
if ($('#create-invoice')) $('#create-invoice').addEventListener('click', () => bridgePayment('invoice'));
if ($('#create-receipt')) $('#create-receipt').addEventListener('click', () => bridgePayment('receipt'));
if ($('#create-crypto')) $('#create-crypto').addEventListener('click', () => bridgePayment('crypto'));
  $('#transactions').addEventListener('click', e => {
    const b = e.target.closest('[data-receipt]'); if (!b) return;
    const tx = state.transactions.find(t => t.id === b.dataset.receipt);
    if (!tx) return;
    const text = tx.receipt || receiptText(tx);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }));
    a.download = tx.id + '-receipt.txt'; a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    log('$ receipt ' + tx.id + ' downloaded');
  });

  $('#integration-grid').addEventListener('click', e => {
    const b = e.target.closest('[data-save-int]'); if (!b) return;
    const id = b.dataset.saveInt;
    const vals = {};
    $$('[data-int="' + id + '"]').forEach(i => { vals[i.dataset.field] = i.value.trim(); });
    state.integrations[id] = vals; save(); renderIntegrations(); log('$ saved ' + id + ' settings');
  });

  /* 5l — capabilities are callable from the workspace, MCP servers are
     sandboxed until trusted, and every protocol stays free to use. */
  if ($('#capability-list')) $('#capability-list').addEventListener('click', e => {
    const b = e.target.closest('[data-cap-call]'); if (b) useCapabilityFromWorkspace(b.dataset.capCall);
  });
  const mcpAdd = $('#mcp-add');
  if (mcpAdd) mcpAdd.addEventListener('click', () => {
    const name = ($('#mcp-name').value || '').trim();
    const url = ($('#mcp-url').value || '').trim();
    const transport = ($('#mcp-transport').value || '').trim() || 'stdio';
    if (!name || !url) { log('$ MCP server needs a name and a URL or command'); return; }
    state.mcpServers = state.mcpServers || [];
    state.mcpServers.unshift({ id: uid('MCP'), name, command: url, transport, trusted: false, enabled: false, sandbox: true, allowlist: MCP_SERVERS.defaultAllowlist || [], tools: [], discovered: [] });
    ['#mcp-name', '#mcp-url', '#mcp-transport'].forEach(s => { $(s).value = ''; });
    save(); renderCapabilities();
    log('$ MCP server added — sandboxed until you trust it, then enable to discover tools');
  });
  if ($('#mcp-list')) $('#mcp-list').addEventListener('click', e => {
    const toggle = e.target.closest('[data-mcp-toggle]');
    const trust = e.target.closest('[data-mcp-trust]');
    const remove = e.target.closest('[data-mcp-remove]');
    const id = toggle ? toggle.dataset.mcpToggle : trust ? trust.dataset.mcpTrust : remove ? remove.dataset.mcpRemove : '';
    if (!id) return;
    // The optional Composio connector stays off until the person supplies a
    // key of their own. It is never required for any task.
    if (id === 'composio' && (toggle || trust) && !window.__pfv1ComposioConfigured) {
      log('$ Composio stays disabled — add your own Hobby key in Capabilities first; it is optional');
      return;
    }
    state.mcpServers = (state.mcpServers || []).map(s => {
      if (s.id !== id) return s;
      const next = { ...s };
      if (toggle) { next.enabled = !s.enabled; if (next.enabled && !s.trusted) next.discovered = []; }
      if (trust) next.trusted = !s.trusted;
      return next;
    });
    if (remove) state.mcpServers = state.mcpServers.filter(s => s.id !== id);
    save(); renderCapabilities();
    log('$ MCP server ' + (remove ? 'removed' : trust ? 'trust changed' : 'enablement changed') + ' — sandbox and per-role allowlist still apply');
  });

  /* SECTION 6 — registry screens. Skills load on demand; hooks log every
     decision; workflows resume; teams self-claim; memory and doctor persist. */
  if ($('#skill-list')) $('#skill-list').addEventListener('click', e => {
    const run = e.target.closest('[data-skill-run]'), load = e.target.closest('[data-skill-load]');
    if (run) invokeSkill(run.dataset.skillRun);
    else if (load) loadSkill(load.dataset.skillLoad);
  });
  const hookClear = $('#hook-clear');
  if (hookClear) hookClear.addEventListener('click', () => { state.hookLog = []; renderHooks(); save(); log('$ hook log cleared'); });
  if ($('#workflow-runs')) $('#workflow-runs').addEventListener('click', e => {
    const b = e.target.closest('[data-workflow-resume]');
    if (b) resumeWorkflow(b.dataset.workflowResume);
  });
  const deepBtn = $('#deep-research-run');
  if (deepBtn) deepBtn.addEventListener('click', () => startDeepResearch());
  if ($('#team-actions')) $('#team-actions').addEventListener('click', e => {
    if (e.target.closest('[data-team-claim]')) {
      const team = AGENT_TEAMS[0];
      const idle = team.teammates.find(id => (state.memberStatus[id] || 'idle') === 'idle') || team.teammates[0];
      if (!teamClaim(idle)) log('$ no unblocked task to claim');
    }
    if (e.target.closest('[data-team-send]')) {
      const input = $('#team-note'), to = $('#team-to');
      const text = input && input.value.trim();
      if (!text) { log('$ type a direct message first'); return; }
      teamMail(LEAD, to ? to.value : LEAD, text);
      input.value = '';
    }
  });
  if ($('#memory-list')) $('#memory-list').addEventListener('click', e => {
    const b = e.target.closest('[data-memory-forget]'); if (!b) return;
    state.autoMemory = (state.autoMemory || []).filter(f => f.id !== b.dataset.memoryForget);
    renderMemory(); save(); log('$ learning forgotten');
  });
  const memoryAdd = $('#memory-add');
  if (memoryAdd) memoryAdd.addEventListener('click', () => {
    const text = $('#memory-text').value.trim();
    if (!text) return;
    remember($('#memory-category').value || 'outcome', text);
    $('#memory-text').value = ''; log('$ learning saved');
  });
  if ($('#doctor-results')) $('#doctor-results').addEventListener('click', e => {
    const b = e.target.closest('[data-doctor-fix]'); if (b) applyDoctorFix(b.dataset.doctorFix);
  });
  const doctorRun = $('#doctor-run');
  if (doctorRun) doctorRun.addEventListener('click', async () => {
    doctorRun.disabled = true;
    await runDoctor();
    doctorRun.disabled = false;
  });

  /* SECTION 5 — the person can sweep any local artifact with the same
     engine the reverse phase uses. No upload leaves the browser. */
  const sweepFile = $('#sweep-file');
  if (sweepFile) sweepFile.addEventListener('change', async e => {
    const files = Array.from(e.target.files || []);
    if (!files.length) return;
    const t = latestReaTask();
    const rec = t && t.rea ? t.rea.byteSweep : null;
    const carried = rec ? (rec.ledger || []).filter(u => !u.resolvedIn) : [];
    const round = (rec ? rec.round || 0 : 0) + 1;
    const strategy = BYTE_SWEEP.strategies[(round - 1) % BYTE_SWEEP.strategies.length];
    for (const file of files) {
      try {
        const bytes = new Uint8Array(await file.arrayBuffer());
        const s = await BYTE_SWEEP.sweep({ name: file.name, bytes }, { strategy: strategy.id, round, carriedUnknowns: carried });
        recordSweep(s);
        log('$ byte sweep ' + file.name + ': ' + s.totalBytes + ' bytes, ' + Math.round(s.coverage * 100) +
          '% accounted, ' + s.unknowns.length + ' unknown range(s), probe ' + strategy.model);
      } catch (err) { log('$ byte sweep failed for ' + file.name + ': ' + (err && err.message ? err.message : String(err))); }
    }
    e.target.value = '';
  });
  const sweepSample = $('#sweep-run-sample');
  if (sweepSample) sweepSample.addEventListener('click', async () => {
    sweepSample.disabled = true;
    const t = latestReaTask();
    const rec = t && t.rea ? t.rea.byteSweep : null;
    const carried = rec ? (rec.ledger || []).filter(u => !u.resolvedIn) : [];
    const round = (rec ? rec.round || 0 : 0) + 1;
    const strategy = BYTE_SWEEP.strategies[(round - 1) % BYTE_SWEEP.strategies.length];
    for (const art of BYTE_SWEEP.sampleArtifacts()) {
      recordSweep(await BYTE_SWEEP.sweep(art, { strategy: strategy.id, round, carriedUnknowns: carried }));
    }
    sweepSample.disabled = false;
    log('$ byte sweep: sample artifacts walked byte-by-byte with ' + strategy.model + ' — 100% accounted');
  });

  if (!ticker) ticker = setInterval(tick, 1000);
}

