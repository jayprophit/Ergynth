# Gap analysis — Polsia Free v1 vs mass-adopted products

_Date: 2026-12-26 · Basis: the code in this repository (app/ + app/bridge/), the CI results, the deployed site, and the public product surfaces of the comparison set._

Comparison set (mass-adopted, same job-to-be-done):

| Group | Products | What "mass adopted" looks like there |
|---|---|---|
| The original | **polsia.com** | Real accounts, real AI employees that execute tasks, provisioned company websites, credits, subscriptions |
| AI agent / automation platforms | **Lindy, Relay.app, Zapier AI, n8n, Dify, CrewAI, Relevance AI** | Real model calls + real tools (Gmail, Slack, Notion, HubSpot, 1000s of apps), durable runs, queues, retries, human approvals, hosted or self-hosted server |
| AI app / website builders | **Lovable, Bolt.new, Base44, Replit Agent, v0** | Prompt → real running app, hosted preview/domain, deploy, database, auth, billing |
| Consumer AI agents | **Manus, ChatGPT agent/Operator, Claude Code / Codex agents, Devin** | Sandboxed computer/browser/code execution, streaming UX, artefacts you can open, share, export |
| No-code site platforms | **Framer, Webflow, Wix** | Hosting, CDN, custom domains, CMS, forms, analytics, SEO tooling |

---

## 1. What this project actually is today

A **finished static product shell + a local optional bridge + a very complete simulation layer**, not yet an AI product.

What exists and works (verified by CI on every push):

- **Site**: Vite multi-page app, 18 public routes + 24 dashboard surfaces + studio workspace. Deployed on GitHub Pages under `/Polsia-free-v1-unlimited/` (base-path aware: `PFV1_BASE`, `app/src/base.js`). Lighthouse (built site, mobile): perf ≈ 88–90, a11y ≈ 95, best-practices ≈ 98, **SEO 100** (after meta descriptions on all 42 pages).
- **"Team" simulation** (`app/src/studio.js` ≈ 5 200 lines): 29 roles, automatic role matching (`matchTask`), 10-language message bus, 13-phase REA loop, skills/hooks/subagents/workflows/agent-teams registries, auto-memory, doctor, byte-sweep ledger, human gates, reports. **All deterministic and local** — no model is called.
- **Reference registries** (data + UI): engines (13), capabilities (24, all cost 0), free-service substitutes, social connections, treasury (paper trading backtest), finance, fintech, contracts, governance, security, connectors, data-ownership, competitive-intel, contract-intel, cloud fabric, marketplaces, operations, models, ai-human, rea-targets.
- **Bridge** (`app/bridge/`, Python stdlib, 60 offline tests): localhost HTTP with origin allowlist, 2 MiB body cap, SSRF-safe page reader, local FTS5/BM25 search, SMTP email, Stripe/PayPal/crypto/invoice/receipt with `confirm: true` gates, paper/live trading, connectors, browser CLI/Playwright actions, media (STT/TTS/image/video), OAuth refresh, webhook, idempotency store, audit log.
- **Tests & gates**: 8 vitest suites, 60 bridge unit tests, bundle budget (gzip), Lighthouse CI (error thresholds), Playwright E2E against the deployed site (6 journeys), CI on GitHub Actions (Node 24 / Python 3.12).

So: **the product surface is broad; the engine behind it is a simulation; the operational backbone (accounts, backend, real AI, hosting of outputs) does not exist.**

---

## 2. The gap list — what they have, what this does not

Severity: 🔴 blocker for mass adoption · 🟠 important · 🟡 polish/scale.

### A. The core promise: real AI execution

