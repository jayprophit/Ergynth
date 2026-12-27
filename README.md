# Ergynth — Polsia Free v1 (legacy name)

> Product identity: **Ergynth** (Ergon + Synthesis). Retired names: Polsia (legacy) and Engynth (brief interim). See `docs/IDENTITY.md`. Continuation state: `docs/CONTINUATION.md`.

# Repository: `jayprophit/Ergynth` (legacy name: Polsia Free v1)

A free, local-first rebuild of the Polsia AI workspace: a static multi-page web
app (`app/`) with an optional local Python bridge (`app/bridge/`) for the things
a static page cannot safely hold (SMTP, payment provider keys, OAuth refresh).
No paid service is required to run it, and no feature is gated behind a key or
a payment — a missing key just means `configured: false` with a clear message.

The repo is a full snapshot of the working folder, including the agent
scaffolding and evidence that was produced while building it (see *Folders*
below). The code that ships is `app/`.

## Licence, fonts and notices

- Code: **MIT** (`LICENSE`; SPDX `MIT`), retained per the licensing remediation
  register (`LICENSING.md`, `docs/POLSIA-REMEDIATION.md`); AGPL-3.0-only remains a
  later option.
- Web fonts: **SIL OFL 1.1** — Instrument Serif, Newsreader, JetBrains Mono ship
  in `app/public/fonts/*.woff2` (declared under the historic CSS names
  "Editorial New/Old", "Suisse Mono"). The previous commercial `.otf` files
  (PP Editorial, Suisse Mono) are no longer distributed. See
  `docs/THIRD-PARTY-NOTICES.md`.
- Security policy: `SECURITY.md` · contributing: `CONTRIBUTING.md` · conduct:
  `CODE_OF_CONDUCT.md` · gap analysis vs mass-adopted peers:
  `docs/GAPS-VS-MASS-MARKET.md`.
- The sign-in screen is labelled as a **local demo**: no account is created.

## Live site

Published by `.github/workflows/pages.yml` (GitHub Pages, Source: GitHub Actions)
on every push to `main`:

**https://jayprophit.github.io/Ergynth/**

The workflow builds `app/` (`npm ci && npm run build`), smoke-checks that the
expected pages exist in `dist/`, and deploys the artifact. No branch is used for
publishing — `gh-pages` is not needed.

## Quick start (the app)

```bash
cd app
npm install
npm run dev        # local dev server (vite)
npm run build      # gen routes → snapshot dist → vite build  → app/dist
npm test           # vitest (jsdom) — 8 suites
```

- Requires Node 22.22+ (CI uses Node 24): `jsdom@31` and `vitest@5` refuse to
  run on older Node — on Node 20 the test workers crash in `undici` before any
  test runs. `vite`, `vitest`, `jsdom` are the only dev dependencies.
- `npm run build` regenerates one `dashboard/<slug>/index.html` per surface in
  `src/dash-data.js`, snapshots the previous `dist/` to `dist.previous/`, then
  builds the site into `dist/`. `dist/` is committed as the last built output.

## Optional local bridge (Python, standard library only)

```bash
cd app/bridge
cp .env.example .env     # fill only what you need, then export those variables
python3 server.py        # http://127.0.0.1:8787  (GET /health)
python3 -m unittest discover -p "test_*.py" -v   # 25 offline tests
```

Routes are allowlisted (see `app/bridge/README.md`), bind to `127.0.0.1` by
default, require `confirm: true` for every real payment, check the browser
`Origin` (foreign websites get 403), cap request bodies, and the page reader
only fetches public URLs (DNS answers and every redirect hop are validated).
Optional third-party modules are imported lazily: `fpdf` (PDF invoices),
`Pillow` (image card), `edge-tts` (speech), `faster-whisper` (transcription),
`playwright` (browser actions), plus `ffmpeg` on PATH for slideshow video.

## Folders

