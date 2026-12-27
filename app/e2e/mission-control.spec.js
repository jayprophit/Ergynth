import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';

const registry = JSON.parse(readFileSync(fileURLToPath(new URL('../../requirements/registry.json', import.meta.url)), 'utf8'));
const requirementTotal = registry.work_packages.reduce((n, wp) => n + wp.requirements.length, 0);

/* Functional Mission Control UI test against mocked backend responses.
 * Verifies every control is wired to the documented API contract. */

test('Mission Control signs in, creates a business/project and approves an approval', async ({ page }) => {
  const businesses = [{ id: 'bz_1', name: 'Atlas Research', purpose: 'Research', hive_id: 'hv_1', status: 'active' }];
  const projects = [];
  let releaseReport;
  const delayReport = new Promise(resolve => { releaseReport = resolve; });
  const approvals = [{ id: 'ap_1', action: 'business.invoice.issue', risk: 'high', status: 'pending',
                       requester: 'user-1', expires_at: '2030-01-01T00:00:00.000000Z', escalation_level: 0 }];
  const json = (route, data, status = 200) => route.fulfill({
    status, contentType: 'application/json', body: JSON.stringify(data)
  });
  await page.route('**/api/v1/**', async route => {
    const req = route.request();
    const url = new URL(req.url());
    const path = url.pathname.replace(/^.*\/api\/v1/, '');
    const method = req.method();
    if (path === '/auth/login' && method === 'POST') {
      return json(route, { data: { token: 'tok-test', user: { id: 'u1', email: 'owner@example.com', role: 'owner', tenant_id: 'tn_1' } } });
    }
    if (path === '/business' && method === 'GET') return json(route, { data: businesses });
    if (path === '/business' && method === 'POST') {
      const body = req.postDataJSON();
      const b = { id: 'bz_2', name: body.name, purpose: body.purpose, hive_id: 'hv_1', status: 'active' };
      businesses.push(b);
      return json(route, { data: { business_id: b.id, name: b.name, purpose: b.purpose, hive_id: 'hv_1', departments: [], agents: [] } }, 201);
    }
    if (path === '/business/bz_1/projects' && method === 'POST') {
      const body = req.postDataJSON();
      const p = { id: 'bp_new', business_id: 'bz_1', customer_name: body.customer_name, brief: body.brief,
                  amount_cents: body.amount_cents, currency: 'USD', stage: 'brief_received', status: 'brief_received',
                  quote_id: null, invoice_id: null, invoice: null };
      projects.push(p);
      return json(route, { data: { project_id: 'bp_new', duplicate: false, stage: 'brief_received' } }, 201);
    }
    if (path === '/creation/projects' && method === 'GET') return json(route, {data: []});
    if (path === '/business/bz_1' && method === 'GET') {
      await delayReport;
      return json(route, { data: { business: businesses[0], departments: [], agents: [], projects,
        lessons: [], events: [], totals: { projects: projects.length, invoiced_cents: 0, delivered_projects: 0, synthetic: true }, external_commitments: false } });
    }
    if (path === '/business/bz_1/projects/bp_new/step' && method === 'POST') {
      const body = req.postDataJSON();
      const p = projects.find(x => x.id === 'bp_new');
      if (p) p.stage = body.step === 'research' ? 'research_complete' : p.stage;
      return json(route, { data: { duplicate: false, digest: 'sha256:' + 'a'.repeat(64) } });
    }
    if (path === '/hive') return json(route, { data: { exists: true, hive_id: 'hv_1', name: 'Ergynth Hive Mind',
      fingerprint: 'sha256:abc', agents: [{ agent_id: 'ag_1', specialist: 'research', capabilities: ['research'], status: 'active', reputation: 0.5 }],
      tasks: [], memory: [], decisions: [] } });
    if (path === '/providers/readiness') return json(route, { data: { status: 'blocked_no_live_provider',
      genuine_live_provider_configured: false, providers: [], credential_refs: { openrouter: { configured: false, ref: 'env:OPENROUTER_API_KEY' } },
      blockers: ['no authorised live provider credential reference'], note: 'Deterministic providers labelled simulated.' } });
    if (path === '/workers/remote') return json(route, { data: [] });
    if (path === '/workers') return json(route, { data: [] });
    if (path === '/approvals' && method === 'GET') return json(route, { data: approvals });
    if (path === '/approvals/ap_1' && method === 'GET') {
      return json(route, { data: { ...approvals[0], payload: { amount_cents: 25000, synthetic: true } } });
    }
    if (path === '/approvals/ap_1/events' && method === 'GET') {
      return json(route, { data: [{ at: '2030-01-01T00:00:00Z', event: 'requested', actor: 'user-1' }] });
    }
    if (path === '/approvals/ap_1/decide' && method === 'POST') {
      approvals[0].status = req.postDataJSON().approve ? 'approved' : 'rejected';
      return json(route, { data: { id: 'ap_1', status: approvals[0].status } });
    }
    if (path === '/notifications' && method === 'GET') return json(route, { data: [] });
    if (path === '/requirements/summary') return json(route, { data: { total: requirementTotal, work_packages: registry.work_packages.length,
      statuses: { IMPLEMENTED: 180, PARTIAL: 60, NOT_STARTED: 370 }, updated: '2026-12-27' } });
    if (path === '/ecosystem/capabilities') return json(route, { data: { manifests: { schema: 'ergynth.capabilities/1', upstreams: {} },
      mat: { repository: 'jayprophit/Materials-Atlas-Table-Codex---MAT', revision: '9fe22a75', records: 119, read_only: true },
      federation: null, profiles: ['standalone', 'hybrid'] } });
    if (path === '/mat/records') return json(route, { data: [{ mat_id: 'MAT:0013', record_name: 'Aluminium', record_class: 'CHEMICAL_ELEMENT' }] });
    if (path === '/health') return json(route, { data: { ok: true } });
    if (path === '/ready') return json(route, { data: { ok: true } });
    if (path === '/auth/logout') return json(route, { data: null });
    return json(route, { error: { message: 'unmocked ' + method + ' ' + path } }, 404);
  });

  await page.goto('mission-control/');
  await expect(page.getByTestId('login-panel')).toBeVisible();
  await page.getByTestId('login-email').fill('owner@example.com');
  await page.getByTestId('login-password').fill('correct horse battery');
  await page.getByTestId('login-submit').click();
  await expect(page.getByTestId('overview')).toBeVisible();
  await expect(page.getByTestId('metric-requirements')).toHaveText(String(requirementTotal));
  await expect(page.getByTestId('metric-businesses')).toHaveText('1');
  await expect(page.getByTestId('metric-live-provider')).toHaveText('blocked');

  await page.getByRole('button', { name: 'Providers' }).click();
  await expect(page.getByTestId('provider-status')).toHaveText('blocked_no_live_provider');

  await page.getByRole('button', { name: 'Approvals' }).click();
  await page.getByTestId('inspect-ap_1').click();
  await expect(page.getByTestId('approval-detail')).toContainText('business.invoice.issue');
  await expect(page.getByTestId('approval-detail')).toContainText('25000');
  await page.getByTestId('approve-approval').click();
  await expect(page.getByTestId('message')).toContainText('Approval approved');

  await page.getByRole('button', { name: 'Businesses' }).click();
  await page.getByTestId('select-business-bz_1').click();
  await page.getByTestId('project-form').locator('input[name="customer_name"]').fill('Synthetic Client');
  await page.getByTestId('project-form').locator('textarea[name="brief"]').fill('Assess aluminium for lightweight packaging');
  releaseReport();
  await expect(page.getByTestId('business-report')).toBeVisible();
  await expect(page.getByPlaceholder('Synthetic customer')).toHaveValue('Synthetic Client');
  await page.getByTestId('create-project').click();
  await expect(page.getByTestId('message')).toContainText('Project created');
  await expect(page.getByTestId('project-bp_new')).toContainText('Synthetic Client');
  await page.getByTestId('project-bp_new').getByRole('button', { name: 'research' }).click();
  await expect(page.getByTestId('message')).toContainText('research');

  await page.getByRole('button', { name: 'Create', exact: true }).click();
  const idea = page.locator('textarea[name="idea"]');
  await idea.fill('A scheduling application');
  const draft = page.getByRole('button', { name: 'Draft with on-device AI' });
  await page.evaluate(() => Object.defineProperty(window, 'LanguageModel', { configurable: true, value: undefined }));
  await draft.click();
  await expect(page.locator('[data-draft-status]')).toContainText('No ready browser model');
  // Browser API contract fixture only, never evidence of real inference.
  await page.evaluate(() => Object.defineProperty(window, 'LanguageModel', { value: {
    availability: async () => 'available',
    create: async () => ({
      prompt: async input => window.echoDraft ? 'Echo: ' + input : 'Review shifts <script>bad()</script>',
      destroy: () => { window.draftClosed = true; }
    })
  }}));
  await draft.click();
  await expect(page.locator('[data-candidate]')).toHaveValue('Review shifts <script>bad()</script>');
  await expect(idea).toHaveValue('A scheduling application');
  expect(await page.evaluate(() => window.draftClosed)).toBe(true);
  await page.getByRole('button', {name:'Replace idea with draft'}).click();
  await expect(idea).toHaveValue('Review shifts <script>bad()</script>');
  await page.evaluate(() => { window.echoDraft = true; });
  await draft.click();
  await expect(page.locator('[data-draft-status]')).toContainText('Model echoed');
  await expect(page.locator('[data-candidate]')).toBeHidden();
});
