import { test, expect } from '@playwright/test';
import { extractTables } from '../scripts/snapshot-tables.mjs';

const table = value => '<table><tr><td>' + value + '</td></tr></table>';
const link = path => '<a rel="next" href="' + path + '">Next</a>';
const pages = [
  { path: '/a', html: table('Gold') + link('/b') + '<script>document.body.remove()</script>' },
  { path: '/b', html: table(' Gold ') + table('Hydrogen') }
];

test('extracts distinct rows with every source and closes its browser context', async ({ browser }) => {
  const before = browser.contexts().length;
  const result = await extractTables(browser, pages);
  expect(result.rows).toEqual([
    { cells: ['Gold'], sources: ['/a', '/b'] },
    { cells: ['Hydrogen'], sources: ['/b'] }
  ]);
  expect(result.sources.map(s => s.rowCount)).toEqual([1, 2]);
  expect(result.sources[0].sha256).toMatch(/^[0-9a-f]{64}$/);
  expect(browser.contexts()).toHaveLength(before);
});

test('refuses external, cyclic and excessive pagination', async ({ browser }) => {
  for (const next of ['/a', 'https://example.invalid/', '/missing']) {
    await expect(extractTables(browser, [{ path: '/a', html: link(next) }])).rejects.toThrow(/pagination/);
  }
  await expect(extractTables(browser, pages, { maxPages: 1 })).rejects.toThrow(/pagination/);
});

test('rejects cancellation, oversized inputs and duplicate paths', async ({ browser }) => {
  const controller = new AbortController();
  controller.abort();
  await expect(extractTables(browser, pages, { signal: controller.signal })).rejects.toThrow();
  await expect(extractTables(browser, [pages[0], pages[0]])).rejects.toThrow(/invalid snapshot/);
  await expect(extractTables(browser, [{ path: '/a', html: 'x'.repeat(128001) }])).rejects.toThrow(/invalid snapshot/);
});
