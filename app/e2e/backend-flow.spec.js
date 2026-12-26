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
