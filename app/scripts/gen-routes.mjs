/* Generate one static HTML entry per dashboard surface so every surface is a
   real route in app/dist (index.html at its own path). Runs before vite build.
   Only writes inside app/dashboard/. */
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { SURFACES } from '../src/dash-data.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const dashDir = path.resolve(here, '..', 'dashboard');
const template = fs.readFileSync(path.join(dashDir, 'index.html'), 'utf8');

for (const s of SURFACES) {
  if (s.slug === 'overview') continue; // /dashboard/index.html already exists
  const dir = path.join(dashDir, s.slug);
  fs.mkdirSync(dir, { recursive: true });
  const html = template.replace('data-surface="overview"', 'data-surface="' + s.slug + '"');
  fs.writeFileSync(path.join(dir, 'index.html'), html, 'utf8');
}

/* The two company links from the request open the authenticated dashboard too. */
const ALIASES = ['pagemurmur-9jsvs1', 'untitled-l1v2k8'];
for (const slug of ALIASES) {
  const dir = path.join(dashDir, slug);
  fs.mkdirSync(dir, { recursive: true });
  fs.writeFileSync(path.join(dir, 'index.html'), template, 'utf8');
}

console.log('Generated ' + (SURFACES.length - 1 + ALIASES.length) + ' dashboard routes.');
