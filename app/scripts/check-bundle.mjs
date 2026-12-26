/* Bundle budget check for the built site (app/dist).
 *
 * Senior-level guardrail: a build that suddenly ships twice the JavaScript
 * fails here before it reaches a user. Sizes are gzip (what a browser
 * downloads). Budgets are deliberately generous today (current build is
 * ~164 KB JS gzip) and exist to catch regressions, not to micro-optimise.
 *
 *   node scripts/check-bundle.mjs             # after `npm run build`
 *   node scripts/check-bundle.mjs --json      # machine-readable summary
 */
import { readdirSync, readFileSync, statSync, existsSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { resolve, relative, extname } from 'node:path';

const here = resolve(import.meta.dirname, '..');
const dist = resolve(here, 'dist');
const asJson = process.argv.includes('--json');

if (!existsSync(dist)) {
  console.error('check-bundle: app/dist does not exist. Run `npm run build` first.');
  process.exit(2);
}

/** Budgets in KB of gzip. */
export const BUDGETS_KB = {
  jsTotal: 300,
  jsSingle: 120,
  cssTotal: 60,
  htmlTotal: 160,
};

const rows = [];
let totals = { js: 0, css: 0, html: 0, other: 0, raw: 0 };

function walk(dir) {
  for (const name of readdirSync(dir)) {
    const full = resolve(dir, name);
    const info = statSync(full);
    if (info.isDirectory()) { walk(full); continue; }
    const ext = extname(name).toLowerCase();
    const kind = ext === '.js' || ext === '.mjs' ? 'js'
      : ext === '.css' ? 'css'
      : ext === '.html' ? 'html' : 'other';
    const raw = readFileSync(full);
    const gz = gzipSync(raw, { level: 6 }).length;
    rows.push({ path: relative(dist, full), kind, raw: raw.length, gz });
    totals[kind] += gz;
    totals.raw += raw.length;
  }
}
walk(dist);

const jsFiles = rows.filter((r) => r.kind === 'js');
const biggestJs = jsFiles.reduce((a, b) => (b.gz > a.gz ? b : a), { path: '-', gz: 0 });
const kb = (n) => +(n / 1024).toFixed(1);

const checks = [
  ['js total gzip', kb(totals.js), BUDGETS_KB.jsTotal],
  ['js single file gzip', kb(biggestJs.gz), BUDGETS_KB.jsSingle],
  ['css total gzip', kb(totals.css), BUDGETS_KB.cssTotal],
  ['html total gzip', kb(totals.html), BUDGETS_KB.htmlTotal],
];

const failures = checks.filter(([, value, budget]) => value > budget);
const summary = {
  files: rows.length,
  totalsKb: { js: kb(totals.js), css: kb(totals.css), html: kb(totals.html), other: kb(totals.other),
              allGzip: kb(totals.js + totals.css + totals.html + totals.other), raw: kb(totals.raw) },
  biggestJs: { path: biggestJs.path, gzipKb: kb(biggestJs.gz) },
  budgetsKb: BUDGETS_KB,
  checks: checks.map(([name, value, budget]) => ({ name, valueKb: value, budgetKb: budget, ok: value <= budget })),
  ok: failures.length === 0,
};

if (asJson) {
  console.log(JSON.stringify(summary, null, 2));
} else {
  console.log('Bundle budget (gzip):');
  for (const c of summary.checks) {
    console.log(`  ${c.ok ? 'ok  ' : 'FAIL'}  ${c.name.padEnd(22)} ${String(c.valueKb).padStart(7)} KB  (budget ${c.budgetKb} KB)`);
  }
  console.log(`  files: ${summary.files} · all gzip ${summary.totalsKb.allGzip} KB · raw ${summary.totalsKb.raw} KB · biggest JS ${summary.biggestJs.path} (${summary.biggestJs.gzipKb} KB)`);
  if (!summary.ok) {
    console.error('\nBundle budget exceeded. Reduce the bundle or raise BUDGETS_KB in scripts/check-bundle.mjs on purpose.');
  }
}
process.exit(summary.ok ? 0 : 1);