| Path | What it is |
|---|---|
| `app/` | The product: Vite multi-page app (`src/`, HTML routes, `public/`), `bridge/`, `tests/`, `scripts/`, `dist/`, `dist.previous/`, `node_modules/` |
| `app/src/` | The engine and UI modules — `studio.js` (roles, task matching, team loop), `dashhome.js`/`dashboard.js`, `gaps.js`, `chat.js`, `actions.js` (event bus), `registries.js`, `dash-data.js`, `nav.js`, `docs.js`, `onboarding.js`, plus the reference registries (finance, treasury, governance, security, connectors, …) |
| `app/bridge/` | Optional local bridge: `server.py`, `payments.py`, `connectors.py`, `client.js`, its tests and `.env.example` |
| `AGENTS.md` | Instructions for AI coding agents working here (graphify rules) |
| `graphify-out/` | Knowledge graph of the codebase (`graph.json`, `graph.html`, `GRAPH_REPORT.md`, `manifest.json`, cache/) — rebuilt by `graphify update .` |
| `reference/` | `TEAM-BRIEF.md` (the feature brief the studio was built from) and `CLAUDE-CODE-DEEP-DIVE.md` |
| `investigation.cany/` | Agent investigation evidence (journal, evidence, annotations) — large, reference only |
| `checks/`, `capture/` | Screenshot/capture rounds used to compare the rebuild against the original site |
| `.opencode/`, `inbox/` | graphify skill/plugin and working notes |
| `.hive/` | `knowledge.json` + `knowledge.db` (SQLite index of the knowledge graph — 51.7 MB, also copied at the root) |
| `attachments/`, `craft.json`, `feed.json`, `build-activity.log`, `.hive/knowledge.db` (root) | Working artefacts from the build; not needed to run the app |

> The evidence/working folders add up to several hundred MB and `node_modules/`
> is committed so the snapshot runs as-is. They can be removed from the repo
> without touching `app/` — see `.gitignore` for what a fresh checkout would
> normally exclude.

## Quality gates (free, open-source, run on GitHub Actions)

Two workflows run on every push/PR beside `ci.yml`:

| Workflow | What it proves |
|---|---|
| `ci.yml` | `npm ci`, `npm test` (vitest, 8 suites), `npm run build`, and the Python bridge suite (60 tests) |
| `quality.yml` → **bundle budget** | gzip sizes of `app/dist` stay inside `BUDGETS_KB` in `app/scripts/check-bundle.mjs` (JS total ≤ 300 KB, single JS ≤ 120 KB, CSS ≤ 60 KB, HTML ≤ 160 KB; today ≈ 164 KB JS gzip) |
| `quality.yml` → **lighthouse** | Lighthouse CI (open source) audits 6 built pages on the mobile preset — performance, accessibility, best-practices, SEO — writes the score table to the run summary and uploads the HTML reports as an artifact |

Run them locally with Node 22+:

```bash
cd app
npm run build
npm run check:bundle          # prints the budget table, exits 1 when over
npm run audit:lighthouse      # needs Chrome; writes .lighthouseci/ + reports
node scripts/lighthouse-summary.mjs
```

Baseline measured on the runner (mobile preset, 6 pages): performance **88**,
accessibility **95**, best-practices **98**, SEO **92** on average (worst single
page: 83 / 92 / 96 / 90). `app/lighthouserc.json` fails the build (**error**)
below 75 / 85 / 85 / 85 — a deliberate margin under the baseline so a real
regression stops the pipeline while normal variance does not.

## Backend (POL-WP-004/005/006 — self-hostable, standard library only)

`server/` is a small, versioned JSON API with SQLite persistence, PBKDF2
password hashing, server-side sessions and tenant isolation. No third-party
packages are needed to run or test it:

```bash
python3 -m server.run                       # http://127.0.0.1:8788  (POLSIA_DB=./polsia.db)
python3 -m unittest discover -s server/tests -p "test_*.py" -v   # 106 offline tests
```

Routes (`/api/v1`): `GET /health`, `POST /auth/register`, `POST /auth/login`,
`POST /auth/logout`, `GET /me`, `GET|POST /companies`, `GET|POST /tasks`.
Every query is scoped to the caller's tenant; another tenant's row is a 404.
Migrations live in `server/migrations/*.sql` and are applied idempotently by
`server.db.migrate()` (SQLite by default; a PostgreSQL adapter hook exists and
awaits a driver).

Hardened per review findings POL-F001..F015: one SQLite connection per request
(WAL + busy timeout), sessions stored as SHA-256 digests with rotation/expiry/
cleanup, PBKDF2 600k with rehash-on-login, auth rate limiting (429), strict
input types, pagination, owner/admin write roles, atomic migrations with
checksums, `Content-Length` validation, socket timeouts and bounded
concurrency in the HTTP transport (503 when saturated).

### Account page — real backend slice (POL-F012)

`/account/` (built from `app/account/index.html` + `app/src/account.js`) is the
reference frontend integration: register, sign in/out, create and list
companies and tasks against `/api/v1`, with loading/error states, the session
token kept in `sessionStorage` only, and a clearly labelled offline
*"demonstration mode"* when the API is unreachable (nothing is faked).

