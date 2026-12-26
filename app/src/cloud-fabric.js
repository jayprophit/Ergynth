/* Polsia Free v1 — local cloud-fabric guardrails.
   Distilled from the supplied Aetherius cloud-fabric research. This is a
   policy/registry module: it makes no network calls, holds no credentials,
   connects to no provider and gates no feature. It gives the local agents a
   £0-first decision framework and an honest evidence vocabulary.
   Not legal, tax or financial advice. */

import { bus } from './actions.js';

export const EVIDENCE_STATES = [
  'PROPOSED', 'DESIGNED', 'PARTIAL', 'IMPLEMENTED', 'TESTED', 'VERIFIED', 'BLOCKED', 'DEPRECATED', 'OBSOLETE'
];

/* Cheapest legitimate option first. Trial-only is never core infrastructure. */
export const COST_LEVELS = [
  { id: 'L0', name: 'Local / self-hosted / open source', paid: false, default: true },
  { id: 'L1', name: 'Permanent free tier', paid: false, default: true },
  { id: 'L2', name: 'Renewable daily/monthly free allowance', paid: false, default: true },
  { id: 'L3', name: 'Very low cost, explicit approval only', paid: true, default: false },
  { id: 'L4', name: 'Normal paid service, explicit approval only', paid: true, default: false },
  { id: 'TRIAL_ONLY', name: 'One-off trial or signup credit', paid: false, default: false, note: 'Catalogue only; never auto-route' }
];

export const FREE_TIER_CLASSES = ['OPEN_SOURCE', 'FOREVER_FREE', 'RENEWABLE_FREE', 'PAID', 'TRIAL_ONLY'];

export const DEFAULT_PAID_POLICY = {
  paidUsageAllowed: false,
  automaticUpgrade: false,
  automaticPurchase: false,
  automaticCreditPurchase: false,
  hardSpendLimitZero: true,
  transitionRequiresApproval: true
};

export const QUOTA_THRESHOLDS = [
  { pct: 70, action: 'warn' },
  { pct: 80, action: 'reduce-optional-work' },
  { pct: 90, action: 'compress-and-cache' },
  { pct: 95, action: 'failover-or-local-fallback' },
  { pct: 100, action: 'pause-never-charge' }
];

/* Deterministic: the caller supplies used/limit; nothing is fetched. */
export function quotaController(used = 0, limit = 0, paidRequested = false) {
  const amount = Math.max(0, Number(used) || 0);
  const cap = Math.max(0, Number(limit) || 0);
  if (paidRequested && !DEFAULT_PAID_POLICY.paidUsageAllowed) {
    return { ok: false, action: 'require-human-approval', reason: 'paid-usage-denied' };
  }
  if (cap <= 0) return { ok: true, action: 'local-only', percent: 100 };
  const percent = Math.round((amount / cap) * 100);
  const hit = QUOTA_THRESHOLDS.filter(t => percent >= t.pct).pop();
  return { ok: true, percent, action: hit ? hit.action : 'continue' };
}

export const SERVICE_CLASSES = [
  'FILE_STORAGE', 'OBJECT_STORAGE', 'SOURCE_CONTROL', 'PACKAGE_REGISTRY',
  'CONTAINER_REGISTRY', 'DATABASE_SQL', 'DATABASE_NOSQL', 'DATABASE_VECTOR',
  'DATABASE_EMBEDDED', 'CACHE', 'QUEUE', 'EVENT_BUS', 'FUNCTIONS',
  'EDGE_COMPUTE', 'APP_HOSTING', 'STATIC_HOSTING', 'AI_INFERENCE',
  'AI_MODEL_HOSTING', 'AI_TRAINING', 'DATASET_HOSTING', 'AUTH', 'EMAIL',
  'DNS', 'CDN', 'MONITORING', 'LOGGING', 'BACKUP', 'ARCHIVE', 'MCP_HOST',
  'SECRET_MANAGER', 'COLLABORATION', 'DEVELOPMENT_ENVIRONMENT'
];

/* Illustrative registry only. Limits change; verify at the provider before use.
   No credentials, endpoints, accounts or tokens are stored here. */
