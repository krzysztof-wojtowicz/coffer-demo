# Proposal: rename-to-stockatoo

## Why

"Coffer" is a generic name, and the coffee-cup logo doesn't say much about what the app does. The team picked **Stockatoo**, a play on *stock* + *cockatoo*. Its logo is a cockatoo whose crest feathers form a rising bar chart. The violet accent in today's theme clashes with the new logo, so the theme moves to the logo's yellow. This keeps the app, the logo and the favicon looking like one product.

## What Changes

- **Name:** the user-facing product name becomes "Stockatoo" everywhere it is shown: the navbar wordmark, the login and registration page, the browser tab title, and the registration consent text ("Rozumiem, że moje dane finansowe będą przechowywane w aplikacji Stockatoo."). The README and docs call the product Stockatoo.
- **Logo:** the coffee-cup logo is replaced by the cockatoo mark. It has a white round head, three yellow crest feathers that rise like a bar chart, a small rounded graphite beak and a dark eye. The navbar, the login page and the favicon use it. The favicon is the mark on the dark rounded square the app already uses. The logo is now multi-coloured, no longer single-colour `currentColor`.
- **Theme colours:** the violet accent becomes the logo's yellow. Links, the active nav item, focus rings and selected states use the logo's crest yellow (`#F5B800`). Primary buttons use a darker yellow (`#D99A00`) with dark text instead of white. The soft accent fill and the page's top glow become yellow tints. The first chart colour becomes the accent yellow. The old violet moves to a later chart slot, and the amber chart colour goes so it does not compete with the accent. The warning colour moves from amber to orange so a warning can't be mistaken for the accent.
- Every accent pair still meets the WCAG contrast floors that the theme test already checks: 4.5:1 for text, 3:1 for focus rings.

## Out of scope

- Renaming code identifiers: the Python package `coffer`, the `coffer_session` cookie, `COFFER_*` environment variables, database names, `make` targets, the repository and the folder name. They keep working as they are; renaming them would be a separate refactor.
- The fictional "Coffer Test Bank" CSV fixture and its docs (`docs/csv-format.md`). It is test data, not branding.
- `docs/history.md`, which records the past under the old name.
- A light theme, new fonts (the wordmark stays in Geist), and any other layout change.
- Backend behaviour and API: nothing changes there.

## Capabilities

### New Capabilities
- `branding`: the product name, the logo and favicon, and the theme accent palette with its contrast floors. Today no spec owns them.

### Modified Capabilities
- None. The existing specs (`accounts`, `transactions`, `budget`, `portfolio`) don't mention the product name, logo or colours.

## Impact

- **Frontend:** `src/frontend/index.html` (title), `public/favicon.svg`, `src/components/Logo.tsx`, `src/index.css` (theme tokens, page glow), `src/components/ui/Button.tsx` (primary text colour), `src/i18n/pl.ts` (`appName`, consent text), `src/theme-contrast.test.ts` (primary button check uses dark text). Every component that uses `accent*` or `chart-*` tokens changes colour without a code change.
- **Docs:** `README.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/development.md`, `docs/vision.md`, `docs/glossary.md`, `CLAUDE.md` and the `context` in `openspec/config.yaml` call the product Stockatoo and note that the code name stays `coffer`.
- **Requirements:** N06 (Polish UI) is unaffected; the new name is the same in every language.
- No API, database or dependency changes; `make openapi` gives no diff.
