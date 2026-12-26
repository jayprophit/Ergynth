// Keep the previous built site so a bad build can be rolled back locally.
// Free, local-only, no network and no credentials.
import { cpSync, existsSync, rmSync } from 'node:fs';
import { resolve } from 'node:path';

const root = resolve(import.meta.dirname, '..');
const dist = resolve(root, 'dist');
const previous = resolve(root, 'dist.previous');

if (existsSync(dist)) {
  rmSync(previous, { recursive: true, force: true });
  cpSync(dist, previous, { recursive: true });
  console.log('snapshot: dist -> dist.previous');
} else {
  console.log('snapshot: no dist yet');
}
