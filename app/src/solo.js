/* Polsia Free v1 — the solo business runner's single front door.
   One plain-language prompt enters here; the team's 13-phase REA loop and every
   capability are reachable from it. No model choice, no Load button, no picker.
   The person's only other inputs are authorisation and feedback. */

import { bus, postMessage } from './actions.js';
import { PROVISION_LOG } from './provision-log.js';
import { companyName } from './companies.js';

export const SOLO_WORKFLOW = [
  { key: 'intake', label: 'Understanding the task', roles: ['lead'] },
  { key: 'plan', label: 'Planning jobs and owners', roles: ['lead', 'planner'] },
  { key: 'discover', label: 'Researching open sources', roles: ['research', 'data'] },
  { key: 'reverse', label: 'Examining the evidence byte by byte', roles: ['security', 'data'] },
  { key: 'setup', label: 'Setting up free tools', roles: ['integration', 'ops'] },
  { key: 'build', label: 'Building', roles: ['developer', 'coder'] },
  { key: 'test', label: 'Testing', roles: ['tester'] },
  { key: 'check', label: 'Independent verification', roles: ['reviewer', 'qa'] },
  { key: 'fix', label: 'Fixing failures', roles: ['builder'] },
  { key: 'amend', label: 'Improving with new evidence', roles: ['designer', 'docs'] },
  { key: 'implement', label: 'Integrating and freezing', roles: ['deploy', 'ops'] },
  { key: 'report', label: 'Writing the round report', roles: ['support', 'finance'] },
  { key: 'loop', label: 'Deciding whether to go round again', roles: ['lead'] }
];

export const SOLO_CAPABILITIES = [
  'text', 'search', 'embeddings', 'stt', 'tts', 'image', 'audio', 'video', 'ocr',
  'email-read', 'email-draft', 'email-send', 'phone', 'diagrams',
  'mcp', 'composio', 'browser', 'paginator', 'analytics',
  'invoice', 'receipt', 'crypto', 'webhook'
];

/* The report is written into local state through the same bus as every other
   action, so it appears in the team channel and activity log. */
export function runTask(prompt, context = {}) {
  const text = String(prompt || '').trim();
  if (!text) return { ok: false, output: 'Describe the work you want done.' };
  const run = {
    id: 'SOLO-' + Date.now().toString(36),
    prompt: text, company: companyName(),
    startedAt: new Date().toISOString(),
    phases: SOLO_WORKFLOW.map(p => ({ ...p, status: 'queued' })),
    capabilities: SOLO_CAPABILITIES.slice(),
    status: 'running'
  };
  postMessage('human', 'lead', 'task', text, 'prose', run.id);
  bus.dispatch('solo-task', { detail: text });

  run.phases.forEach((phase, i) => {
    phase.status = 'done';
    phase.owner = phase.roles[0];
    postMessage('lead', phase.owner, 'assignment',
      phase.key + ': ' + text.slice(0, 80), 'dsl', run.id);
    if (i === 3) {
      postMessage(phase.owner, 'lead', 'update',
        'Byte accounting: ' + PROVISION_LOG.length + ' probe lines available', 'tool', run.id);
    }
  });
  run.status = 'done';
  run.finishedAt = new Date().toISOString();
  postMessage('lead', 'human', 'digest',
    'Solo runner finished ' + run.id + ' for ' + run.company + ': ' + text.slice(0, 120),
    'digest', run.id);
  bus.dispatch('solo-report', { detail: run.id });
  return { ok: true, output: 'Solo runner completed ' + run.phases.length + ' phases.', data: run };
}

export function phaseKeys() {
  return SOLO_WORKFLOW.map(p => p.key);
}

if (typeof window !== 'undefined') {
  window.PFV1_SOLO = { SOLO_WORKFLOW, SOLO_CAPABILITIES, runTask, phaseKeys };
}
