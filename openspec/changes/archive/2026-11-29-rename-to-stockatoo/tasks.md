# Tasks: rename-to-stockatoo

Owners: **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing frontend test files), **D** docs-writer. No backend work. I-FE and T work on disjoint files: I-FE owns the source files in groups 1–2, T owns the test files in group 3, D owns the docs in group 4.

## 1. Name and logo (I-FE)

- [x] 1.1 I-FE: in `src/frontend/src/i18n/pl.ts` set `appName: 'Stockatoo'` and change the consent text to "Rozumiem, że moje dane finansowe będą przechowywane w aplikacji Stockatoo." In `src/frontend/index.html` set `<title>Stockatoo</title>`. Verify: `grep -rn "Coffer" src/frontend/src src/frontend/index.html` finds nothing, except code comments that point to backend paths.
- [x] 1.2 I-FE: redraw `src/frontend/src/components/Logo.tsx` as the multi-coloured cockatoo mark from design §1 (viewBox 0 0 120 120, crest `#F5B800`, head white, beak `#5A6577`, eye `#0B0C10`). Drop `currentColor`/`text-white` and keep the `className` sizing prop. Update the doc comment. Verify: `make check-web` passes.
- [x] 1.3 I-FE: replace `src/frontend/public/favicon.svg` with the mark on the existing dark rounded square (design §2). Verify: open the app and check the browser tab icon.

## 2. Theme colours (I-FE)

- [x] 2.1 I-FE: in `src/frontend/src/index.css` set the tokens from design §3 (`accent`, `accent-strong`, `accent-soft`, `warning`, `chart-1`, `chart-5`) and change the `body` glow to `rgb(245 184 0 / 0.06)`. Verify: `grep -rniE "8e7ef3|4637b0|6b4fe6|142 126 243|70 55 176" src/frontend/src` finds only `chart-5`.
- [x] 2.2 I-FE: in `src/frontend/src/components/ui/Button.tsx` change the primary variant from `text-white` to `text-bg`. Verify: `make check-web` passes, apart from the contrast check T updates in 3.1.

## 3. Tests (T)

- [x] 3.1 T: in `src/frontend/src/theme-contrast.test.ts` replace "primary button text (white) on accent-strong" with "primary button text (bg) on accent-strong ≥ 4.5:1". Keep every other guard. Add a guard that `warning` and `accent` are different colours. Verify: `npx vitest run src/theme-contrast.test.ts` passes.
- [x] 3.2 T: in `src/frontend/src/components/Layout.test.tsx` assert that the navbar shows "Stockatoo" and never "Coffer". In `src/frontend/src/features/auth/AuthPage.test.tsx` assert the same for the login page, and that the registration consent text names Stockatoo. Verify: those test files pass.

## 4. Docs (D)

- [x] 4.1 D: in `README.md`, `docs/architecture.md` (prose and diagram labels), `docs/data-model.md`, `docs/development.md`, `docs/vision.md` and `docs/glossary.md`, call the product Stockatoo. Leave code identifiers (`coffer/…`, `coffer_session`, `COFFER_*`), `docs/csv-format.md` and `docs/history.md` unchanged. Add one line to README and `docs/development.md` saying that the code name and Python package stay `coffer`. Verify: `grep -n "Coffer" README.md docs/*.md` shows only `csv-format.md`, `history.md` and the code-name notes.
- [x] 4.2 D: in `CLAUDE.md` (title and intro) and in the `context` of `openspec/config.yaml`, name the product "Stockatoo (code name and Python package: `coffer`)". Verify: `openspec validate --all --strict` passes.

## 5. Verification

- [x] 5.1 Run `make lint`, `make check-web`, `make test-backend` (sanity check: no backend changes expected) and `make openapi` (expect no diff). Check visually: the navbar, the login page, a primary button, the active nav item, a warning badge and the allocation chart show the yellow theme, and the logo reads clearly at navbar size and as the favicon.

## Workflow follow-up

- Reviewer pass, then archive with `openspec-archive-change` (creates `openspec/specs/branding/spec.md`).
- Commit on branch `proposal/name-change` only when the user asks.