- Same origin: build with `VITE_API_BASE=/api/v1` behind a reverse proxy.
- Cross origin (CI test): build with `VITE_API_BASE=http://127.0.0.1:8788/api/v1`
  and run the backend with `POLSIA_ALLOWED_ORIGIN=http://127.0.0.1:4173`.
- `e2e-backend.yml` starts `python3 -m server.run` + `vite preview` and runs
  `app/e2e/backend-flow.spec.js` (register → company → task → reload keeps the
  session → logout → login, plus a wrong-password error check).

### Durable jobs, provider adapters and webhooks (POL-WP-010/011/014a)

- `server/jobs.py` + migration `002_jobs_webhooks.sql`: durable, tenant-scoped
  job queue — atomic lease with **fencing token**, lease expiry/crash
  recovery, heartbeat, retry with backoff, dead-letter, cancel, event trail.
  `POST /api/v1/tasks` also enqueues a `task.execute` job and returns `job_id`;
  routes: `GET|POST /api/v1/jobs`, `GET /api/v1/jobs/{id}`,
  `GET /api/v1/jobs/{id}/events`, `POST /api/v1/jobs/{id}/cancel`.
- `server/providers.py`: provider-independent adapters (OpenAI-compatible,
  Ollama, Anthropic) with request/response/SSE parsing, `MockProvider`
  (default, zero network/spend), SSRF guard on provider URLs, key redaction.
- `server/webhooks.py`: inbound webhook verification — HMAC-SHA256 over the
  raw body + timestamp, constant-time compare, ±300 s window, replay table.

```bash
python3 -m unittest discover -s server/tests -p "test_*.py" -v   # 106 offline tests
```

### Worker runtime (POL-WP-011b)

```bash
POLSIA_DB=./polsia.db python3 -m server.worker --once     # one job then exit
POLSIA_DB=./polsia.db python3 -m server.worker            # continuous until SIGINT
```

The worker leases jobs atomically (tenant id comes from the lease), runs the
configured provider (`POLSIA_PROVIDER=mock` by default — results carry
`provenance: {kind: "mock", simulated: true}`; set `POLSIA_REQUIRE_REAL_PROVIDER=1`
to refuse mock inference), honours cancellation and always records the
provenance in the job result. Live provider calls need
`POLSIA_LIVE_INFERENCE=1` **and** credentials — nothing calls a paid API by
default.

### Finance ledger (POL-WP-040) and worker hardening

- `server/finance.py` + migration `004`: real double-entry ledger — accounts,
  balanced journal entries in integer cents, trial balance. API:
  `GET|POST /api/v1/accounts`, `POST /api/v1/journal`,
  `GET /api/v1/trial-balance` (owner/admin only), plus `GET /api/v1/workers`
  (persistent worker registry).
- Worker: active **lease heartbeat** during execution (own connection),
  lease-loss/cancel signal into provider transport, streaming generator
  summaries (no memory growth), persistent `workers` registry.
- Provider transport: DNS-validated **pinned** connections, redirects refused,
  absolute deadlines, incremental `execute_stream`, zero-spend gate
  (`POLSIA_ALLOW_PAID=1` + `POLSIA_MAX_SPEND_USD>0` required for external
  providers), token budgets settled on every outcome (input tokens counted).

### Multi-model providers and router (POL-WP-010)

`server/providers.py` has a `CATALOG` of provider kinds — `openai`, `anthropic`,
`gemini` (native generateContent adapter), `deepseek`, `xai`, `mistral`,
`openrouter`, `groq`, `huggingface`, `ollama`, `llamacpp`, `bitnet`, `genesis`
(endpoint via `POLSIA_PROVIDER_URL`) — all OpenAI-compatible except where noted.
`build_provider(kind, model, key)` instantiates one. `server/router.py` is the
provider-independent selector: modes `genesis`, `third_party`, `hybrid`,
`hive`, `auto`, `fallback`, `free_first`, `byok`, `offline`, `consensus`;
`route(mode, available)` returns the ordered chain (free/local first) and
`run_chain(chain, call)` falls back on failure.  Tests cover routing modes,
fallback, the catalogue and the Gemini wire format.

