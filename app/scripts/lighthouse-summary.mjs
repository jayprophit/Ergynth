/* Print Lighthouse category scores from .lighthouseci as a markdown table.
 * Used by the quality workflow; also useful locally after `lhci autorun`.
 *   node scripts/lighthouse-summary.mjs            # markdown to stdout
 */
import { readFileSync, existsSync, readdirSync } from 'node:fs';
import { resolve } from 'node:path';

const dir = resolve(import.meta.dirname, '..', '.lighthouseci');
if (!existsSync(dir)) {
  console.log('No .lighthouseci directory — run `npx @lhci/cli@0.14.x autorun` first.');
  process.exit(0);
}

const manifestPath = resolve(dir, 'manifest.json');
let lhrFiles = [];
if (existsSync(manifestPath)) {
  const manifest = JSON.parse(readFileSync(manifestPath, 'utf8'));
  lhrFiles = manifest.map((m) => m.jsonPath).filter(Boolean);
} else {
  lhrFiles = readdirSync(dir).filter((f) => f.endsWith('.json') && f.includes('lhr')).map((f) => resolve(dir, f));
}

const rows = [];
for (const file of lhrFiles) {
  let lhr;
  try { lhr = JSON.parse(readFileSync(file, 'utf8')); } catch { continue; }
  if (!lhr.categories) continue;
  const score = (k) => (lhr.categories[k] && typeof lhr.categories[k].score === 'number'
    ? Math.round(lhr.categories[k].score * 100) : '–');
  rows.push({
    url: (lhr.finalDisplayedUrl || lhr.requestedUrl || '?').replace(/^https?:\/\/[^/]+/,
      ''),
    perf: score('performance'), a11y: score('accessibility'),
    bp: score('best-practices'), seo: score('seo'),
    lcp: lhr.audits && lhr.audits['largest-contentful-paint'] ? lhr.audits['largest-contentful-paint'].displayValue : '–',
    tbt: lhr.audits && lhr.audits['total-blocking-time'] ? lhr.audits['total-blocking-time'].displayValue : '–',
  });
}

if (rows.length === 0) { console.log('No Lighthouse JSON reports found.'); process.exit(0); }
console.log('| page | performance | accessibility | best-practices | seo | LCP | TBT |');
console.log('|---|---|---|---|---|---|---|');
for (const r of rows) {
  console.log(`| ${r.url} | ${r.perf} | ${r.a11y} | ${r.bp} | ${r.seo} | ${r.lcp} | ${r.tbt} |`);
}
const avg = (k) => Math.round(rows.reduce((s, r) => s + (typeof r[k] === 'number' ? r[k] : 0), 0) / rows.length);
console.log('');
console.log(`Average over ${rows.length} page(s): performance ${avg('perf')}, accessibility ${avg('a11y')}, best-practices ${avg('bp')}, seo ${avg('seo')}.`);
