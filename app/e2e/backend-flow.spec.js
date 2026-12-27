import { test, expect } from '@playwright/test';

/* POL-F012 integration test: real frontend against the real backend.
 * Runs only when E2E_BACKEND=1 (the e2e-backend workflow starts server/ and
 * vite preview); skipped in the deployed-site run. */

const enabled = process.env.E2E_BACKEND === '1';
test.describe('account page ↔ backend API', () => {
  test.skip(!enabled, 'needs E2E_BACKEND=1 with the local backend running');

  test('register → create company → create task → reload keeps session → logout → login', async ({ page }) => {
    const email = `e2e-${Date.now()}@example.com`;
    const password = 'correct horse battery';
    await page.goto('account/');
    await expect(page.locator('#acct-register')).toBeVisible();
    await page.fill('#acct-email', email);
    await page.fill('#acct-password', password);
    await page.fill('#acct-tenant', 'E2E Workspace');
    await page.click('#acct-register-btn');
    await expect(page.locator('#acct-me')).toContainText(email, { timeout: 15000 });
    await expect(page.locator('#acct-status')).toHaveAttribute('data-kind', 'online');
    await expect(page.locator('#acct-status')).toContainText('/api/v1');

    await page.fill('#acct-company-name', 'E2E Company');
    await page.click('#acct-company-btn');
    await expect(page.locator('#acct-companies')).toContainText('E2E Company');

    await page.fill('#acct-task-title', 'Ship the first real task');
    await page.click('#acct-task-btn');
    await expect(page.locator('#acct-tasks')).toContainText('Ship the first real task');
    await expect(page.locator('#acct-tasks')).toContainText('todo');

    // state is persistent: a reload restores the session from sessionStorage and refetches from the API
    await page.reload();
    await expect(page.locator('#acct-me')).toContainText(email, { timeout: 15000 });
    await expect(page.locator('#acct-companies')).toContainText('E2E Company');
    await expect(page.locator('#acct-tasks')).toContainText('Ship the first real task');

    // sign out revokes the server session
    await page.click('#acct-logout');
    await expect(page.locator('#acct-login')).toBeVisible();
    await page.fill('#acct-login-email', email);
    await page.fill('#acct-login-password', password);
    await page.click('#acct-login-btn');
    await expect(page.locator('#acct-me')).toContainText(email, { timeout: 15000 });
  });

  test('wrong password shows the real API error and does not pretend to succeed', async ({ page }) => {
    const email = `e2e-bad-${Date.now()}@example.com`;
    await page.goto('account/');
    await expect(page.locator('#acct-register')).toBeVisible();
    await page.fill('#acct-email', email);
    await page.fill('#acct-password', 'correct horse battery');
    await page.click('#acct-register-btn');
    await expect(page.locator('#acct-me')).toContainText(email, { timeout: 15000 });
    await page.click('#acct-logout');
    await page.fill('#acct-login-email', email);
    await page.fill('#acct-login-password', 'wrong password!!');
    await page.click('#acct-login-btn');
    await expect(page.locator('#acct-status')).toHaveAttribute('data-kind', 'error');
    await expect(page.locator('#acct-status')).toContainText('Email or password is incorrect');
    await expect(page.locator('#acct-me')).toHaveCount(0);
  });
});

test('Mission Control links a saved specification and repository to a real project', async ({ page, request }) => {
  test.skip(!enabled, 'requires the local backend');
  const base = 'http://127.0.0.1:8788';
  const post = async (path, data, token) => {
    const response = await request.post(base+'/api/v1'+path, {
      data, headers: token ? { Authorization: 'Bearer '+token } : {}
    });
    expect(response.ok(), path + " HTTP " + response.status()).toBeTruthy();
    return (await response.json()).data;
  };
  const {token} = await post('/auth/register', {
    email: 'kb-'+Date.now()+'@example.com', password: 'knowledge test password', tenant_name: 'Knowledge'
  });
  const project = await post('/creation/projects', {
    name: 'Inventory', idea: 'Track equipment locations in a warehouse', kind: 'website'
  }, token);
  await post('/repositories/import-local', {
    name: 'inventory', files: {'stock.py': 'count = 3'}, docs_ingest: false
  }, token);
  await page.addInitScript(({base, token}) => {
    localStorage.setItem('ergynth.apiBase', base);
    sessionStorage.setItem('ergynth.token', token);
  }, {base, token});
  await page.goto('mission-control/');
  await expect(page.locator('[data-testid=loading]')).toHaveCount(0);
  await page.locator('[data-tab=knowledge]').click();
  await page.getByLabel('Specification', {exact:true}).fill(
    '# Inventory\n## Requirements\n- REQ-1: The system must track forklift locations.\n<img id="unsafe-preview" src=x>');
  await page.getByText('Save document', {exact:true}).click();
  await expect(page.locator('#kb-saved')).toContainText('Saved');
  await expect(page.locator('#kb-preview summary')).toBeVisible();
  await page.locator('#kb-link select[name=project]').selectOption(project.project_id);
  await page.locator('#kb-link input').check();
  await page.getByText('Link to project', {exact:true}).click();
  await expect(page.locator('#kb-status')).toHaveText(/[1-9]\d* blocks linked · [1-9]\d* tasks added/);
  await page.getByText('Save document', {exact:true}).click();
  await expect(page.locator('#kb-saved')).toContainText('Already saved');
  await page.locator('#kb-search input').fill('forklift');
  await page.locator('#kb-search button').click();
  await expect(page.locator('#kb-results')).toContainText('unsafe-preview');
  await expect(page.locator('#unsafe-preview')).toHaveCount(0);
  await page.locator('#kb-link select[name=source]').selectOption({index:2});
  await expect(page.locator('#kb-preview')).toContainText('local-upload');
  await page.getByText('Link to project', {exact:true}).click();
  await expect(page.locator('#kb-status')).toHaveText(/[1-9]\d* nodes linked/);
});

