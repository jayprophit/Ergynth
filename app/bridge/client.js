/* Polsia Free v1 - optional bridge client adapter.
   Included on every served page. The app stays fully functional in local/test
   mode; when a local bridge is running (or one is configured), the app's real
   intents are forwarded to it. No feature is gated by the bridge. */
(function () {
  'use strict';

  var STORAGE_KEY = 'pfv1_bridge_config';
  var DEFAULT_URL = 'http://127.0.0.1:8787';

  var EVENT_ROUTES = {
    'pfv1:payment-checkout': '/api/payments/checkout',
    'pfv1:payment-invoice': '/api/payments/invoice',
    'pfv1:payment-receipt': '/api/payments/receipt',
    'pfv1:payment-crypto': '/api/payments/crypto',
    'pfv1:email-send': '/api/email/send',
    'pfv1:oauth-refresh': '/api/oauth/refresh',
    'pfv1:oauth-token': '/api/oauth/refresh',
    'pfv1:report': '/api/webhook',
    'pfv1:browser-action': '/api/browser/action',
    'pfv1:capability': '/api/capability',
    'pfv1:media-stt': '/api/media/stt',
    'pfv1:media-tts': '/api/media/tts',
    'pfv1:media-image': '/api/media/image',
    'pfv1:media-video': '/api/media/video',
    'pfv1:trading-paper': '/api/trading/paper',
    'pfv1:trading-live': '/api/trading/live',
    'pfv1:connectors-status': '/api/connectors/status',
    'pfv1:connectors-call': '/api/connectors/call',
    'pfv1:web-fetch': '/api/web/fetch',
    'pfv1:search-query': '/api/search/query'
  };

  function config() {
    try {
      var saved = JSON.parse(localStorage.getItem(STORAGE_KEY) || 'null');
      if (saved && saved.url) return saved;
    } catch (e) { /* ignore */ }
    var url = window.__PFV1_BRIDGE_URL || '';
    return { url: url, token: window.__PFV1_BRIDGE_TOKEN || '', auto: true };
  }

  function save(cfg) {
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(cfg)); } catch (e) { /* ignore */ }
  }

  function base() {
    var c = config();
    return (c.url || '').replace(/\/$/, '');
  }

  function call(route, body) {
    var root = base();
    if (!root) {
      return Promise.resolve({ ok: false, configured: false,
        output: 'No bridge configured — local/test mode. No feature is locked.' });
    }
    var headers = { 'Content-Type': 'application/json' };
    var c = config();
    if (c.token) headers['X-Bridge-Token'] = c.token;
    return fetch(root + route, {
      method: 'POST', headers: headers, body: JSON.stringify(body || {})
    }).then(function (r) { return r.json(); }).catch(function (e) {
      return { ok: false, configured: true, output: 'Bridge unreachable: ' + String(e) };
    });
  }

  function status() {
    var root = base();
    if (!root) return Promise.resolve({ ok: false, configured: false, output: 'No bridge configured.' });
    var headers = {};
    var c = config();
    if (c.token) headers['X-Bridge-Token'] = c.token;
    return fetch(root + '/health', { headers: headers })
      .then(function (r) { return r.json(); })
      .catch(function (e) { return { ok: false, configured: true, output: 'Bridge unreachable: ' + String(e) }; });
  }

  // Probe only a bridge the person explicitly configured. With no configured
  // address the adapter stays completely silent (no failed local requests),
  // and every feature keeps working in local/test mode.
  function autoDetect() {
    var c = config();
    if (!c.url || !c.auto) return;
    var probe = function (url) {
      return fetch(url.replace(/\/$/, '') + '/health')
        .then(function (r) { return r.ok ? r.json() : null; })
        .catch(function () { return null; });
    };
    probe(c.url).then(function (res) {
      if (res && res.ok) {
        save({ url: c.url, token: c.token || '', auto: true });
        window.dispatchEvent(new CustomEvent('pfv1:bridge-ready', { detail: res }));
      }
    });
  }

  Object.keys(EVENT_ROUTES).forEach(function (eventName) {
    window.addEventListener(eventName, function (e) {
      var route = EVENT_ROUTES[eventName];
      call(route, (e && e.detail) || {}).then(function (result) {
        window.dispatchEvent(new CustomEvent('pfv1:bridge-result', {
          detail: { event: eventName, route: route, result: result }
        }));
      });
    });
  });

  window.PFV1_BRIDGE = {
    call: call,
    status: status,
    routes: EVENT_ROUTES,
    configure: function (url, token) {
      save({ url: url || '', token: token || '', auto: false });
      return config();
    },
    disable: function () { save({ url: '', token: '', auto: false }); }
  };

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', autoDetect);
  } else {
    autoDetect();
  }
})();
