/* Polsia Free v1 — optional public-page reader.
   The app is a static page, so scraping is routed through the optional local
   bridge. The bridge refuses private addresses, credentials and non-text
   content. No feature depends on this and no secret is sent from the page. */

const EVENT = 'pfv1:web-fetch';

/* Fetch a public page as { title, text, links } via the bridge, or get a clear
   not-configured result in local mode. Resolves rather than hangs. */
export function webFetch(url, timeoutMs = 20000) {
  return new Promise(resolve => {
    if (typeof window === 'undefined') {
      resolve({ ok: false, configured: false, output: 'Browser only.' });
      return;
    }
    let timer = null;
    const done = result => {
      window.removeEventListener('pfv1:bridge-result', handler);
      if (timer) clearTimeout(timer);
      resolve(result);
    };
    const handler = event => {
      const detail = event && event.detail;
      if (!detail || detail.event !== EVENT) return;
      done(detail.result || { ok: false, output: 'No result from the bridge.' });
    };
    window.addEventListener('pfv1:bridge-result', handler);
    timer = setTimeout(() => {
      done({ ok: false, configured: true, output: 'Web fetch timed out. The page may be slow or unreachable.' });
    }, timeoutMs);
    window.dispatchEvent(new CustomEvent(EVENT, {
      detail: { url: String(url || '').slice(0, 2000) }
    }));
  });
}

export const WEB_PRINCIPLES = [
  'Read public pages only; never bypass logins, paywalls or access controls',
  'Respect robots.txt and site terms before reusing content',
  'Private addresses and credentials are refused by the bridge',
  'Verify facts at the original source and keep source links',
  'No feature is gated by this capability; it is optional and local-first'
];

if (typeof window !== 'undefined') {
  window.PFV1_WEB = { webFetch, WEB_PRINCIPLES };
}
