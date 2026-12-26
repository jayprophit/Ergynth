import { defineConfig } from '@playwright/test';

/* End-to-end tests run against the deployed GitHub Pages site by default.
 *   E2E_BASE_URL=https://jayprophit.github.io/Polsia-free-v1-unlimited/ npx playwright test
 * Point E2E_BASE_URL at http://localhost:4173/ (npm run preview) to test a local build.
 *
 * @playwright/test is intentionally NOT a dependency of package.json: install it
 * on demand (see e2e.yml):  npm install --no-save @playwright/test && npx playwright install chromium
 */
const baseURL = process.env.E2E_BASE_URL || 'https://jayprophit.github.io/Polsia-free-v1-unlimited/';

export default defineConfig({
  testDir: './e2e',
  timeout: 60000,
  expect: { timeout: 10000 },
  retries: 1,
  workers: 1,
  fullyParallel: false,
  reporter: [['list']],
  use: {
    baseURL,
    browserName: 'chromium',
    viewport: { width: 390, height: 844 },
    actionTimeout: 15000,
    navigationTimeout: 30000,
    screenshot: 'only-on-failure',
    trace: 'retain-on-failure',
  },
});
