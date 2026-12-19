# Proposal

## Why
The portfolio page shows value, gain and allocation by asset class, but not what the money is really exposed to. A holding bought in USD is converted to PLN at today's rate for both cost and value (F22–F24), so the effect of currency moves on the result is invisible. An ETF counts as one "etf" slice even though it may hold 70% US stocks. Users and Stocky (the explorer and analyst specialists planned in `add-advisor-orchestration`) need this to judge the portfolio.

## What Changes
- **Currency effect.** For each foreign-currency position and for the portfolio: how much of the PLN gain comes from the asset's price and how much from the exchange rate since purchase. It uses the FX rate on the purchase date. Lots without a purchase date are listed as "bez daty zakupu" and left out of the split.
- **Currency exposure.** The share of the portfolio value in each currency (PLN, USD, EUR, ...).
- **Market exposure.** The share of the portfolio value by country or region, and the dominant market. A stock counts towards its company's country. A fund is split using a curated table of exposures for common indices (MSCI World, MSCI ACWI, S&P 500, STOXX Europe 600, WIG20, mWIG40, ...), with its listing country as the fallback. Every split that comes from the table or the fallback is labelled "szacunek".
- **Fund look-through.** For ETFs that have fund data: the top holdings and the sector split, weighted by the position's share. That shows the real largest companies across the portfolio, e.g. "Apple: 6.2% portfela, przez 2 ETF-y".
- **"Analiza portfela" section** on the Portfolio page: currency effect, currency exposure, market exposure and look-through. Each part has its data date and source.
- **Advisor tool** `portfolio_insights`, so Stocky can answer "Na jakim rynku jestem najbardziej wystawiony?" or "Ile zarobiłem na samym kursie dolara?" from computed numbers.

Out of scope:
- Changing how existing PLN totals, gains or allocation are computed. They stay at today's rate, as specified.
- Full holdings of a fund beyond what the data source returns (top 10). Bonds, commodities and crypto are not looked through.
- Historical charts of exposure over time (see the parked `add-net-worth-history`).
- The anonymised portfolio profile for the explorer. It is part of `add-explorer-opportunities` and only reuses these numbers.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `portfolio`: adds currency effect, currency exposure, market exposure, fund look-through and the "Analiza portfela" section (F22, F24, N07).
- `advisor`: adds the `portfolio_insights` read-only tool (F31).

## Impact
- Backend:
  - `coffer.analytics`: new pure functions for the FX split, exposures and look-through.
  - `coffer.market`: historical FX rate for a date, and fund data (top holdings, sectors) with caching.
  - `coffer.portfolio.service`: a new `insights` call. The curated index exposure table goes in code.
  - New global cache table for daily FX rates and fund data (no user data), migration `0015`.
- API: `GET /api/portfolio/insights`; regenerate `openapi.json` and `schema.d.ts`.
- Frontend: an "Analiza portfela" section in `features/portfolio`, Polish strings in `i18n/pl.ts`.
- Advisor: one more built-in tool. It is local and reads only the user's own data plus public cached market data.
- Dependencies: none new. It uses yfinance `funds_data` and FX history.