| # | They have | This has | Gap |
|---|---|---|---|
| A1 | Real LLM calls (OpenAI/Anthropic/Gemini/open-weights) with keys, streaming, retries, cost limits | Engine names (`opencode`, `codex`, `ollama`…) as labels; `callCapability` returns canned strings | 🔴 No model provider layer at all — no API client, no streaming, no token accounting, no key input UI, no provider fallback |
| A2 | Real tool execution (shell, files, HTTP, browser, code interpreter) in a sandbox | "tools" are registry entries; bridge can run a local browser CLI / ffmpeg / TTS if *you* install them | 🔴 No sandbox, no code runner, no artefact persistence |
| A3 | Durable agent runs (queue, workers, checkpoint, resume after crash) | `setTimeout` chains in the browser tab; closing the tab stops the "team" | 🔴 Auto mode, loops and phases do not survive a refresh |
| A4 | Retrieval-augmented memory (embeddings, vector store) | `AUTO_MEMORY` is a capped array in localStorage; graphify/knowledge.db is static and never queried by the app | 🔴 No runtime retrieval |
| A5 | Real parallel orchestration (planner → workers → verifier, with budgets) | `matchTask` + scripted handoffs; phases are timeline data | 🔴 Orchestration is theatre, not execution |

### B. Identity, data and multi-user

| # | They have | This has | Gap |
|---|---|---|---|
| B1 | Accounts: email/OAuth sign-in that actually authenticates | "Continue with Google/GitHub/…" buttons just set `localStorage.pfv1_provider` and route to `/studio/` | 🔴 Auth is a mock |
| B2 | Server-side workspace with database (per-user, per-org, RBAC) | One JSON blob in `localStorage` (≈5 MB quota, device-local) | 🔴 No backend persistence, no sync, no sharing, no roles |
| B3 | Team/workspace collaboration (invite, comment, presence) | Single-browser only | 🔴 No realtime (SSE/WebSocket) or multi-device state |
| B4 | Data export/delete (GDPR/CCPA), backup, version history | No export of workspace, no delete-my-data flow | 🟠 Legal + trust |
| B5 | Migration-safe schema | One unversioned state object; no migrations | 🟠 |

### C. Integrations & distribution

| # | They have | This has | Gap |
|---|---|---|---|
| C1 | 100s–1000s of real app connectors with OAuth | `connectors.py` forwards to env-configured URLs for 18 named services (no OAuth dance, no catalog) | 🔴 |
| C2 | Inbound webhooks with signature verification, polling triggers | Outbound webhook only; no inbound route, no signatures | 🔴 No event-driven automation |
| C3 | Publish artefacts: real deployed sites, documents, posts | Generated "sites" and "companies" are state only; nothing is hosted or posted | 🔴 Dashboard promises (`your-company.polsia.io`, CONNECT X/Instagram…) have no real path |
| C4 | API keys / public API / MCP server for external agents | `PROTOCOLS`, `MCP_SERVERS` are registries; no MCP endpoint, no API | 🟠 |
| C5 | Native mobile app / PWA | Responsive site, no manifest, no service worker, not installable/offline | 🟠 |

### D. Payments, billing, abuse control

| # | They have | This has | Gap |
|---|---|---|---|
| D1 | Real subscriptions, entitlements, metering, webhooks (Stripe billing portal, dunning, tax) | Bridge can *create* Stripe/PayPal checkouts and invoices; no webhook receiving, no subscription state, no entitlement logic | 🟠 (fine for "free forever", needed the day you charge) |
| D2 | Fraud / abuse / rate limiting at the edge | Localhost bridge only; Pages has no edge functions | 🟠 |
| D3 | Pricing page, plan comparison, trial logic | "NO SUBSCRIPTION · NO CREDITS" only | 🟡 |

### E. Security, privacy, legal

| # | They have | This has | Gap |
|---|---|---|---|
| E1 | **Open-source licence** | **No LICENSE file** — legally "all rights reserved" | 🔴 for adoption/contribution |
| E2 | Fonts and copy you are allowed to ship | Commercial typefaces (PP Editorial New/Old, Suisse Mono) and text/design adapted from polsia.com; name "Polsia" | 🔴 licence + trademark risk for a public launch; needs own fonts (or licences) and re-brand/clearance |
| E3 | Security headers (CSP, HSTS, X-Frame-Options, Permissions-Policy) | None (GitHub Pages cannot set headers; needs meta CSP and/or a proxy/host) | 🟠 |
| E4 | Real privacy compliance (consent wired to actual analytics, DPA, rights process, cookie inventory) | Consent banner stores a flag; no analytics exist; policy text copied from the original | 🟠 |
| E5 | Secret handling, least privilege, audit | Bridge uses env vars + optional token; no secret manager; audit log is local file | 🟡 (by design local-first) |
| E6 | Threat model + pen-test for multi-tenant | Only localhost single-user model | 🟠 once hosted |

