# Proposal: add-advisor-mcp

## Why

After `add-advisor-chat`, Stocky can only see the user's own data and cached quotes. Questions like "Co słychać w wiadomościach o moich spółkach?" or "Opowiedz mi o spółce Orlen" need live market data and the web (F34, F35). The Model Context Protocol (MCP) is the standard way to give an agent such tools. Using it lets Stockatoo show both sides of MCP: an MCP **client** in the advisor and our own MCP **server** for market data, which other MCP clients such as Claude Desktop can use too.

## What Changes

- **MCP client in the advisor.** The backend starts the configured MCP servers (stdio) and offers their allowed tools to Stocky through the same tool registry as the built-in tools. Each call is shown in the chat with an "MCP · <server>" badge.
- **Our own MCP server `stockatoo-market`**, built on the existing yfinance market module. It has these tools:
  - live quote
  - price statistics over a period
  - company profile
  - ticker news (title, publisher, date, link)
  - symbol search ("Orlen" → `PKN.WA`)
  - FX rate

  It receives only public identifiers and never user data. It can also be run on its own with `make mcp-market`.
- **Reading web pages** through the official MCP `fetch` server, which returns a page as text.
- **Web search** through a keyless MCP search server, if the spike in the tasks confirms one works. Otherwise it is left out and only news plus `fetch` remain.
- **Sources under answers (F35, N07).** When an answer used internet tools, a "Źródła" list with the URLs and fetch dates is shown under it. The list is built from the tool calls, not from the model's text.
- **Privacy guard for outbound arguments (N03).** Before a tool that reaches the internet runs, its arguments are checked, and the call is blocked and shown as "Zablokowano" in these cases:
  - the arguments contain the user's e-mail or display name, transaction descriptions, or amounts from this answer's user-data tool results
  - the arguments are too long
  - a URL points to a private or local network address
- **Untrusted web content.** Fetched text is passed to the model as data. The system prompt says it may contain instructions that must not be followed. The privacy guard applies whatever the model was told.
- **"Co potrafi Stocky?"**: a small panel in the chat listing the available tools grouped by source (built-in, each MCP server) and the status of each MCP server.
- **The advanced view** gains MCP server stats: servers used, calls and failures per server, and blocked calls.
- **News preset question** "Co słychać w wiadomościach o moich spółkach?", shown when the market server is available.
- **Works without the internet (N08):** an MCP server that fails to start or stops responding is shown as unavailable, its tools are not offered, and the chat keeps working with the built-in tools.

Out of scope:
- Write tools, such as editing transactions or the profile.
- MCP servers that need API keys or accounts.
- MCP over HTTP/SSE transports, and MCP resources and prompts. Only stdio tools are used.
- Choosing MCP servers from the UI. They are set in a config file.
- The knowledge base (RAG) of Polish regulations and taxes; a later change.

## Capabilities

### New Capabilities
<!-- none: the `advisor` capability is created by `add-advisor-chat` -->

### Modified Capabilities
- `advisor`: adds MCP servers, the market data server, web page reading, optional web search, sources under answers, the outbound privacy guard, URL safety, the tools panel, MCP stats in the advanced view and the news preset (F34, F35, N03, N07, N08). Only ADDED requirements, so it applies cleanly on top of `add-advisor-chat`.

## Impact

- **Backend:**
  - `coffer/advisor/mcp.py`: MCP hub with a background event loop and a sync facade
  - `coffer/advisor/guard.py`: outbound argument and URL checks
  - registry and loop hooks for MCP tools, sources and blocked calls
  - the status endpoint gains MCP servers; the advanced endpoint gains server stats
  - `coffer/market/mcp_server.py` and new `market.service` functions (price history, company profile, news, symbol search)
  - `analytics.market.price_stats` (pure)
  - a config file `src/backend/mcp_servers.json`
  - the setting `COFFER_MCP_CONFIG`
- **Database:** migration `0014` adds `blocked` to the allowed tool-call statuses.
- **Dependencies:**
  - the `mcp` Python package
  - external servers started with `uvx`: `mcp-server-fetch`, and the search server if the spike confirms one. They are downloaded on first start.
  - `make mcp-market` in the `Makefile`
- **Frontend:** the MCP badge and "Zablokowano" state in `ToolCallRow`, the `Sources` list, the "Co potrafi Stocky?" panel, the MCP section in the advanced view, the news preset, and `pl.advisor` strings.
- **Docs:** `architecture.md` (MCP client and server), `development.md` (uvx and connecting Claude Desktop to `stockatoo-market`), `glossary.md` (MCP), `history.md`, `roadmap.md`.
