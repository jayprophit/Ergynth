import { defineConfig } from 'vite';
import { fileURLToPath, URL } from 'node:url';
import { SURFACES } from './src/dash-data.js';

const at = (p) => fileURLToPath(new URL(p, import.meta.url));

const input = {
  main: at('index.html'),
  account: at('account/index.html'),
  new: at('new/index.html'),
  privacy: at('privacy/index.html'),
  terms: at('terms/index.html'),
  about: at('about/index.html'),
  changelog: at('changelog/index.html'),
  acceptableuse: at('acceptable-use/index.html'),
  help: at('help/index.html'),
  faq: at('faq/index.html'),
  church: at('church/index.html'),
  download: at('download/index.html'),
  downloadcode: at('download-code/index.html'),
  giftshop: at('giftshop/index.html'),
  studio: at('studio/index.html'),
  dashboard: at('dashboard/index.html'),
  tools: at('tools/index.html'),
  live: at('live/index.html'),
  human: at('human/index.html'),
  rea: at('rea/index.html'),
  missioncontrol: at('mission-control/index.html')
};
SURFACES.forEach(s => {
  if (s.slug !== 'overview') input['dash-' + s.slug] = at('dashboard/' + s.slug + '/index.html');
});
for (const slug of ['pagemurmur-9jsvs1', 'untitled-l1v2k8']) {
  input['dash-' + slug] = at('dashboard/' + slug + '/index.html');
}

export default defineConfig({
  // GitHub Pages project sites live under /<repo>/; the pages workflow sets
  // PFV1_BASE=/Ergynth/. Local builds keep the root.
  base: process.env.PFV1_BASE || '/',
  build: {
    outDir: 'dist',
    emptyOutDir: true,
    rollupOptions: { input }
  }
});