Requirements are tracked in `requirements/registry.json` (102 registered
requirements incl. the POL-F findings and the 30 industrial pillars P01–P30);
the generated board and metrics are `docs/REQUIREMENTS.md`; dated snapshots
live in `docs/requirements-history/`. Removed evidence and the history-rewrite plan:
`docs/PRESERVATION.md`.

## Tests and CI

- JS: `cd app && npm test` (vitest + jsdom). Covers roles/engines, the ten
  inter-agent languages, automatic task matching (no member picker), the free
  capability defaults, the dashboard action registry, contract intel, treasury
  backtest, REA targets, governance and the human-fabric/team loop.
- Python: `cd app/bridge && python3 -m unittest discover -p "test_*.py" -v`.
  Offline, stdlib only, no sockets. Includes `test_security.py` for the origin
  allowlist, CORS behaviour, body limits, error containment and page-reader URL
  validation.
- `.github/workflows/ci.yml` runs both on every push and pull request;
  `quality.yml` runs the bundle budget + Lighthouse (error thresholds, audits
  listed when points are lost); `pages.yml` deploys `app/dist` to GitHub Pages;
  `e2e.yml` runs Playwright against the deployed site after Pages finishes;
  `benchmark.yml` weekly compares our site with polsia.com / base44.com / bolt.new.
- `app/tests/studio-flow.test.js` loads the real `studio/index.html` into jsdom
  and drives the task form end to end (the class of bug the pure-export tests
  missed). `app/bridge/test_http.py` covers `/health`, 404s, the shared token,
  capability forwarding and idempotent replay at the handler level.
- SEO: `app/public/robots.txt`, `app/public/sitemap.xml`, canonical + Open
  Graph/Twitter tags on every page (base URL is the GitHub Pages address — update
  when a custom domain or new name is set).

## Conventions

- No secrets in the repo or the browser. Keys live only in environment
  variables of the bridge process; `.env.example` is a template with
  placeholders.
- The app works fully in local/test mode without the bridge.
- Every real payment / irreversible action requires `confirm: true` on that
  specific call.
- Content Security: the static app has no cookies-based tracking; the consent
  banner writes only to `localStorage` (`pfv1_consent`).
- Commit messages: imperative subject line, explain the *why* in the body.


## Current state (2026-12-27) — revision-bound

- Working identity: **Ergynth** (Polsia is the legacy alias; no repository/ID rename yet) — `docs/IDENTITY.md`.
- Resumable state: `docs/CONTINUATION.md`.
- Backend: Python 3 standard library only (`server/`), SQLite via `sqlite3`, schema v8, **195** unit/integration tests (`python3 -m unittest discover -s server/tests -p "test_*.py"`).
- Frontend: static app + `/account/` page; build artifacts are generated by CI and are **not** committed to `main` (no `node_modules/`, `dist/` or `evidence/` in the tree).
- Providers: multi-model catalogue (13 kinds) with `MockProvider` default; live external inference is **disabled** unless `POLSIA_ALLOW_PAID=1`, `POLSIA_MAX_SPEND_USD>0` and an explicit positive `POLSIA_PRICE_PER_1K_USD` are set, with `POLSIA_LIVE_INFERENCE=1`. Local/mock inference is free.
- Review-2 fixes POL-F104–F109 landed (local models unpriced, external calls require a tenant reservation, non-finite limits rejected, empty consensus never agrees, per-currency trial balance, clean continuation). Ecosystem contract adapters (POL-F102) added as contract-tested fixtures (`server/integration.py`); live binding outstanding., frontend/backend integrations, CRM/commerce/inventory/procurement/workforce/planning engines, webhook receive route + encrypted secrets, pillar decomposition P01–P30, original Ergynth brand/design (POL-LIC-010 in progress).


## Registered roadmap (Harness v2 + proactive platform)
- Universal access engine work packages `POL-WP-067…081`: tool execution, browser automation, pagination/extraction, computer-use, terminal/code, filesystem/docs, GitHub/SWE, MCP/plugins, cloud/VM, remote desktop/cross-device, credential vault, permission profiles, research, memory/recovery, integration qualification.
- Proactive operations `POL-WP-082…101`: messaging gateway, business context graph, proactive intelligence, briefings, scheduling, inbox, CRM, resource allocation, invoicing/treasury/procurement, portals/contracts, voice, reputation/marketing, workflow designer, connector marketplace, research/crawling, governance/portability, industry templates, billing, forecasting, app builder.
- All are registered as **NOT_STARTED**; current implementation covers profiles, planner, decomposition, durable jobs/worker, multi-model providers/router, finance ledger and webhooks verification.
