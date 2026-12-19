# Design

## Context
- `analytics.portfolio.value_holding` converts both cost and value with today's rate (`fx_to_pln`). Gain in PLN therefore shows only the price move, and the existing spec ("Position totals in PLN") depends on that. This change leaves those totals alone and adds a separate split.
- A holding has `symbol`, `asset_class`, `currency`, `purchase_price`, `quantity` and an optional `purchase_date`. There is no country field.
- yfinance 1.8 was probed on 2026-12-19. `Ticker.funds_data` returns the top 10 holdings, 11 sector weights and asset-class weights for SPY and VWCE.DE. It returns no country split, and nothing for Polish ETFs (`ETFBW20TR.WA`: "No Fund data found"). `Ticker.info` has `country` for stocks.
- The market cache (`market_quotes`) is global, with no `user_id`. New caches follow that pattern.

## Goals / Non-Goals

**Goals:**
- Exact numbers where the inputs are exact (FX split, currency exposure). Clearly marked estimates where they are not (market exposure of funds).
- Works offline from the cache, like quotes (N07, N08).

**Non-Goals:**
- A complete fund holdings database, or paid data providers.
- Letting the user edit a fund's exposure in this change. The table is built in. Overrides are a possible follow-up.

## Decisions

**D1. FX split formula.** For a lot with quantity `q`, purchase price `p0` and current price `p1` (both in the holding currency), purchase rate `r0` and today's rate `r1`:
- price part = `q x (p1 - p0) x r1`
- currency part = `q x p0 x (r1 - r0)`

The two parts add up to `q x p1 x r1 - q x p0 x r0`, the gain at historical cost. It is computed with `Decimal` in `analytics` and rounded once per part with `quantize`.
- Alternative considered: change PLN cost to the historical rate everywhere. Rejected, because it rewrites an existing requirement and every portfolio number at once.

**D2. Historical FX.** `market.service.fx_on_many` (and `fx_on`) reads a new global cache table `fx_daily_rates (currency, rate_date, rate_to_pln, trading_date, fetched_at)`, primary key `(currency, rate_date)`. On a miss it fetches the yfinance daily history of `<CCY>PLN=X` (in parallel for several pairs). A weekend or holiday uses the last earlier trading day within 5 days, never a later one.
- The rate is stored under the **requested** day (`rate_date`), together with the day it really comes from (`trading_date`), so a weekend request hits its own row next time. With `cached_only`, the nearest earlier stored day within 5 days is used and nothing is fetched.
- The cache is never invalidated, because past rates do not change. No `user_id` (public data), so the users `ON DELETE CASCADE` rule does not apply.
- Migration `0015`, reversible.

**D3. Fund data cache.** `market.service.fund_data_many` (and `fund_data`) stores the top holdings and sector weights in `fund_data_cache (symbol, payload jsonb, fetched_at)`, refreshed when older than 7 days. Fund composition changes slowly, and yfinance is rate-limited. If the source is unreachable, the stale row is still served. A fund the source does not cover is cached as "no data" for 7 days too, so it is not retried on every page load.

**D4. Market exposure table.** `analytics.exposure.INDEX_EXPOSURE` maps an index key to country weights (they sum to 100) and carries an `as_of` date. A second map, `FUND_INDEX`, maps known fund symbols (VWCE.DE, IWDA.AS, CSPX.L, SPY, ETFBW20TR.WA, ...) to an index key. Both live in code with a short comment on their source, like the target-allocation tables in `analytics.allocation`.
- The fallback order for a fund is: `FUND_INDEX` hit, then the listing country from the symbol suffix (`.WA` Poland, `.DE` Germany, `.L` United Kingdom, `.AS` Netherlands, no suffix United States).
- Stock country comes from `company_profile`, whose result was **not** cached before this change. It is stored in a third global table, `company_country_cache (symbol, country, fetched_at)`, refreshed after 7 days; an unknown country (NULL) is cached too. Without a country, the listing country is used (an estimate).
- Alternative considered: scrape issuers' holdings files (iShares CSV). Rejected for now, because the format differs per issuer and is brittle. It can be a follow-up.

**D5. Look-through weighting.** A company's portfolio weight is `direct share + sum(fund share x company weight in fund)`. Companies are matched by symbol, with names normalised as the fallback. All weights are percents of the **whole portfolio**, not of the stocks or funds alone. The top holdings cover only part of a fund, so the rest of each fund shows as `other_in_funds` ("pozostałe w funduszach"). Funds without data are their own bucket (`funds without data`, "brak danych o składzie"), and everything that is neither a direct stock nor an ETF (cash, bonds, ...) is `other assets`. Companies + `other_in_funds` + funds without data + other assets therefore sum to 100%. Companies are limited to the top 15 in the API.

**D6. API and tool share one service call.** `portfolio.service.insights(db, user_id, cached_only)` returns one dataclass bundle. The router (`GET /api/portfolio/insights`) and the advisor tool `portfolio_insights` both call it with `cached_only=True` from the advisor (no network inside a chat answer, like the snapshot), and `cached_only=False` from the page. Percent fields end in `_pct`, so the privacy guard treats them as percentages, not amounts.

## Risks / Trade-offs
- [The index table goes stale] → It carries an `as_of` date, the UI marks the numbers as "szacunek", and the table is reviewed yearly.
- [The top 10 holdings understate the look-through] → The UI shows the "pozostałe w funduszach" share explicitly, so 30% coverage never reads as the whole picture.
- [yfinance FX history gaps] → The 5-day lookback, then "brak kursu z dnia zakupu". Never a zero.
- [Many funds on first load make the page slow] → Fund data, company countries and FX history are fetched in parallel (a thread pool, at most 8 workers) with the existing `_with_timeout` on each fetch; database access stays on the caller's thread. The page shows cached parts first, and the cache makes later loads instant.

## Migration Plan
Migration `0015` adds three global cache tables (`fx_daily_rates`, `fund_data_cache`, `company_country_cache`). Downgrade drops them, and no user data is touched. Rollback means deploying the previous build and running `alembic downgrade 0014`.
