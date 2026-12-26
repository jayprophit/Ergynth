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
- No secrets are logged; `bridge-audit.log` records route, result and a short
  human-readable detail only.
- Use provider **test/sandbox** keys first. You own the keys and the charges.
