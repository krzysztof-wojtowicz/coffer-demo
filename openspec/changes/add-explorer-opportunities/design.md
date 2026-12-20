# Design

## Context
- After `add-advisor-orchestration`, the explorer is a specialist with the network tools, no snapshot, and a guarded task argument. After `add-portfolio-insights`, `portfolio.service.insights` gives currency and market exposure.
- Documented gaps (archived `add-advisor-mcp` design, `docs/architecture.md` §4):
  - `mcp-server-fetch` follows redirects without our checks, and re-resolves DNS after the guard did (rebinding)
  - DuckDuckGo returned bot detection on 10 of 10 queries, so search is disabled
- `advisor/sources.py` already builds "Źródła" from tool results, not from model text. Opportunities reuse that idea.

## Goals / Non-Goals

**Goals:**
- Tailored proposals with no money amounts leaving the machine, even paraphrased.
- Every source and symbol in a card is verifiable, so nothing in a card can be hallucinated.
- Close the fetch gaps while keeping the MCP pattern (our own server, usable by other clients).

**Non-Goals:**
- Ranking or scoring opportunities numerically, or backtesting.
- Real-time geopolitical feeds. The explorer reads what search and news return.

## Decisions

**D1. Projection is a whitelist built in one function.** `advisor/projection.py: portfolio_profile(positions, profile, gaps, insights) -> dict` copies named fields only:
- shares rounded to whole percents with `quantize` (`Decimal`), then `int`
- gaps in percentage points
- exposures in percents

It is rendered into the explorer's system prompt as a short Polish block. A test feeds a portfolio and asserts two things: the output keys are exactly the whitelist, and no amount from the input appears in the rendered text (reusing `guard.Taint`).
- Alternative considered: mask the snapshot (remove PLN amounts with regexes). Rejected, because a blacklist misses new fields.

**D2. `stockatoo-web` MCP server.** A new module `coffer/web/` with `mcp_server.py` (FastMCP, stdio, no DB, no user data), allowlisted in `mcp_servers.json` with `network: true`.
- `web_search(query, limit=5)` calls SearXNG's JSON API at `http://127.0.0.1:8888/search?format=json`. That one local call is exempt from the public-address check, because it is fixed in config and not taken from model arguments.
- `read_page(url)`:
  - resolves the host and checks every address with the guard's `check_url` rules
  - connects to the checked IP with the original `Host` and `sni_hostname` (httpx), with redirects off
  - follows up to 5 redirects manually, re-checking each
  - converts HTML to text (readability-style extraction), caps the text at 6000 characters, and returns `external_content: true`, `source`, `fetched_at`

  The guard in the loop still checks the first URL before the call. That is defence in depth.

**D3. SearXNG in Compose.**
- a pinned `searxng/searxng` image with a mounted `settings.yml`
- JSON format enabled, a few engines (Bing, Brave, Qwant, Wikipedia; Google often rate-limits)
- bound to `127.0.0.1:8888`, `limiter: false` (local only)

`make up-search` starts it. When it is down, `web_search` returns "unavailable", and the MCP server reports the tool as unavailable at startup, so it is not offered (N08).

**D4. `propose_opportunity` is a built-in tool of the explorer** (local, so it has no network flag). Arguments: `symbol`, `name`, `asset_class`, `thesis`, `fit`, `risks`, `sources[]`. Validation:
- the symbol is checked by `market.service.get_quotes` (cache first)
- every source URL must be in the set of URLs collected from this answer's tool results (news items, search results, pages read)
- at most 3 proposals

Accepted proposals are stored in `advisor_opportunities` (migration `0019`: `id`, `user_id` FK CASCADE, `message_id` FK CASCADE, the fields, `sources` jsonb, `created_at`) and sent over SSE. "Already held" is computed server-side from the user's positions, never by the model.

**D5. Prompts.** The explorer prompt:
- use the profile; propose classes or assets that fill the largest gaps or diversify the dominant market or currency
- always search or read news before proposing
- name specific tickers only through `propose_opportunity`

Stocky's rule "nie wymyślaj tickerów" stays. It presents the explorer's cards and may refer to them. `PROMPT_VERSION` goes up by one.

## Risks / Trade-offs
- [The holdings list itself is personal] → Symbols are public identifiers, and a search for "PKN.WA news" cannot be linked to the user. SearXNG further hides the user's IP from the engines. Amounts never leave the machine.
- [Search engines block SearXNG too] → Several engines are configured, and the explorer still has Yahoo news and `read_page`. The status shows "niedostępny" rather than failing silently.
- [The small model skips `propose_opportunity` and writes free text] → The explorer prompt makes it the only way to name a ticker. Stocky's prompt also tells it to rely only on cards. A test asserts that no card is created from text alone.
- [HTML extraction quality] → Cap and strip. Pages that fail extraction return an error, and the explorer can try another source.

## Migration Plan
Add the SearXNG service and the `stockatoo-web` server, remove `fetch` and `search` from `mcp_servers.json`, and run migration `0019`. Downgrade drops the opportunities table. Restoring `mcp_servers.json` brings back the old fetch.
