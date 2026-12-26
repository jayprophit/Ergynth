# Third-party notices

This project's own code is licensed **MIT** (see `LICENSE`, `LICENSING.md`).
Third-party components keep their own licences.

## Web fonts — SIL Open Font License 1.1

The application ships open-licensed fonts in `app/public/fonts/`. They are
declared under the historical CSS family names used by the stylesheet
("Editorial New", "Editorial Old", "Suisse Mono"); the files behind those
names are:

| CSS family | Font file | Upstream font | Licence | Source |
|---|---|---|---|---|
| Editorial New | `editorial-new-400.woff2`, `editorial-new-700.woff2`, `editorial-new-400-italic.woff2` | Instrument Serif (Regular, Italic) | SIL OFL 1.1 | https://fonts.google.com/specimen/Instrument+Serif |
| Editorial Old | `editorial-old-400.woff2` | Newsreader (Regular) | SIL OFL 1.1 | https://fonts.google.com/specimen/Newsreader |
| Suisse Mono | `suisse-mono-400.woff2`, `suisse-mono-700.woff2` | JetBrains Mono (Regular, Bold) | SIL OFL 1.1 | https://www.jetbrains.com/lp/mono/ |

Full upstream licence texts with copyright notices ship in
`app/public/fonts/licenses/` (`InstrumentSerif-OFL.txt`, `Newsreader-OFL.txt`,
`JetBrainsMono-OFL.txt`). The earlier `.otf` files (PP Editorial New/Old,
Suisse Mono) were commercial typefaces and have been removed from `public/fonts`. The OFL requires that the
fonts not be sold on their own and that this notice is kept with them.

## Build and test tools (devDependencies, not shipped)

| Package | Licence |
|---|---|
| vite | MIT |
| vitest | MIT |
| jsdom | MIT |
| @playwright/test (installed on demand in CI) | Apache-2.0 |

## The original site

This repository is an independent free rebuild. Copy, layout and brand
questions relative to the original product are tracked in
`docs/GAPS-VS-MASS-MARKET.md` (§ licence & branding) — resolve them before a
public launch under any name.
