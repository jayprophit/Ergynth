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
