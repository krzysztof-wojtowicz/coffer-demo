# Spec Delta

## ADDED Requirements

### Requirement: Currency effect (F24)
For each position held in a currency other than PLN, the system SHALL split the PLN gain into a price part and a currency part. The cost at the purchase-date FX rate SHALL be compared with the cost at today's rate. The portfolio SHALL show the sum of the currency parts. A lot without a purchase date, or without an FX rate for that date, SHALL be left out of the split and counted in "bez daty zakupu" or "brak kursu z dnia zakupu". Amounts SHALL be in PLN, rounded half-up to 2 places.

#### Scenario: Gain split for a USD position
- **WHEN** 10 units of AAPL were bought at 100 USD when 1 USD = 4.00 PLN, and today the price is 120 USD and 1 USD = 3.50 PLN
- **THEN** the cost at the purchase rate is 4 000 PLN and the value is 4 200 PLN. The total gain of 200 PLN splits into a price part of +700 PLN (20 USD x 10 x 3.50) and a currency part of -500 PLN ((3.50 - 4.00) x 1 000 USD)

#### Scenario: Lot without a purchase date
- **WHEN** a USD lot has no purchase date
- **THEN** it is not part of the split, and the section shows its value under "bez daty zakupu"

### Requirement: Currency exposure
The system SHALL show the share of the portfolio value in each currency, by the currency each holding is priced in, with percents rounded to 0.1.

#### Scenario: Two currencies
- **WHEN** the portfolio is worth 10 000 PLN, of which 6 000 PLN are holdings priced in USD
- **THEN** the currency exposure shows USD 60.0% and PLN 40.0%

### Requirement: Market exposure
The system SHALL show the share of the portfolio value by country or region and name the dominant one:
- a stock counts towards its company's country
- a fund on an index in the built-in exposure table is split by that table
- any other fund, or a stock of unknown country, counts towards its listing country
- cash counts towards its currency's country; commodities and crypto are "globalne"

Shares from the table or the listing country SHALL be marked "szacunek", with the table's as-of date.

#### Scenario: ETF on a world index
- **WHEN** the only holding is an ETF on MSCI World, and the table says MSCI World is 72% United States
- **THEN** market exposure shows United States 72.0% marked "szacunek", and the dominant market is the United States

#### Scenario: Polish stock
- **WHEN** the only holding is PKN.WA
- **THEN** market exposure shows Polska 100.0% without the "szacunek" mark

### Requirement: Fund look-through
For each ETF with fund data from the market data source, the system SHALL show its top holdings and its sector split. Each SHALL be weighted by the fund's share of the portfolio and added to the user's direct stock holdings, so the largest companies of the whole portfolio are listed with the funds they come through. Funds without fund data SHALL be listed as "brak danych o składzie". The data SHALL carry its fetch date (N07).

#### Scenario: Same company through two ETFs
- **WHEN** two ETFs, each 50% of the portfolio, hold Apple at 6% and 7%
- **THEN** the look-through lists Apple at 6.5% of the portfolio, through 2 ETFs

#### Scenario: Polish ETF without fund data
- **WHEN** a held ETF has no fund data in the source
- **THEN** it is listed under "brak danych o składzie" and the rest of the look-through still shows

### Requirement: Portfolio analysis section
The Portfolio page SHALL have an "Analiza portfela" section with the currency effect, currency exposure, market exposure and fund look-through. It SHALL work offline from cached data. When market data is missing it SHALL show what could not be computed, never a zero in place of an unknown. Another user's data SHALL never be included.

#### Scenario: Open the section offline
- **WHEN** the market data source is unreachable and the cache has FX rates and fund data from yesterday
- **THEN** the section shows the analysis with yesterday's dates

#### Scenario: Empty portfolio
- **WHEN** the user has no holdings
- **THEN** the section says there is nothing to analyse yet and links to adding a position
