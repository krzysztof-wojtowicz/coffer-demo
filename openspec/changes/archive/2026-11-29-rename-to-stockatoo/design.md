# Design: rename-to-stockatoo

## Context

The product name lives in one i18n key (`pl.appName` in `src/frontend/src/i18n/pl.ts`), the consent string in the same file, and the `<title>` in `src/frontend/index.html`. The logo is one component, `src/components/Logo.tsx`, used by `Layout.tsx` (navbar, default `size-7`) and `AuthPage.tsx` (`size-10`). It is a single-colour SVG that follows `currentColor`. The favicon is `public/favicon.svg`: the same drawing on a `#15171c` rounded square.

Colours are Tailwind v4 theme tokens in `src/index.css` (`@theme static`). Components only use token classes (`text-accent`, `bg-accent-soft`, `bg-accent-strong`, `ring-accent`, `bg-chart-*`…), so changing the tokens recolours the whole app. The only hard-coded accent colours are the violet page glow in `body` and the primary button's `text-white` in `Button.tsx`. `src/theme-contrast.test.ts` parses `index.css` and enforces WCAG floors for every token pair, including "white on accent-strong".

## Goals / Non-Goals

**Goals:** show "Stockatoo" and the cockatoo logo everywhere the user sees branding; move the accent from violet to the logo's yellow; keep every contrast test green.

**Non-Goals:** renaming code identifiers (`coffer` package, cookie, env vars, DB, Makefile); new fonts; a light theme; layout changes.

## Decisions

### 1. Logo drawing (variant "C – minimal beak")

One SVG, `viewBox="0 0 120 120"`, multi-coloured, used by both `Logo.tsx` and the favicon:

```svg
<g transform="rotate(-18 50 52)" fill="#F5B800">
  <rect x="32" y="32" width="10" height="24" rx="5"/>
  <rect x="45" y="20" width="10" height="36" rx="5"/>
  <rect x="58" y="6"  width="10" height="50" rx="5"/>
</g>
<circle cx="58" cy="74" r="31" fill="#FFFFFF"/>
<path d="M84 60 C96 59 103 67 102 79 C101 84 98 87 95 88 C95 83 93 80 89 79 L85 79 Z" fill="#5A6577"/>
<circle cx="70" cy="66" r="5" fill="#0B0C10"/>
```

- The crest uses the accent hex, not `currentColor`, so the mark looks the same on any text colour. `Logo.tsx` drops `fill="currentColor"` and `text-white` from its defaults and keeps the `className` prop for size.
- The crest is drawn first so the head overlaps the feather bases.
- At 16 px (favicon) the eye is kept; the beak and crest stay readable because the shapes are coarse. This matches the approved mock-up.
- *Alternative considered:* keep a single-colour mark. Rejected: the yellow crest is what ties the logo to the theme.

### 2. Favicon

`public/favicon.svg` keeps today's dark rounded square (`viewBox 0 0 32 32`, `rx="7"`, fill `#15171c`) and places the logo inside it with `transform="translate(2 2) scale(0.2333)"` (120 → 28 px). `index.html` keeps `theme-color #0b0c10`.

### 3. Theme tokens

| Token | Old | New | Why |
|---|---|---|---|
| `--color-accent` | `#8e7ef3` | `#F5B800` | Logo crest yellow; ≈ 10.9:1 on `bg` |
| `--color-accent-strong` | `#4637b0` | `#D99A00` | Darker yellow for primary buttons; ≈ 8:1 with `bg`-coloured text |
| `--color-accent-soft` | `rgb(142 126 243 / 0.08)` | `rgb(245 184 0 / 0.08)` | Same tint strength, new hue |
| `--color-warning` | `#c98a2e` | `#E0803A` | Orange, so a warning isn't read as the accent; ≈ 5.8:1 on `surface-2` |
| `--color-chart-1` | `#6b4fe6` | `#F5B800` | First series matches the brand |
| `--color-chart-5` | `#d9a441` | `#8E7EF3` | Amber would clash with chart-1; the old violet takes its slot |
| `body` glow | `rgb(70 55 176 / 0.14)` | `rgb(245 184 0 / 0.06)` | Yellow is brighter than violet, so a lower alpha keeps the glow equally subtle |

All other tokens (`bg`, `surface*`, `text`, `muted`, `positive`, `negative`, `info`, other chart colours) stay.

### 4. Primary button text

Primary buttons, and the selected day or month in `DatePicker` and `MonthPicker` (also drawn on `bg-accent-strong`), change from `text-white` to `text-bg` (dark). White text on yellow fails contrast (≈ 2.5:1). The contrast test's "white on accent-strong" check becomes "bg on accent-strong ≥ 4.5:1". The extended guards (accent on accent-soft, focus ring ≥ 3:1, badge tones) stay as they are and must pass with the new values.

### 5. Wordmark

The wordmark stays bold Geist text in white (`pl.appName`), next to the logo. The Space Grotesk used in the mock-up is not added: it would mean a new font dependency for one word.

### 6. Docs

The product is called Stockatoo in prose. Where a doc names code (`coffer/…`, `coffer_session`, `COFFER_*`), the identifier stays. `docs/architecture.md` diagram labels ("Coffer", "Coffer API") become "Stockatoo". `CLAUDE.md` and `openspec/config.yaml` get one line: "Stockatoo (code name and Python package: `coffer`)".

## Risks / Trade-offs

- **Yellow on dark can feel loud** in large fills → the accent appears in fills only on primary buttons and progress bars; elsewhere it is text, rings or an 8 % tint.
- **Name mismatch between UI and code** (`coffer` package) may confuse new contributors → noted in `CLAUDE.md`, README and `docs/development.md`.
- **Charts:** swapping chart-1/chart-5 changes series colours users may recognise → acceptable; the app is not deployed.
