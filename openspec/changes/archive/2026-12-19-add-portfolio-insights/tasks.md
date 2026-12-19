# Tasks: add-portfolio-insights

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Groups 1–3 are backend, and group 4 is frontend; the frontend starts once the API schema is generated in 3.1. Tests fake yfinance; they never use the real internet.

## 1. Pure analytics (I-BE, T)

- [x] 1.1 I-BE: add `analytics.exposure` with the FX split (D1), currency exposure, market exposure with `INDEX_EXPOSURE` and `FUND_INDEX` (D4), and look-through weighting (D5). Everything `Decimal`, rounded with `quantize`. Verify: `make lint` passes.
- [x] 1.2 T: in `tests/analytics/test_analytics.py`, test the scenarios "Gain split for a USD position", "Lot without a purchase date", "Two currencies", "ETF on a world index", "Polish stock" and "Same company through two ETFs", plus a check that every table row sums to 100. Verify: `COFFER_TEST_DB=coffer_test_analytics make test-backend ARGS="tests/analytics"` passes.

## 2. Market data and cache (I-BE, T)

- [x] 2.1 I-BE: add migration `0015` with `fx_daily_rates`, `fund_data_cache` and `company_country_cache` (D2, D3, D4), reversible, one head. Add `market.service.fx_on` (5-day lookback) and `market.service.fund_data` (7-day refresh, "no data" cached), both through `_with_timeout`. Verify: `make migrate`, then `alembic downgrade 0014` and `upgrade head` both succeed.
- [x] 2.2 T: in `tests/market/test_market.py`, with yfinance faked, test the weekend lookback, a cache hit making no fetch, and a fund without data being cached and not refetched. Verify: `COFFER_TEST_DB=coffer_test_market make test-backend ARGS="tests/market"` passes.

## 3. Service, API and advisor tool (I-BE, T)

- [x] 3.1 I-BE: add `portfolio.service.insights` (D6), `GET /api/portfolio/insights` (requires `CurrentUser`, filtered by `user_id`) and the advisor tool `portfolio_insights` (cached only, Polish label "Analizuję portfel"). Run `make openapi`. Verify: `make lint` passes, and `schema.d.ts` has the new types.
- [x] 3.2 T: in `tests/portfolio/test_portfolio.py`, test "Open the section offline" at the API level (source unreachable, cache present), "Empty portfolio", "Polish ETF without fund data", and that another user's holdings never appear. In `tests/advisor/test_advisor.py`, test "Dominant market question" and "Currency effect question" with the fake LLM, and that the tool makes no network call. Verify: both suites pass with their own `COFFER_TEST_DB`.

## 4. "Analiza portfela" section (I-FE, T)

- [x] 4.1 I-FE: add the "Analiza portfela" section to `features/portfolio`, with four cards (currency effect, currency exposure, market exposure, look-through), the "szacunek" badges, data dates, "bez daty zakupu", "brak danych o składzie" and the empty state with a link to adding a position. Strings go in `i18n/pl.ts`, and the cards use the existing `Stat`, `BarList` and `AllocationChart`. Verify: `make check-web` passes, and the section renders against the seeded demo account.
- [x] 4.2 T: in `PortfolioPage.test.tsx`, test the empty state, a "szacunek" badge and that unknown values show "–" and not 0. Verify: `make check-web` passes.

## 5. Docs and verification (D, I-BE)

- [x] 5.1 D: update `docs/architecture.md` (analytics exposure, caches), `docs/data-model.md` (three cache tables) and `docs/glossary.md` (currency effect, look-through, "szacunek"). Verify: the docs mention every new table and endpoint.
- [x] 5.2 I-BE: run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then check the section with the demo account (`make seed`). Verify: every command exits 0.

## Workflow follow-up
- Reviewer agent on the diff, then archive with `openspec-archive-change`.
