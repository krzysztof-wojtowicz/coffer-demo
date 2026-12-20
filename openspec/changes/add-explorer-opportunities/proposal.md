# Proposal

## Why
The preset "Jakie są 3 najlepsze opcje inwestycyjne dla mnie teraz?" gets a generic answer today, for two reasons:
- The explorer (after `add-advisor-orchestration`) sees no user data, so it cannot tailor anything to what the user holds or to their profile.
- It has no web search, because DuckDuckGo blocked automated queries, and the borrowed `mcp-server-fetch` has known gaps (redirects and DNS rebinding to local addresses).

Users want concrete, sourced ideas that fit their portfolio, without their financial data leaving the machine.

## What Changes
- **Anonymised portfolio profile for the explorer.** A whitelist projection of the user's data:
  - held symbols, names, asset classes, currencies and each position's share in whole percents
  - the investment profile, and the gap from the target allocation in percentage points
  - currency and market exposure in percents, from `add-portfolio-insights`

  No amounts, transactions, descriptions, name or e-mail. It is built by one tested function, and the privacy guard still checks every outbound argument.
- **Our own web MCP server `stockatoo-web`:**
  - `web_search` through a self-hosted SearXNG (Compose, bound to localhost)
  - `read_page`, which connects only to the address it checked and re-checks every redirect

  It replaces `mcp-server-fetch` and the disabled DuckDuckGo entry, which closes the two documented gaps.
- **Opportunities.** The explorer proposes at most 3 assets by calling a `propose_opportunity` tool, never as free text. Each proposal has:
  - the asset (name, symbol, class)
  - the thesis
  - how it fits the portfolio (which gap it fills or which exposure it diversifies)
  - the main risks
  - sources with dates

  The symbol must resolve in the market data source, and every source must be a URL that a tool returned in this answer. A proposal that fails these checks is rejected, and the explorer gets the reason.
- **"Okazje" cards** in Stocky's message: asset, thesis, fit, risks and sources, with the existing disclaimer. Saved chats show the same.
- The explorer may name specific tickers. Stocky still doesn't invent them, but presents the explorer's proposals.

Out of scope:
- Buying, watchlists or alerts.
- Paid news APIs and geopolitical risk scores. The explorer uses news and pages it finds.
- Sending any amount to the explorer, even rounded.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `advisor`:
  - adds the anonymised portfolio profile, opportunity proposals and their cards, and redirect-safe page reading
  - modifies the specialist data rule (the explorer gets the profile), web search (self-hosted search server), reading web pages (our own server) and safe URLs (every redirect checked)

  Requirement IDs: F34, F35, N03, N07, N08.

## Impact
- Infrastructure: a SearXNG service in Compose (localhost only, JSON format enabled, pinned image); `mcp_servers.json` drops `fetch` and `search` and adds `stockatoo-web`.
- Backend:
  - `coffer/web/mcp_server.py` (new module, no DB, no user data)
  - in `coffer.advisor`: the profile projection, the `propose_opportunity` tool with its validation, and opportunity storage with the message
  - migration `0019` for the opportunities table (`user_id` and message cascades)
- API: SSE and the message schema carry opportunities. Regenerate `openapi.json` and `schema.d.ts`.
- Frontend: "Okazje" cards in `features/advisor`.
- Depends on `add-advisor-orchestration` (explorer specialist) and `add-portfolio-insights` (exposures). It must be archived after `add-advisor-orchestration`, because it modifies a requirement that change adds.