### F. Quality engineering

| # | They have | This has | Gap |
|---|---|---|---|
| F1 | Tests that exercise the app end-to-end in the product | Vitest covers **pure exports** only; the `nextRunAt()` crash (every first "Go") survived 8 suites because `initStudio` DOM paths were untested | 🟠 Add jsdom integration tests calling `initStudio`; keep Playwright E2E |
| F2 | Types, lint, format gates | Plain JS, no TypeScript, no ESLint/Prettier, no `npm run lint` | 🟠 |
| F3 | Coverage reporting | No coverage, no thresholds | 🟡 |
| F4 | Accessibility beyond Lighthouse | 95 a11y; no axe/Pa11y CI, no keyboard-only E2E, no screen-reader pass | 🟡 |
| F5 | Visual regression | None | 🟡 |
| F6 | Load/soak, contract tests for bridge over HTTP | Bridge tested in-process only; no HTTP-level tests, no `main()` start test | 🟡 |
| F7 | Changelog/releases/versioning | Static `changelog/` page; no GitHub Releases, tags, semver | 🟡 |

### G. Performance & architecture

| # | They have | This has | Gap |
|---|---|---|---|
| G1 | Route-level code splitting; tiny first-load JS | `main.js` imports ~25 modules on **every** page (login included); studio/chat behave like one app: 117 KB + 173 KB raw (43 + 58 KB gz) always shipped | 🟠 LCP 3.4–3.8 s mobile, TBT ≤ 170 ms |
| G2 | Optimised fonts, preload, subsetting | Six full `.otf` webfonts (~0.5 MB) | 🟠 Convert to woff2 + subset + preload |
| G3 | SSR/SSG or prerender for marketing pages | Client-rendered; HTML is thin until JS runs | 🟡 SEO already 100, but LCP suffers |
| G4 | Sensible module structure | `studio.js` ≈ 210 KB monolithic; `gaps.js` ≈ 49 KB; global `state` | 🟠 Hard to maintain/extend safely |
| G5 | Instrumentation (errors, RUM) | None | 🟠 |
| G6 | Clean repo for contributors | 465 MB snapshot: `node_modules/`, `investigation.cany/`, `checks/`, `capture/`, `.hive/knowledge.db` (51.7 MB ×2), build logs at root | 🟠 Clone is ~200 MB+; move evidence out / git-lfs, or a clean branch |
| G7 | CI concurrency & caching tuned | Each push runs 5 workflows, sequential jobs, no path filters | 🟡 |

### H. Product, growth, content

