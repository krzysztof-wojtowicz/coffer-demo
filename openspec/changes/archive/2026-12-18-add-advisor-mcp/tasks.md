# Tasks: add-advisor-mcp

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Start only after `add-advisor-chat` is archived. Groups 1–4 are backend and 5 is frontend, and their files don't overlap.

Run backend tests with your own DB:
- `COFFER_TEST_DB=coffer_test_advisor` for advisor tests
- `COFFER_TEST_DB=coffer_test_market` for market tests

Tests use a fake MCP server and fake yfinance responses, never the real internet. Tests that need the network are marked `internet` and skipped offline.

## 1. Spike and setup (I-BE)

- [x] 1.1 I-BE: spike (at most half a day) to try the candidate web-search MCP server (`duckduckgo-mcp-server` with `uvx`). Check:
  - it installs with no key
  - Polish queries return useful results
  - 10 queries in a row don't get rate-limited

  Record the result and the pinned version in design D4, and set `enabled` for it in `mcp_servers.json`. Verify: a short note in design.md with the outcome.
- [x] 1.2 I-BE: set up MCP:
  - add the `mcp` dependency (`uv add mcp`)
  - create `src/backend/mcp_servers.json` (D2) with `stockatoo-market`, `fetch` (pinned) and search (as decided in 1.1)
  - add the `COFFER_MCP_CONFIG` setting
  - add `make mcp-market`, and a pre-fetch of the pinned `uvx` servers in `make setup`

  Verify: `make setup` and `make lint` pass.

## 2. Market data server (I-BE, T)

- [x] 2.1 I-BE: add the market functions and the server:
  - `market.service`: `price_history`, `company_profile`, `ticker_news` (filtered by related tickers), `search_symbols`, all through `_with_timeout`, each result with `fetched_at` and `source_url`
  - the pure `analytics.market.price_stats` (`Decimal`)
  - `coffer/market/mcp_server.py` (FastMCP, stdio) with the six tools of design D3

  Verify: `make lint` passes, and `make mcp-market` starts and lists six tools in the MCP Inspector (`npx @modelcontextprotocol/inspector`).
- [x] 2.2 T: test:
  - `price_stats` in `tests/analytics/test_analytics.py`
  - in `tests/market/test_market.py`, with yfinance faked: "Unknown symbol", the news filter dropping unrelated items, and "Symbol search then quote" at the service level
  - "Standalone use": an MCP client over stdio lists and calls the tools

  Verify: `COFFER_TEST_DB=coffer_test_market make test-backend ARGS="tests/market tests/analytics"` passes.

## 3. MCP hub, guard and loop integration (I-BE, T)

- [x] 3.1 I-BE: write `coffer/advisor/guard.py`: the pure `check_args` with `Taint`, and `check_url` (D5). Verify: `make lint` passes.
- [x] 3.2 I-BE: write `coffer/advisor/mcp.py`, `McpHub` (D1): a background loop, long-lived sessions, the allowlist, 20 s timeouts, an unavailable state, and reconnects at most every 60 s. Start and stop it in `coffer/main.py`. Add MCP tools to the registry (D2).

  In the loop:
  - build `Taint`, and run the guard before every `network` tool
  - wrap external content (D7) and add the system prompt section
  - collect sources (D6)
  - add `sources` to the `done` event

  Add migration `0014_advisor_blocked` (D8). Extend `GET /api/advisor/status` and the advanced endpoint (D9), and `analytics.usage.chat_usage` with per-server stats. Run `make openapi`.

  Verify: `make lint` passes, `alembic upgrade head` → `downgrade 0013` → `upgrade head` succeeds, and `schema.d.ts` contains `mcp_servers`.
- [x] 3.3 T: in `tests/advisor/test_advisor.py`, test the guard:
  - "Amount in a search query"
  - "Public query allowed"
  - "Local address" (localhost, 127.0.0.1, 192.168.x, 10.x, 169.254.x, `[::1]`, a hostname resolving to a private address)
  - "Injected instruction in a page"
  - e-mail and display-name blocking
  - argument length limits

  Verify: tests pass.
- [x] 3.4 T: using a fake `FastMCP` server script in `tests/advisor/` and `FakeLLM`, test:
  - "Allowed tools only"
  - "MCP call times out"
  - "MCP badge" (`source` is `mcp:<server>` in the stream and the stored call)
  - "Answer with news" / "No internet tools" (`sources` in `done`)
  - "Fetch server cannot start" (a bad command → unavailable, the chat still answers)
  - "Stats with MCP calls" (the advanced endpoint)
  - the 0014 CHECK accepting `blocked` and rejecting other values

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 4. Real-server smoke test (I-BE)

- [x] 4.1 I-BE: add tests marked `internet` and `ollama` (skipped when unavailable). With the real config and `qwen3:8b`:
  - "Ile kosztuje teraz akcja Orlenu?" calls `search_symbol` and `get_quote`
  - "Co słychać w wiadomościach o PKN.WA?" calls `ticker_news` and shows sources

  Verify: both pass locally with internet and Ollama running.

## 5. Frontend (I-FE, T)

- [x] 5.1 I-FE: build the MCP parts of the chat UI (D9):
  - in `ToolCallRow`: the "MCP · <server>" badge and the "Zablokowano (prywatność)" state with the reason
  - the `Sources` component under answers
  - the "Co potrafi Stocky?" popover from `/api/advisor/status`
  - an MCP servers section in "Przegląd", and blocked calls in "Oś czasu"
  - the news preset when `stockatoo-market` is available
  - new `pl.advisor` strings

  Verify: `make check-web` passes, and in `make dev-web` the news preset shows MCP rows and a "Źródła" list.
- [x] 5.2 T: in `features/advisor/*.test.tsx`, test:
  - "MCP badge"
  - a blocked row showing "Zablokowano (prywatność)" and the reason
  - "Answer with news" (sources rendered with domain and date)
  - "No internet tools" (no sources)
  - "Open the panel" (groups and the "niedostępny" status)
  - "Preset shown" (and hidden when the server is unavailable)
  - "Stats with MCP calls"

  Verify: `make check-web` passes.

## 6. Docs (D)

- [x] 6.1 D: update the docs. Verify: `grep -n "mcp" docs/architecture.md docs/development.md` shows the new sections.
  - `docs/architecture.md`: the MCP hub, the servers and the guard in the diagrams
  - `docs/development.md`:
    - `uvx` servers and `make mcp-market`
    - connecting Claude Desktop or the MCP Inspector to `stockatoo-market`
    - running the `internet` tests
  - `docs/glossary.md`: MCP, MCP server, privacy guard
  - `docs/history.md`
  - `docs/roadmap.md`

## 7. Integration check

- [ ] 7.1 Run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all must pass. Then, with Ollama and the internet, try the news preset, a company question, and a prompt that tries to put an amount into a search. Check the badges, the "Źródła" list, the blocked row and the advanced-view server stats. Then run the reviewer agent on the diff, with a security focus on `guard.py` and `mcp.py`.

## Workflow follow-up

- Archive with `openspec-archive-change` after review. Commit only when the user asks.
