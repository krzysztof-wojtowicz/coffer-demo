# Spec Delta

## ADDED Requirements

### Requirement: Anonymised portfolio profile (N03)
The explorer SHALL receive an anonymised portfolio profile with only these fields:
- held symbols, names, asset classes, currencies, and each position's share of the portfolio in whole percents
- the investment profile (horizon, risk, preferred classes) and the target-allocation gap in percentage points
- currency and market exposure in percents

It SHALL contain no amount of money, no quantity, no transaction or description, and no name, e-mail or database id.

#### Scenario: Profile contents
- **WHEN** the explorer's LLM request is inspected in the raw view for a user with 3 positions and a profile
- **THEN** it lists the 3 symbols with whole-percent shares and the profile, and contains no PLN amount, quantity or transaction

#### Scenario: No profile set
- **WHEN** the user has holdings but no investment profile
- **THEN** the explorer's profile lists the holdings and says the profile is not set

### Requirement: Opportunity proposals (F34, F35)
The explorer SHALL propose investment opportunities only through a proposal tool, at most 3 per answer. Each proposal SHALL include the asset's name, symbol and class, a thesis, how it fits the current portfolio and profile, the main risks, and at least one source. A proposal SHALL be rejected, with the reason returned to the explorer, when:
- its symbol does not resolve in the market data source
- any of its sources is not a URL returned by a tool in this answer
- it is the fourth in the answer

#### Scenario: Valid proposal
- **WHEN** the explorer proposes a world ETF with a news URL it fetched in this answer, filling a gap in bonds and ETFs
- **THEN** the proposal is accepted and shown as a card

#### Scenario: Made-up source
- **WHEN** the explorer proposes an asset citing a URL no tool returned
- **THEN** the proposal is rejected with "Źródło nie pochodzi z wyników narzędzi", and no card is shown for it

#### Scenario: Unknown symbol
- **WHEN** the explorer proposes the symbol "XYZ123.WA"
- **THEN** the proposal is rejected with "Nie znaleziono symbolu"

### Requirement: Opportunity cards (N07)
Accepted proposals SHALL be shown under Stocky's answer as "Okazje" cards with the asset, thesis, fit, risks and dated source links. Each card SHALL say when the asset is already held and its share. The disclaimer below the input SHALL stay visible. Saved chats SHALL show the same cards.

#### Scenario: Asset already held
- **WHEN** an accepted proposal is for a symbol that is 12% of the portfolio
- **THEN** its card says "Masz już: 12% portfela"

#### Scenario: Reopen a chat with cards
- **WHEN** the user reopens a chat whose answer had 2 opportunity cards
- **THEN** both cards are shown with their sources

## MODIFIED Requirements

### Requirement: Specialist tool sets and data (N03)
The analyst SHALL have the user-data tools and the calculator, and SHALL have no tool that reaches the internet. The explorer SHALL have the market and web tools and the proposal tool. Of the user's data it SHALL receive only the anonymised portfolio profile: no snapshot and no user-data tools. The task text Stocky writes for it SHALL pass the outbound privacy guard like any network tool argument. A blocked delegation SHALL be shown as "Zablokowano (prywatność)", and Stocky SHALL receive the reason.

#### Scenario: Analyst cannot reach the internet
- **WHEN** the analyst's LLM request is inspected in the raw view
- **THEN** it offers no MCP network tool

#### Scenario: Amount in a task for the explorer
- **WHEN** the snapshot has expenses of 4321.50 PLN and Stocky delegates to the explorer with "znajdź ETF za 4321.50 zł"
- **THEN** the delegation is blocked, the row shows "Zablokowano (prywatność)", and Stocky continues without it

#### Scenario: Explorer sees the profile, not the snapshot
- **WHEN** the explorer's LLM request is inspected in the raw view
- **THEN** it contains the anonymised portfolio profile and none of the snapshot's amounts

### Requirement: Web search
Stocky's explorer SHALL be able to search the web with a short query through the app's own web MCP server, backed by a self-hosted search service, and get titles, URLs and snippets. When the search service is not running, no search tool SHALL be offered, and the tools panel SHALL show it as "niedostępny".

#### Scenario: Search configured
- **WHEN** the search service runs and the user asks about a company Yahoo Finance has no news for
- **THEN** the explorer can call the search tool and then read a result with the page tool

#### Scenario: Search service stopped
- **WHEN** the search service is not running
- **THEN** no search tool is offered, and the panel shows search as "niedostępny"

### Requirement: Reading web pages
Stocky's explorer SHALL be able to read a public web page as text through the app's own web MCP server. The text passed to the model SHALL be limited to 6000 characters.

#### Scenario: Read a news article
- **WHEN** a news tool returned an article URL and the explorer calls the page tool with it
- **THEN** the tool returns the article text, and the answer can summarise it

### Requirement: Safe URLs
The page tool SHALL accept only `http` and `https` URLs whose host resolves to public addresses. It SHALL connect only to an address it checked, and SHALL check every redirect the same way, up to 5 redirects. URLs and redirects to `localhost`, loopback, private, link-local or otherwise reserved addresses SHALL be blocked like a privacy block, with the reason "Adres sieci lokalnej".

#### Scenario: Local address
- **WHEN** the model calls the page tool with `http://localhost:11434/api/tags` or `http://192.168.1.1/`
- **THEN** the call is blocked and no request is made

#### Scenario: Redirect to a local address
- **WHEN** a public page answers with a redirect to `http://127.0.0.1:8000/api/health`
- **THEN** the redirect is not followed, and the call fails with "Adres sieci lokalnej"
