// WP-068/069: read-only extraction from supplied HTML snapshots only.
// A trusted caller owns the Playwright browser. No live URL or script execution.
import { createHash } from 'node:crypto';

const hash = value => createHash('sha256').update(value).digest('hex');
const origin = 'https://snapshot.invalid';

export async function extractTables(browser, snapshots, { signal, maxPages = 10 } = {}) {
  if (!Number.isInteger(maxPages) || maxPages < 1 || maxPages > 20 ||
      !Array.isArray(snapshots) || !snapshots.length || snapshots.length > 20)
    throw new Error('invalid page limits');
  const pages = new Map();
  for (const { path, html } of snapshots) {
    if (typeof path !== 'string' || !/^\/[a-zA-Z0-9_-]{1,80}$/.test(path) ||
        pages.has(path) || typeof html !== 'string' || Buffer.byteLength(html) > 128000)
      throw new Error('invalid snapshot');
    pages.set(path, html);
  }
  signal?.throwIfAborted();
  const context = await browser.newContext({ javaScriptEnabled: false,
    serviceWorkers: 'block', acceptDownloads: false });
  const cancel = () => { void context.close().catch(() => {}); };
  signal?.addEventListener('abort', cancel, { once: true });
  try {
    signal?.throwIfAborted();
    const page = await context.newPage();
    let path = snapshots[0].path;
    await context.route('**/*', route => {
      const req = route.request();
      if (req.url() !== origin + path || !req.isNavigationRequest() ||
          req.frame() !== page.mainFrame() || req.method() !== 'GET') return route.abort();
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: pages.get(path),
        headers: { 'Content-Security-Policy': "default-src 'none'; base-uri 'none'; form-action 'none'; sandbox" } });
    });
    const sources = [], seen = new Set(), rows = new Map();
    while (path !== null) {
      signal?.throwIfAborted();
      if (!pages.has(path) || seen.has(path) || seen.size >= maxPages)
        throw new Error('unapproved, cyclic or excessive pagination');
      seen.add(path);
      await page.goto(origin + path, { timeout: 5000, waitUntil: 'domcontentloaded' });
      if (page.url() !== origin + path) throw new Error('unexpected navigation');
      const data = await page.evaluate(() => {
        const links = document.querySelectorAll('a[rel~="next"]');
        const items = document.querySelectorAll('table tr');
        if (links.length > 1 || items.length > 500) throw new Error('ambiguous or oversized page');
        return { next: links.length ? links[0].getAttribute('href') || '' : null,
          rows: Array.from(items, row => Array.from(row.cells, cell =>
            cell.textContent.trim().replace(/\s+/g, ' '))).filter(row => row.length) };
      });
      sources.push({ path, sha256: hash(pages.get(path)), rowCount: data.rows.length });
      for (const cells of data.rows) {
        const id = hash(JSON.stringify(cells));
        if (!rows.has(id)) rows.set(id, { cells, sources: [] });
        const refs = rows.get(id).sources;
        if (!refs.includes(path)) refs.push(path);
        if (rows.size > 1000) throw new Error('row limit exceeded');
      }
      path = data.next;
    }
    signal?.throwIfAborted();
    return { schema: 'ergynth.snapshot-tables/1', sources, rows: [...rows.values()] };
  } finally {
    signal?.removeEventListener('abort', cancel);
    await context.close();
  }
}
