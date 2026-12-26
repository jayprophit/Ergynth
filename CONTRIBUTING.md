# Contributing

Thanks for wanting to help. The project is a static Vite app (`app/`) plus an
optional Python bridge (`app/bridge/`).

## Setup

```bash
cd app && npm ci && npm run dev      # app on http://localhost:5173
npm test                              # vitest (unit + DOM integration)
npm run build && npm run check:bundle # production build + gzip budget
npm run audit:lighthouse              # Lighthouse CI (needs Chrome)
cd bridge && python3 -m unittest discover -p "test_*.py" -v
```

Node 22.22+ is required (`jsdom@31` / `vitest@5` refuse older Node).

## Rules

- Keep the product free and local-first: no feature may require a paid key, a
  hosted account, or a server. A missing key is `configured: false`, never a lock.
- No secrets in the repo, the page, or localStorage. Bridge secrets live in
  environment variables only (`app/bridge/.env.example` is a template).
- Any irreversible action stays behind an explicit `confirm: true` for that call.
- New bridge routes: add them to `ROUTES`, document them in
  `app/bridge/README.md`, and cover them with an offline test (no sockets).
- New UI behaviour: add or extend a test under `app/tests/`. `tests/studio-flow.test.js`
  shows how to drive the real DOM (jsdom) instead of only pure exports.
- Deployments: `main` is published by `.github/workflows/pages.yml`; CI
  (`ci.yml`, `quality.yml`, `e2e.yml`) must stay green.
- Accessibility: muted text is `#767676` or darker (4.5:1 on white); icon-only
  buttons need `aria-label`; interactive targets are at least 24 px.

## Commit messages

Imperative subject, explain the *why* in the body. One concern per commit.

## Licence

By contributing you agree your work is released under the **MIT** licence in
`LICENSE`. Fonts are SIL OFL 1.1 (see `docs/THIRD-PARTY-NOTICES.md`).
The licensing register is `LICENSING.md`.