| # | They have | This has | Gap |
|---|---|---|---|
| H1 | Onboarding that gets a new user to first value in <2 min | Studio is deep but assumes the persona; no guided tour, no sample task presets wired to a real engine | 🟠 |
| H2 | Sitemap, robots.txt, canonical, Open Graph/Twitter cards, OG image, structured data | Meta description only | 🟠 SEO/search/social sharing incomplete |
| H3 | Analytics (consent-gated), funnel, KPIs | None | 🟠 can't measure adoption |
| H4 | Docs site, API reference, tutorials, video | `help/`, `faq/`, `docs-data.js` static | 🟡 |
| H5 | Community (Discord/forum/issues), contribution guide, CoC, security policy | Issues enabled; no CONTRIBUTING, CODE_OF_CONDUCT, SECURITY.md, templates | 🟠 |
| H6 | Trust surface: status page, SLA, security page, testimonials, case studies | None | 🟡 |
| H7 | Internationalisation | English only | 🟡 |
| H8 | Support flow | `mailto:support@polsia.com` (someone else's domain) | 🟠 your own address |

### I. What the original polsia.com has that this rebuild structurally cannot do yet

1. Real AI employees doing work and reporting (not simulated).
2. Provisioning an actual company: real site hosted at a real URL, real domain, real email.
3. Real billing (credits → subscriptions) and metering.
4. Real integrations per company (ads, social, email).
5. Accounts with data persisted server-side.
6. Human operations behind it (support, onboarding).

---

## 3. Priorities — the shortest path from "impressive shell" to "real product"

### P0 — without these it is not a real product
1. **LICENSE** (MIT/Apache-2.0 or AGPL) + your own fonts (open substitutes: e.g. Instrument Serif / Newsreader + JetBrains Mono or IBM Plex Mono) + remove/rewrite copied copy; decide the name/trademark.
2. **One real AI path end-to-end**: provider layer (user-supplied key, BYOK, open-weights via Ollama/llama.cpp), streaming chat in `/studio/`, and make **one** workflow (e.g. task → plan → research → draft → review) actually run on the model, with the existing simulation as the fallback when no key is present. Keep "free, local, no key" honest.
3. **Persistence**: IndexedDB (or OPFS) with schema version + export/import, so data survives and is portable; optionally sync via user's own backend later.
4. **Make auth honest**: either implement real OAuth (Supabase/Appwrite/Auth.js free tiers) or clearly label the sign-in as local/demo (it currently looks like real OAuth and is not).
5. **Real backend option for tool execution** (small server or serverless functions) so "the team does work" can call tools, not just describe them.

### P1 — what mass adoption expects next
6. 6–10 real connectors with OAuth (Gmail/Calendar, GitHub, Slack, Notion, Stripe, webhook-in) via free OAuth brokers; inbound webhooks + polling triggers; scheduled runs server-side.
7. Publish path: exportable artefacts and one-click deploy (GitHub Pages/Vercel/Netlify free) of what the team produces.
8. Type/lint/format/Axe/coverage gates; jsdom integration tests; route-level code splitting; woff2 fonts + preload (target LCP < 2.5 s mobile, perf ≥ 95).
9. Sitemap/robots/canonical/OG cards; consent-gated analytics (Plausible/Umami/GA4), error tracking (Sentry free).
10. Repo hygiene: move evidence (`checks/`, `capture/`, `investigation.cany/`, `attachments/`, logs) out of the product repo or to a release artifact/LFS; keep `main` shippable; add CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, issue templates; use your own support domain.
11. PWA (manifest + service worker + offline shell).

### P2 — scale and polish
12. Billing (Stripe subscriptions + webhooks + entitlements) and metering, only if you charge.
13. Community/docs site, tutorials, video demo; status page; security page.
14. i18n (at least ES/FR/DE + RTL readiness), a11y to 100 with axe CI.
15. Multi-tenant security review, CSP, rate limits.
16. Deeper benchmarks: the existing Lighthouse benchmark vs peers (polsia.com, base44.com, bolt.new) run weekly, publish it.

---

## 4. Scoreboard (honest, out of 10) — where the project stands vs a shipped mass-market product

| Dimension | This repo | Mass-adopted comparable |
|---|---|---|
| Product surface / breadth of screens | 9 | 8 |
| Design craft (static site) | 8 | 8–9 |
| Real AI capability | 0.5 | 9 |
| Real automation (runs, tools, triggers) | 1 | 9 |
| Accounts, persistence, multi-user | 0.5 | 9 |
| Integrations | 1 | 9 |
| Payments/subscription backbone | 2 (checkout only) | 9 |
| Security & legal readiness to launch | 3 | 8–9 |
| Engineering quality gates (CI, tests, perf, audits) | 8 | 8–9 |
| Documentation for users | 6 | 8 |
| Docs for contributors / open-source readiness | 2 | 8 |
| Deployability as-is | 9 (static host, 1 click) | 9 |

**One-line verdict:** the front-end and the operating discipline are at a good standard; the product's *engine* (real AI, real execution, real persistence, real integrations) is the missing 60 %, and licensing/branding must be settled before any public push.
