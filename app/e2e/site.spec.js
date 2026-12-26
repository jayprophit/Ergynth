import { test, expect } from '@playwright/test';

/* End-to-end checks against the DEPLOYED site (GitHub Pages project path).
 *
 * They guard the things a unit test cannot see: that the production build is
 * served under its base path, that no request 404s, that navigation works,
 * that the workspace accepts a task, and that the dashboard renders.
 */

const BASE_PATH = new URL(process.env.E2E_BASE_URL || 'https://jayprophit.github.io/Polsia-free-v1-unlimited/').pathname;

/** Fail the test on any uncaught page error or any 4xx/5xx response. */
function watchForFailures(page) {
  const problems = [];
  page.on('pageerror', (err) => {
    const stack = String((err && err.stack) || '').split('\n').slice(1, 5).map((x) => x.trim()).join(' <- ');
    problems.push('pageerror: ' + err.message + (stack ? ' [' + stack + ']' : ''));
  });
  page.on('response', (res) => {
    const status = res.status();
    if (status >= 400) problems.push(status + ' ' + res.url());
  });
  page.on('requestfailed', (req) => {
    const f = req.failure();
    if (f && !/net::ERR_ABORTED/.test(f.errorText || '')) problems.push('failed ' + req.url() + ' ' + f.errorText);
  });
  return problems;
}

test.describe('deployed site', () => {
  test('login page loads with no failed requests or script errors', async ({ page }) => {
    const problems = watchForFailures(page);
    const res = await page.goto('./');
    expect(res.status()).toBe(200);
    await expect(page).toHaveTitle(/Polsia Free v1/);
    await expect(page.locator('#email')).toBeVisible();
    await expect(page.getByRole('button', { name: /Continue with Google/i })).toBeVisible();
    await page.waitForLoadState('networkidle');
    expect(problems).toEqual([]);
  });

  test('cookie banner: shown until a choice is made, then remembered', async ({ page }) => {
    await page.goto('./');
    const accept = page.getByRole('button', { name: 'ACCEPT ALL' });
    await expect(accept).toBeVisible();
    await accept.click();
    await expect(page.locator('.consent-banner')).toBeHidden();
    await page.reload();
    await expect(page.locator('.consent-banner')).toBeHidden();
  });

  test('"Get started" navigates to /new/ under the site base path', async ({ page }) => {
    const problems = watchForFailures(page);
    await page.goto('./');
    await page.getByRole('button', { name: 'REJECT ALL' }).click().catch(() => {});
    await page.getByRole('link', { name: /Get Started/i }).first().click();
    await expect(page).toHaveURL(new RegExp(escapeRe(BASE_PATH) + 'new/?$'));
    await expect(page.getByRole('heading', { name: "Let's get started.", level: 1 })).toBeVisible();
    // footer links carry the deployment base path
    const footerHref = await page.locator('footer a, .polsia-footer a').first().getAttribute('href');
    expect(footerHref.startsWith(BASE_PATH)).toBe(true);
    expect(problems).toEqual([]);
  });

  test('workspace: team roster renders and a typed task is accepted', async ({ page }) => {
    const problems = watchForFailures(page);
    const consoleErrors = [];
    page.on('console', (m) => { if (m.type() === 'error') consoleErrors.push(m.text()); });
    await page.goto('studio/');
    await expect(page.getByRole('heading', { level: 1, name: 'Polsia Free v1' })).toBeVisible();
    expect(await page.getByRole('tab').count()).toBeGreaterThanOrEqual(15);
    await expect(page.getByText(/members/).first()).toBeVisible();

    // the task composer lives in the Work room tab (Team is the default tab)
    await page.getByRole('tab', { name: /Work room/i }).click();
    const input = page.locator('#task-title');
    await expect(input).toBeVisible();
    await input.fill('Research three competitors and summarise what they do');
    await page.locator('#task-go').click();
    // The task must appear on the board (data-board-task cards) — that is the
    // user-visible proof the task was accepted, independent of async phase logs.
    const card = page.locator('[data-board-task]').first();
    try {
      await card.waitFor({ state: 'visible', timeout: 20000 });
    } catch {
      const logNow = (await page.locator('#task-log').innerText()).trim();
      throw new Error('pressing Go did not add a task to the board. log="' + logNow.slice(0, 200)
        + '" problems=' + JSON.stringify(problems) + ' console=' + JSON.stringify(consoleErrors.slice(-8)));
    }
    await expect(card).toContainText(/Research three competitors/i);
    // the activity log starts reporting as the loop runs
    await expect(page.locator('#task-log')).not.toHaveText(/^\$ team ready — type a task to begin$/i, { timeout: 30000 });
    expect(problems).toEqual([]);
  });

  test('dashboard deep route renders its controls', async ({ page }) => {
    const problems = watchForFailures(page);
    await page.goto('dashboard/social/');
    await expect(page.getByRole('heading', { level: 2, name: 'Polsia' })).toBeVisible();
    await expect(page.getByRole('button', { name: /AUTO MODE/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Tasks|SEE ALL TASKS/i }).first()).toBeVisible();
    expect(problems).toEqual([]);
  });

  test('every main route loads, is styled, and has no dead requests', async ({ page }) => {
    const routes = ['', 'new/', 'studio/', 'dashboard/', 'about/', 'privacy/', 'terms/', 'help/', 'faq/'];
    for (const route of routes) {
      const problems = watchForFailures(page);
      const res = await page.goto(route);
      expect(res.status(), route || '/').toBe(200);
      await expect(page.locator('h1, main, form').first(), route || '/').toBeVisible();
      const stylesheets = await page.locator('link[rel="stylesheet"]').count();
      expect(stylesheets, `${route || '/'} stylesheets`).toBeGreaterThan(0);
      const cssHref = await page.locator('link[rel="stylesheet"]').first().getAttribute('href');
      expect(cssHref, `css href for ${route || '/'}`).toContain(BASE_PATH);
      await page.waitForLoadState('networkidle');
      expect(problems, `problems on /${route}`).toEqual([]);
    }
  });
});

function escapeRe(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
}
