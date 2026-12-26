/* Site base path support.
 *
 * The app is authored with root-absolute links ("/studio/", "/terms"). That is
 * correct when it is served from a domain root, but GitHub Pages project sites
 * live under "/<repository>/" (here "/Polsia-free-v1-unlimited/"). Vite's
 * `base` option rewrites the JS/CSS/asset URLs it builds; this module does the
 * same for every remaining root-absolute anchor/image in the page, including
 * markup that other modules inject later (team channel, dashboard nav, docs).
 *
 * When the site is served from the root (BASE_URL === "/") nothing is touched.
 */
export const BASE = (import.meta && import.meta.env && import.meta.env.BASE_URL) || '/';
const PREFIX = BASE.endsWith('/') ? BASE : BASE + '/';

/** Prefix a root-absolute app path with the deployment base, idempotently. */
export function sitePath(p) {
  if (typeof p !== 'string' || !p.startsWith('/') || p.startsWith('//')) return p;
  if (PREFIX === '/') return p;
  if (p === PREFIX.slice(0, -1) || p.startsWith(PREFIX)) return p;
  return PREFIX + p.slice(1);
}

function fixElement(el) {
  for (const attr of ['href', 'src']) {
    const v = el.getAttribute && el.getAttribute(attr);
    if (v && v.startsWith('/') && !v.startsWith('//') && !v.startsWith(PREFIX)) {
      el.setAttribute(attr, sitePath(v));
    }
  }
}

export function applyBase(node) {
  if (PREFIX === '/') return;
  const start = node && node.nodeType ? node : document;
  if (start.nodeType === 1) fixElement(start);
  const scope = start.querySelectorAll ? start : document;
  scope.querySelectorAll('[href^="/"], [src^="/"]').forEach(fixElement);
}

/** Run once at import and keep fixing nodes that other modules inject. */
export function initBase() {
  if (PREFIX === '/') return;
  if (typeof document === 'undefined') return;
  applyBase(document);
  if (typeof MutationObserver !== 'function') return;
  try {
    new MutationObserver((records) => {
      for (const rec of records) {
        rec.addedNodes.forEach((n) => { if (n && n.nodeType === 1) applyBase(n); });
      }
    }).observe(document.documentElement, { childList: true, subtree: true });
  } catch { /* observers unavailable: the initial pass still ran */ }
}

initBase();