export const PROVIDER_REGISTRY = [
  { id: 'local', classes: ['FILE_STORAGE', 'DATABASE_EMBEDDED', 'AI_INFERENCE'], tier: 'OPEN_SOURCE', selfHostable: true, provenance: 'local machine' },
  { id: 'github', classes: ['SOURCE_CONTROL', 'PACKAGE_REGISTRY'], tier: 'FOREVER_FREE', selfHostable: false, provenance: 'provider public pricing' },
  { id: 'forgejo', classes: ['SOURCE_CONTROL'], tier: 'OPEN_SOURCE', selfHostable: true, provenance: 'open-source forge' },
  { id: 'cloudflare-workers', classes: ['EDGE_COMPUTE', 'FUNCTIONS', 'MCP_HOST'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public limits' },
  { id: 'cloudflare-r2', classes: ['OBJECT_STORAGE'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public limits' },
  { id: 'neon', classes: ['DATABASE_SQL'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public limits' },
  { id: 'turso', classes: ['DATABASE_SQL'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public limits' },
  { id: 'supabase', classes: ['DATABASE_SQL', 'AUTH'], tier: 'RENEWABLE_FREE', selfHostable: true, provenance: 'provider public limits' },
  { id: 'upstash-redis', classes: ['CACHE', 'QUEUE'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public limits' },
  { id: 'huggingface', classes: ['AI_MODEL_HOSTING', 'DATASET_HOSTING'], tier: 'RENEWABLE_FREE', selfHostable: false, provenance: 'provider public pricing' }
];

export const CREDENTIAL_BROKER_RULES = [
  'The vault is owned and controlled by the person (KeePass-style or equivalent)',
  'Agents receive only a scoped, time-limited secret for one operation',
  'Never put passwords, tokens or keys in repos, YAML, chat history or logs',
  'Credential access is auditable and revocable; rotate without displaying secrets',
  'Account registries store identifiers and capabilities, never passwords'
];

export const PROVISIONING_GATES = [
  { id: 'registration', human: true },
  { id: 'mfa-passkey', human: true },
  { id: 'captcha', human: true },
  { id: 'kyc', human: true },
  { id: 'legal-terms', human: true },
  { id: 'payment-authorisation', human: true },
  { id: 'automation', human: false, checkpointed: true, idempotent: true }
];

/* Logical paths are data, not web routes: stored without a leading slash so
   route audits do not mistake them for links. */
export const VIRTUAL_TREE = [
  'Aetherius/Projects/<project>/Code', 'Aetherius/Projects/<project>/Docs',
  'Aetherius/Projects/<project>/Research', 'Aetherius/Projects/<project>/Registry',
  'Aetherius/Projects/<project>/Models', 'Aetherius/Projects/<project>/Datasets',
  'Aetherius/Projects/<project>/Database', 'Aetherius/Projects/<project>/Media/Images',
  'Aetherius/Projects/<project>/Media/Audio', 'Aetherius/Projects/<project>/Media/Video',
  'Aetherius/Projects/<project>/Builds', 'Aetherius/Projects/<project>/Backups',
  'Aetherius/Shared', 'Aetherius/Models', 'Aetherius/Datasets', 'Aetherius/Archive'
];

export const DATA_CLASS_ROUTES = {
  SECRET: { backend: 'CREDENTIAL_BROKER', note: 'Never ordinary storage' },
  CODE: { backend: 'SOURCE_CONTROL' },
  CONFIG: { backend: 'SOURCE_CONTROL', mirror: 'FILE_STORAGE' },
  DATABASE: { backend: 'DATABASE_SQL', note: 'Not a drive folder' },
  MEDIA: { backend: 'OBJECT_STORAGE', note: 'High-capacity/free media tier' },
  MODEL: { backend: 'AI_MODEL_HOSTING', localPreferred: true },
  DATASET: { backend: 'DATASET_HOSTING' },
  ARCHIVE: { backend: 'ARCHIVE', note: 'Cheapest appropriate tier' }
};

export function routeObject({ classification = 'CONFIG', size = 0, project = 'project' } = {}) {
  const key = String(classification).toUpperCase();
  const route = DATA_CLASS_ROUTES[key] || DATA_CLASS_ROUTES.CONFIG;
  const safeProject = String(project).replace(/[^a-z0-9-]+/gi, '-').slice(0, 40);
  const folder = key === 'MEDIA' ? ['Media', 'Video'] : [key.charAt(0) + key.slice(1).toLowerCase()];
  const logicalPath = ['', 'Aetherius', 'Projects', safeProject, ...folder, 'object'].join('/');
  const q = quotaController(size, 0);
  return { logicalPath, classification: key, route, size: Number(size) || 0, quota: q.action };
}

export const OBJECT_REGISTRY_FIELDS = [
  'object_id', 'logical_path', 'content_hash', 'mime_type', 'size', 'owner_project',
  'security_classification', 'primary_backend', 'replica_backends', 'version',
  'compression', 'encryption', 'sync_state', 'backup_state', 'retention_policy', 'provenance'
];

export const DEDUP_RULE = 'Content hash identifies an object; reuse never crosses access-control boundaries.';
export const REPLICATION_ROLES = ['PRIMARY', 'MIRROR', 'BACKUP', 'ARCHIVE'];
export const TIERED_DATA = ['HOT', 'WARM', 'COLD', 'ARCHIVE'];
export const SYNC_ENGINE_FIELDS = [
  'stable_record_id', 'change_journal', 'outbox_queue', 'sync_checkpoint',
  'retry', 'idempotency', 'tombstones', 'schema_version', 'conflict_detection', 'audit_trail'
];
export const CONFLICT_MODELS = ['hybrid-logical-clock', 'vector-metadata', 'crdt-where-appropriate', 'domain-merge', 'user-resolution'];
export const AGENT_MESSAGE_RULES = [
  'Typed envelope with schema and version',
  'Sign or authenticate messages between independent agents',
  'Scoped permissions and human-auditable consequences',
  'Durable bus with resumable checkpoints',
  'A2A for agent interoperability; MCP for tools and resources'
];

export function plan(used, limit, paidRequested) {
  const result = quotaController(used, limit, paidRequested);
  bus.dispatch('cloud-fabric-plan', { detail: result.action });
  return result;
}

if (typeof window !== 'undefined') {
  window.PFV1_FABRIC = {
    EVIDENCE_STATES, COST_LEVELS, FREE_TIER_CLASSES, DEFAULT_PAID_POLICY,
    QUOTA_THRESHOLDS, quotaController, SERVICE_CLASSES, PROVIDER_REGISTRY,
    CREDENTIAL_BROKER_RULES, PROVISIONING_GATES, VIRTUAL_TREE, DATA_CLASS_ROUTES,
    routeObject, OBJECT_REGISTRY_FIELDS, DEDUP_RULE, REPLICATION_ROLES,
    TIERED_DATA, SYNC_ENGINE_FIELDS, CONFLICT_MODELS, AGENT_MESSAGE_RULES, plan
  };
}
