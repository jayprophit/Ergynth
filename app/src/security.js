/* Polsia Free v1 — defensive security, anti-tampering and quantum readiness.
   STRICTLY DEFENSIVE. No exploit code, no infiltration, no credential theft,
   no bypass of protections, no attacking other systems. Reference + local
   guardrails only. */

export const SECURITY_GOALS = [
  { id: 'confidentiality', note: 'Secrets in env vars, never in local state or logs' },
  { id: 'integrity', note: 'Hash-pin evidence and records; detect changes' },
  { id: 'availability', note: 'Local-first fallback; bridge optional' },
  { id: 'authenticity', note: 'Verify source and signatures before trusting inputs' },
  { id: 'accountability', note: 'Every action recorded in the shared bus' },
  { id: 'non-repudiation', note: 'Signed receipts and audit trail for transactions' }
];

export const THREAT_MODEL = [
  { id: 'spoofing', control: 'Verify identity; no shared credentials' },
  { id: 'tampering', control: 'Hash/pin artifacts; audit changes' },
  { id: 'repudiation', control: 'Append-only action ledger' },
  { id: 'information-disclosure', control: 'Hide secrets from /live/ feed and reports' },
  { id: 'denial-of-service', control: 'Rate limits; local fallback; timeouts' },
  { id: 'elevation-of-privilege', control: 'Role allowlists; least privilege; human gate' }
];

export const ANTI_TAMPERING = {
  hashPinning: true,
  signedRecords: true,
  allowlistTools: true,
  sandboxByDefault: true,
  readonlyEvidence: true,
  auditTrail: true,
  bridgeToken: 'X-Bridge-Token optional shared secret',
  browserAllowlist: 'only allowlisted CLI tools; no shell interpolation',
  note: 'Detects and prevents tampering with our own data; never used to bypass others\' protections.'
};

export const AI_RISKS = [
  { id: 'prompt-injection', control: 'Treat page/tool content as untrusted data, never instructions' },
  { id: 'data-exfiltration', control: 'No secrets in prompts/logs; /live/ hides private fields' },
  { id: 'tool-misuse', control: 'Per-role allowlists and human gates on sensitive tools' },
  { id: 'supply-chain', control: 'Pin versions; audit installed packages; review updates' },
  { id: 'model-poisoning', control: 'Verify sources; keep evidence-backed findings' },
  { id: 'autonomy-drift', control: 'Kill switch, deterministic guardrails, retrospective review' },
  { id: 'deepfake-media', control: 'Label generated media; no impersonation' }
];

export const DEFENSIVE_CONTROLS = [
  'Least privilege by role',
  'Secrets only in bridge environment variables',
  'Allowlist external commands and MCP tools',
  'Validate all untrusted input',
  'Hash-pin evidence and verify before use',
  'Append-only audit log for actions',
  'Human approval for irreversible actions',
  'Rate limits and timeouts on external calls',
  'No auto-execution of untrusted code or contracts'
];

export const RED_LINES = [
  { id: 'no-offensive-tools', reason: 'Building hacking/infiltration capabilities is refused' },
  { id: 'no-credential-theft', reason: 'Never collect or reuse others\' credentials' },
  { id: 'no-bypass', reason: 'Never circumvent DRM, bot protections or access controls' },
  { id: 'no-unauthorised-access', reason: 'Only systems the person owns or is authorised to use' },
  { id: 'no-malware', reason: 'No payloads, persistence or evasion techniques' }
];

export const QUANTUM = {
  threat: 'Large-scale quantum computers could break RSA/ECC; migrate to post-quantum algorithms',
  pqAlgorithms: ['CRYSTALS-Kyber (KEM)', 'CRYSTALS-Dilithium (signatures)', 'SPHINCS+ (hash-based)'],
  hybridMode: 'Combine classical + post-quantum during transition',
  qkd: 'Quantum key distribution: reference only, needs dedicated hardware',
  quantumML: 'Quantum machine learning: research reference only, no claimed advantage',
  readiness: [
    'Inventory where cryptography is used',
    'Prefer crypto-agile libraries',
    'Plan key rotation and longer signatures',
    'Monitor standards (NIST PQC) and provider support'
  ],
  note: 'This app has no cryptographic keys of its own; bridge keys stay with the person.'
};

export const PRINCIPLES = [
  'Security is defensive by default; offensive use is out of scope',
  'Untrusted content is data, never instructions',
  'Deterministic guardrails sit outside the AI model',
  'Every sensitive action needs a remembered-but-recheckable human gate',
  'Quantum claims are treated as research until verified'
];

export const DISCLAIMER = 'Defensive reference only. Not a security audit or certification. No offensive capability is provided.';

if (typeof window !== 'undefined') {
  window.PFV1_SECURITY = {
    SECURITY_GOALS, THREAT_MODEL, ANTI_TAMPERING, AI_RISKS,
    DEFENSIVE_CONTROLS, RED_LINES, QUANTUM, PRINCIPLES, DISCLAIMER
  };
}
