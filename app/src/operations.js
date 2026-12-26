/* Polsia Free v1 — solo business operations layer.
   Covers digital + physical products, delivery, quality, complaints, compliance,
   laws/regulations/rules, consensus and governance. Reference + local state;
   no legal advice, no custody, no automatic irreversible actions. */

import { bus } from './actions.js';

const KEY = 'pfv1_operations_v1';

export const PRODUCT_TYPES = [
  { id: 'digital', name: 'Digital product', examples: ['PDF', 'SVG', 'audio/video file', 'software licence', 'NFT reference'], delivery: 'instant link / licence' },
  { id: 'physical', name: 'Physical product', examples: ['goods', 'print-on-demand', 'wholesale'], delivery: 'shipping + tracking' },
  { id: 'service', name: 'Service', examples: ['consulting', 'automation setup', 'support retainer'], delivery: 'milestone handoff' }
];

export const ORDER_STATES = ['created', 'confirmed', 'paid', 'in-progress', 'quality-check', 'delivered', 'closed', 'disputed', 'refunded'];

export const DELIVERY = {
  digital: ['generate-file', 'verify-integrity', 'issue-licence', 'send-link', 'confirm-receipt'],
  physical: ['confirm-address', 'hand-to-fulfilment', 'tracking-number', 'delivery-confirmation', 'return-window'],
  service: ['milestone-plan', 'progress-updates', 'quality-review', 'handoff', 'acceptance'],
  iotTrigger: 'reference only: verified delivery can release milestone payment',
  note: 'No shipment or courier API is called by this app; delivery records are local.'
};

export const QUALITY = {
  gates: ['build', 'test', 'independent-review', 'acceptance-criteria', 'human-gate-for-sensitive'],
  checks: ['build-passes', 'links-resolve', 'no-console-errors', 'visual-similarity', 'spec-match', 'security-review'],
  failedAction: 'return to board with different owner, attach proof, retry (free fix)',
  signoff: 'lead + QA role; no self-approval of own work'
};

export const COMPLAINTS = {
  states: ['received', 'triaged', 'investigating', 'response-sent', 'resolved', 'escalated'],
  slaDays: 5,
  evidence: ['order-id', 'messages', 'delivery-proof', 'quality-records'],
  refundRequiresHuman: true,
  privacy: 'no personal data in public activity feed'
};

export const COMPLIANCE = {
  areas: ['consumer-law', 'data-protection', 'tax', 'advertising', 'platform-terms', 'kyc-aml-reference'],
  ukExamples: ['Consumer Rights Act', 'UK GDPR', 'FCA rules for regulated activity', 'HMRC tax obligations'],
  practices: ['terms-and-privacy-pages', 'invoice-and-receipt-records', 'audit-trail', 'sinking-funds-for-tax', 'ring-fencing'],
  note: 'Informational only. This app does not give legal or tax advice and performs no KYC.'
};

export const LAWS_AND_RULES = {
  sources: ['statute', 'regulation', 'contract', 'platform-terms', 'internal-policy'],
  enforcement: 'recorded as rules in local state; irreversible decisions need human approval',
  hierarchy: ['law', 'regulation', 'contract', 'platform-rule', 'internal-rule'],
  conflicts: 'higher source wins; log the conflict and ask a human'
};

export const CONSENSUS = {
  mechanisms: ['single-lead', 'role-review', 'majority-vote', 'quorum', 'human-final'],
  default: 'role-review',
  quorum: 0.6,
  tieBreak: 'human',
  note: 'DAO-style voting is modelled as local records, not on-chain execution.'
};

export const GOVERNANCE = {
  decisionRegister: true,
  separateRoles: ['lead', 'qa', 'finance', 'legal', 'security', 'support'],
  separationOfDuties: 'builder cannot self-approve; QA verifies with proof',
  auditLog: 'shared bus records every action with owner/status/result',
  escalation: 'human gate for sensitive or irreversible actions',
  transparency: 'public read-only /live/ feed hides secrets'
};

export const CONTRACT_WORKFLOWS = [
  { id: 'escrow-milestones', model: 'both', note: 'Release staged payments when milestones verified', allowed: true },
  { id: 'programmable-royalties', model: 'public', note: 'Reference only; no on-chain enforcement here', allowed: false },
  { id: 'dynamic-access', model: 'both', note: 'Local licence expiry/transfer rules', allowed: true },
  { id: 'self-sovereign-identity', model: 'public', note: 'Reference only; no documents stored', allowed: false },
  { id: 'dao-voting', model: 'public', note: 'Local vote records; no chain execution', allowed: true }
];

export const GUARDRAILS = {
  autoExecuteContracts: false,
  holdClientFunds: false,
  guaranteeReturns: false,
  legalAdvice: false,
  autoRefund: false,
  humanApproveRefund: true,
  humanApproveDispute: true,
  auditBeforeOnchain: true
};

function read() {
  try {
    const raw = JSON.parse(localStorage.getItem(KEY) || 'null');
    return raw && typeof raw === 'object' ? raw : { orders: [], complaints: [], decisions: [] };
  } catch { return { orders: [], complaints: [], decisions: [] }; }
}
function write(model) {
  try { localStorage.setItem(KEY, JSON.stringify(model)); } catch { /* ignore */ }
}

export function createOrder({ kind = 'digital', title = '', customer = '', amount = 0 } = {}) {
  const model = read();
  const order = {
    id: 'ORD-' + Date.now().toString(36), kind: String(kind).slice(0, 12),
    title: String(title).slice(0, 160), customer: String(customer).slice(0, 160),
    amount: Number(amount) || 0, status: 'created', createdAt: new Date().toISOString(),
    delivery: [], quality: []
  };
  model.orders.unshift(order);
  write(model);
  bus.dispatch('order-created', { detail: order.id });
  return order;
}

export function advanceOrder(id, to) {
  const model = read();
  const order = model.orders.find(o => o.id === id);
  if (!order || !ORDER_STATES.includes(to)) return null;
  if ((to === 'refunded' || to === 'disputed') && !GUARDRAILS.humanApproveRefund) return null;
  order.status = to;
  order.updatedAt = new Date().toISOString();
  write(model);
  bus.dispatch('order-updated', { detail: id + ' -> ' + to });
  return order;
}

export function fileComplaint({ orderId = '', text = '' } = {}) {
  const model = read();
  const complaint = {
    id: 'CMP-' + Date.now().toString(36), orderId: String(orderId).slice(0, 40),
    text: String(text).slice(0, 1000), status: 'received', createdAt: new Date().toISOString()
  };
  model.complaints.unshift(complaint);
  write(model);
  bus.dispatch('complaint-received', { detail: complaint.id });
  return complaint;
}

export function orders() { return read().orders; }
export function complaints() { return read().complaints; }

export const DISCLAIMER = 'Informational only. Not legal, tax or financial advice. Irreversible actions need human approval.';

if (typeof window !== 'undefined') {
  window.PFV1_OPERATIONS = {
    PRODUCT_TYPES, ORDER_STATES, DELIVERY, QUALITY, COMPLAINTS, COMPLIANCE,
    LAWS_AND_RULES, CONSENSUS, GOVERNANCE, CONTRACT_WORKFLOWS, GUARDRAILS,
    createOrder, advanceOrder, fileComplaint, orders, complaints, DISCLAIMER
  };
}