test('Mission Control tracks moves and project blockers against SQLite', async ({page, request}) => {
  test.skip(!enabled, 'requires local backend');
  const base = 'http://127.0.0.1:8788';
  let token;
  async function post(path, data) {
    const response = await request.post(base+'/api/v1'+path, {
      data, headers: token ? {Authorization:'Bearer '+token} : {}
    });
    expect(response.ok(), path+' HTTP '+response.status()).toBeTruthy();
    return (await response.json()).data;
  }
  token = (await post('/auth/register', {email:'ops-'+Date.now()+'@example.com',
    password:'field test password', tenant_name:'Field'})).token;
  const biz = await post('/business', {name:'Field', purpose:'Manage equipment'});
  const ids = [];
  for (const name of ['Survey','Delivery']) {
    const p = await post('/business/'+biz.business_id+'/projects', {
      customer_name:name, brief:'Manage the work for '+name, idempotency_key:name
    });
    ids.push(p.project_id);
  }
  await page.addInitScript(({base,token}) => {
    localStorage.setItem('ergynth.apiBase', base);
    sessionStorage.setItem('ergynth.token', token);
  }, {base,token});
  await page.goto('mission-control/');
  await expect(page.locator('[data-testid=loading]')).toHaveCount(0);
  await page.locator('[data-tab=equipment]').click();
  const reg = page.locator('#register');
  await reg.locator('[name=equipment_id]').fill('A & B');
  await reg.locator('[name=name]').fill('Loader');
  await reg.locator('[name=location]').fill('Depot');
  await reg.locator('button').click();
  await page.locator('[data-move] [name=location]').fill('Site 2');
  await page.locator('[data-move] button').click();
  await expect(page.locator('.history li')).toHaveCount(2);
  await page.reload();
  await expect(page.locator('[data-testid=loading]')).toHaveCount(0);
  await page.locator('[data-tab=equipment]').click();
  await page.locator('[data-view]').click();
  await expect(page.locator('.history li').last()).toContainText('Site 2');
  await page.locator('[data-tab=dependencies]').click();
  const project = page.locator('#project');
  async function add(a,b) {
    await project.selectOption(ids[a]);
    await page.locator('[name=depends_on_project_id]').selectOption(ids[b]);
    await page.locator('#link button').click();
  }
  await add(1,0);
  await expect(page.locator('#list')).toContainText('Blocked by');
  await add(0,1);
  await expect(page.locator('#field-status')).toContainText('cycle');
  await project.selectOption(ids[1]);
  await page.locator('[data-remove]').click();
  await expect(page.locator('#list')).toContainText('No outstanding direct requirements');
  // cross-tenant API refusal for equipment before authorized UI deletion
  const other = await post('/auth/register', {email:'other-'+Date.now()+'@example.com', password:'field test password', tenant_name:'Other'});
  const foreign = await request.get(base + '/api/v1/equipment/' + encodeURIComponent('A & B'), {headers:{Authorization:'Bearer '+other.token}});
  expect(foreign.status()).toBe(404);
  await page.locator('[data-tab=equipment]').click();
  await expect(page.locator('[data-delete]')).toHaveCount(1);
  page.once('dialog', dialog => dialog.accept());
  await page.locator('[data-delete]').click();
  await expect(page.locator('#field-status')).toContainText('Equipment deleted.');
  await expect(page.locator('#list')).toContainText('No matching equipment.');
  await expect(page.locator('[data-delete]')).toHaveCount(0);
});
