# Polsia Free v1 — optional local bridge

The app is a static site, so it cannot safely hold OAuth secrets, SMTP
passwords or payment keys. This bridge holds them in **environment variables**
and exposes a small, allowlisted HTTP API. It is optional: the app works fully
without it in local/test mode, and a missing key never locks a feature.

## Run

```bash
cd app/bridge
# Windows PowerShell:
#   Get-Content .env.example | ForEach-Object { ... }  # or set vars in your shell
python server.py
```

Health check: `http://127.0.0.1:8787/health`

## Routes (allowlisted — nothing else exists)

| Route | Purpose | Env secret required |
|---|---|---|
| `GET /health` | Status + which secrets are configured | none |
| `POST /api/email/send` | Send real email via your SMTP | `SMTP_*` |
| `POST /api/payments/checkout` | Create a Stripe Checkout session (requires `confirm: true`) | `STRIPE_SECRET_KEY` |
| `POST /api/oauth/refresh` | Refresh an expiring provider token | `OAUTH_<PROVIDER>_*` |
| `POST /api/webhook` | Deliver a report/intent to your own endpoint | `BRIDGE_WEBHOOK_URL` |
| `POST /api/payments/invoice` | Issue a B2C/B2B/A2A/other invoice as JSON + HTML + PDF | none (local records) |
| `POST /api/payments/receipt` | Issue a PDF receipt | none (local records) |
| `POST /api/payments/crypto` | Web3 payment request with wallet URI + QR; settlement stays with your wallet/provider | `CRYPTO_<TOKEN>_ADDRESS` |
| `POST /api/payments/card` / `checkout` | Stripe or PayPal checkout, mode-aware | `STRIPE_SECRET_KEY` or `PAYPAL_CLIENT_ID/SECRET` |
| `POST /api/media/stt`, `/tts`, `/image`, `/video` | Local speech-to-text, TTS, image and slideshow video | none (faster-whisper, edge-tts, Pillow, ffmpeg) |
| `POST /api/search/query` | Local FTS5/BM25 search over documents the page sends (in-memory SQLite) | none |
| `POST /api/web/fetch` | Read a public page as text + links (SSRF-safe, 1 MiB cap) | none |
| `POST /api/trading/paper` | Record a simulated trade (validated symbol/side/amount/price) | none |
| `POST /api/trading/live` | Forward a confirmed order to your own executor | `TRADING_WEBHOOK_URL` |
| `POST /api/connectors/status` / `call` | Status and allowlisted calls for user-configured connectors | per-connector (see `connectors.py`) |
| `POST /api/browser/action` | Allowlisted browser CLI actions on your own browser | local `BROWSE_CLI` or Playwright |
| `POST /api/capability` | Forward one capability name to the routes above | as the target route |

Every payment call requires `confirm: true` for that specific transaction.
Records and documents are written to `bridge/records/` on your machine.
No payment unlocks a feature.

A missing secret returns `configured: false` with a clear message — no feature
is gated. Real payments additionally require per-transaction `confirm: true`.

## Wire the client

Include `client.js` after the app scripts, then either set globals before it:

```html
<script>window.__PFV1_BRIDGE_URL='http://127.0.0.1:8787';</script>
<script src="/bridge/client.js"></script>
```

or configure at runtime from DevTools / the studio:

```js
PFV1_BRIDGE.configure('http://127.0.0.1:8787', 'your-token');
```

The client forwards the app's existing intents (`pfv1:payment-checkout`,
`pfv1:email-send`, `pfv1:oauth-refresh`, `pfv1:report`) and emits
`pfv1:bridge-result` with the outcome. `PFV1_BRIDGE.status()` reports health.

## Security notes

- Binds to `127.0.0.1` by default — not reachable from the network.
- Optional `BRIDGE_TOKEN` shared secret via `X-Bridge-Token`.
- Only allowlisted paths exist; unknown paths return 404.
- **Browser origins are checked**: only the local app (`http://localhost…`,
  `http://127.0.0.1…`, or a page opened from disk, Origin `null`/`file://`) may
  call the bridge. A request carrying any other `Origin` is refused with 403
  and written to the audit log, and CORS headers never use a wildcard. Without
  this, any website you visit could try to drive your local bridge. Non-browser
  clients (curl, scripts) send no Origin and are unaffected.
- **Request bodies are capped at 2 MiB** (413 above that) and a malformed body
  gets a 400 without running the route. A route that raises returns a clean
  `{"ok": false, ...}` with HTTP 200 instead of dropping the connection.
- **`/api/web/fetch` only reads public pages**: http/https on the default port
  only, no credentials in the URL, local host names refused, private/loopback/
  link-local literals refused, the hostname is resolved and every answer must
  be public, and redirects are followed manually (max 5) with the same checks
  on every hop. At most 1 MiB is read per page.
- No secrets are logged; `bridge-audit.log` records route, result and a short
  human-readable detail only.
- Use provider **test/sandbox** keys first. You own the keys and the charges.

## Tests

```bash
cd app/bridge
python3 -m unittest discover -p "test_*.py" -v
```

`test_search.py`, `test_web.py`, `test_idempotency.py`, `test_security.py`,
`test_payments.py`, `test_connectors.py` and `test_http.py` run offline with the
standard library only (no sockets are opened, no subprocess is started).
`test_http.py` exercises `/health`, unknown routes, the shared token check,
capability forwarding and idempotent replay through the real handler. `test_payments.py` covers invoice/receipt/crypto/trading/card
validation: amounts must be finite and positive, quantities bounded, currency
codes sanitised, HTML output escaped, and every provider call stopped before
any network request when an input or key is missing.

Payments and trading rules:

- Amounts, prices and tax rates must be finite numbers; negatives, NaN and
  Infinity are refused before any provider is contacted.
- Invoice lines: `quantity` 1…1,000,000, `unit_price` ≥ 0; `currency` is
  sanitised to a three-letter code (USD when invalid); `side` is `buy`/`sell`;
  `symbol` is `[A-Za-z0-9._/-]{1,20}`.
- Records write JSON + HTML always; PDF is added when the optional `fpdf`
  package is installed (a missing PDF library never fails an invoice/receipt).
- HTML copies (invoice, receipt, Web3 request) are fully escaped.

Connector rules (`connectors.py`):

- A connector `action` must be a lower-case word from an allowlist:
  read actions `status, list, get, quote, balance, history, search, fetch`
  (no confirmation), and mutating actions `order, cancel, send, submit,
  dispute, refund, create, update, post, message, publish, transfer` — these
  require `confirm: true` for that specific call (gate `connectorConfirm`).
- `payload` must be a JSON object/array of at most 64,000 bytes.
- Wallet/DEX entries (metamask, walletconnect, phantom, uniswap, pancakeswap)
  are never reported as configured and never called: keys stay in your wallet.
- `status()` returns only key **names** that are still missing; values are
  never echoed.

Browser tools: `eval` and `execute` run script inside pages and therefore need
`confirm: true` on that call (gate `browserEvalConfirm`). The other allowlisted
tools (`navigate, snapshot, extract, click, fill, screenshot, scroll, wait_for,
tabs, press, hover`) are not additionally gated.
