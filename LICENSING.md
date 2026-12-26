# Licensing and provenance — release gate

Status: OPEN — not a blanket grant of rights or a legal clearance.

No root software license was found on main during the 2026-12-26 audit. Public visibility does not grant general redistribution rights. Existing third-party licenses remain in force. Proposed license for verified owner-controlled original software: AGPL-3.0-only, subject to provenance and compatibility review. Do not apply it to unverified material.

| ID | Material | Required remediation |
|---|---|---|
| LIC-001 | Original source and contributions | Verify ownership and contributor grants; add canonical license and SPDX metadata only to eligible material. |
| LIC-002 | PPEditorialNew, PPEditorialOld, SuisseMono fonts in app/public/fonts, app/dist/fonts, app/dist.previous/fonts, app/.smoke/fonts | Verify redistribution and web embedding rights or replace with system fonts / verified OFL fonts; remove unauthorized copies from public distribution. |
| LIC-003 | Original-service captures, comparison screenshots, brand and copied text | Verify rights; replace public-facing branding and copied expression with original assets; retain only lawfully held private evidence. |
| LIC-004 | node_modules, graphify plugin, optional Python tools and bundled assets | Generate dependency SBOM and third-party notices; preserve upstream licenses; stop tracking reproducible dependencies. |
| LIC-005 | .hive/knowledge.db, knowledge.json, graphify outputs, logs and attachments | Inspect provenance, privacy, secrets and redistribution rights; preserve lawful data privately where necessary. |
| LIC-006 | Model registry and external APIs | Record exact model versions, upstream terms, commercial restrictions, provider terms and quotas; do not infer rights from a model family. |
| LIC-007 | Historical Git objects and deployed Pages | Assess residual public copies; coordinate any history rewrite and deployment cleanup after secure preservation. |

Release acceptance: all shipped files have verified provenance; required notices and license texts accompany distribution; no unapproved fonts, branding or private data; SBOM and CI license checks pass; build and deployment verified. No blanket relicensing, history rewrite, paid purchase or deletion is authorized by this document itself.

References: https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository ; https://www.gnu.org/licenses/agpl-3.0.html ; https://spdx.org/licenses/ ; https://openfontlicense.org/


## Status update — 2026-12-26 (main)

After the follow-up review the owner's delegated decision is to **retain MIT**
for the verified original software for now (no conflicting licence changes
between agents; AGPL-3.0-only remains a later option if reciprocation is
wanted). Applied on `main`:

- **LIC-001 — resolved for original code (licence choice: MIT retained).**
  `LICENSE` is the MIT licence; `README.md`, `CONTRIBUTING.md` and
  `docs/THIRD-PARTY-NOTICES.md` state it. Ownership of every file still needs
  the ordinary contributor provenance check.
- **LIC-002 — resolved.** The six commercial `.otf` files (PP Editorial
  New/Old, Suisse Mono) were removed from `app/public/fonts`, `app/dist/fonts`
  and `app/dist.previous/fonts`. The app ships SIL OFL 1.1 fonts as `.woff2`
  — Instrument Serif, Newsreader, JetBrains Mono — with the **full upstream
  OFL texts and copyright notices** in `app/public/fonts/licenses/` and a
  summary in `docs/THIRD-PARTY-NOTICES.md`.
- **LIC-004 — partially resolved.** Reproducible dependencies
  (`app/node_modules`), previous builds (`app/dist*`, `app/.smoke`), Python
  bytecode, evidence folders and local logs are no longer tracked on `main`;
  CI runs `npm ci`. A CycloneDX SBOM generated from `package-lock.json` is at
  `app/sbom.cdx.json` (`tools/generate-sbom.py`). A full transitive licence
  text bundle remains open.
- **LIC-009 — implemented.** `tools/check-licensing.py` runs in CI: it fails
  if the licence file or notice files are missing, if a commercial font
  extension (`.otf`/`.ttf`) returns to `app/public`, if `node_modules` is
  tracked, or if the SBOM is missing/stale.
- **LIC-007 — still open.** Git history still contains the earlier oversized
  snapshot and the removed font files (objects are immutable); a history
  rewrite/clean clone is a separate, deliberate operation.

Still open and *not* claimed as cleared: **LIC-003** (original-service captures,
comparison screenshots at the repo root, brand and copied text), **LIC-005**
(`.hive/knowledge.db` + `knowledge.json` provenance/privacy audit), **LIC-006**
(model registry / provider terms), **LIC-010** (independent product identity,
pending the renaming). Unverified captured material and the commercial fonts
remain excluded from distribution.


## Assessment correction (2026-12-26, review #3)

- **LIC-001 is PARTIAL, not resolved.** MIT is the selected licence for the
  original code, but copyright ownership / per-file contribution provenance has
  not been individually verified.
- **POL-LIC-009 gate is file-level** (presence, no commercial font extensions,
  OFL texts, SBOM freshness). Licence *compatibility* analysis (SPDX evaluation
  of direct/transitive licences, missing copyright notices, prohibited
  redistribution) is still outstanding.
- Machine-readable status for every requirement (including these) lives in
  `requirements/registry.json`; the generated board is `docs/REQUIREMENTS.md`.
- Recovery of removed evidence and the history-rewrite plan: `docs/PRESERVATION.md`.
