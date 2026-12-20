# Roadmap

What's left. Planned work with a spec lives in [`openspec/changes/`](../openspec/changes) (`openspec list`); this page is the backlog of ideas that don't have a change yet. To start one, create a change with the `openspec-propose` skill.

## Active changes
| Change | Summary |
|---|---|
| `add-advisor-chat` | Done (archived 2026-11-30). "Doradca" tab: chat with Stocky on a local LLM (Ollama), read-only data tools shown in the chat, saved chats, "Zaawansowane" view with raw LLM exchanges, preset questions (F31–F33, F36–F38, N03, N08) |
| `add-analyst-sandbox` | Done. The analyst draws charts by running Python in a Docker sandbox (no network, read-only, hard limits); PNGs stored in `advisor_charts` (N08, threat model D9) |
| `add-advisor-mcp` | Done (archived 2026-12-18). MCP client, our own `stockatoo-market` MCP server, web page reading, sources under answers, privacy guard for outbound tool arguments (F34, F35, N07). Web search is disabled (see the backlog) |

## Parked changes
In [`openspec/parked/`](../openspec/parked); move one back to `openspec/changes/` to resume.

| Change | Summary |
|---|---|
| `add-transaction-server-filtering` | Server-side filters, sorting and paging of transactions (breaking response shape) |
| `improve-ui-kit-accessibility` | Keyboard and ARIA support in `Select`, `DatePicker`, `ConfirmDialog`, popover |
| `add-net-worth-history` | Monthly cash-balance chart on the summary page |
| `add-e2e-playwright` | Browser tests of key flows (after the filtering change) |

## Backlog
**Product (priority C, from the requirements)**
- F09: export all user data to CSV (also the "export before deleting the account" path).
- F16: store savings goals (not implemented).
- F18: forecast the month-end balance.
**Advisor (Stocky)**
- **Legal knowledge, follow-ups** (the base itself is built, see [development.md](development.md)): add treasury bonds, crypto taxation and a PIT-38 guide; add later amendments the corpus lacks (for example the PIT changes from 2027-01-01 made by the OKI act); one version per act today.
- **Yearly corpus review:** every January, and after any act is amended, check ISAP for new consolidated texts of the four acts (IKE/IKZE limits change yearly), add them to `data/knowledge/manifest.toml` and run `make knowledge`.
- **Web search:** the `search` entry (`duckduckgo-mcp-server`) is `enabled: false` because DuckDuckGo answered every request with bot detection. Needs another provider (e.g. a key-based API or SearXNG).
- **Our own fetch tool:** connects to the address the guard checked and checks every redirect; closes the redirect and DNS-rebinding gaps of `mcp-server-fetch` ([architecture.md](architecture.md) §4).
- **Guard follow-ups:** taint amounts that earlier replies in the chat history copied from tools; count blocked calls in the per-tool failures of the advanced view (they now show only per server).
- **Write tools:** let Stocky propose changes (re-categorise transactions, update the investment profile) that the user confirms before they are applied.
- Validating every number in Stocky's text against tool results.
- Duplicate warning when adding or editing a transaction manually.
- Real bank CSV formats (as configuration, not classes).

**Data model** ([data-model.md](data-model.md) §4)
- Naming conventions and a cascade schema test.
- Transaction integrity: category `code`, CHECKs, indexes.
- A shared asset-class vocabulary and `numeric(20,8)` unit prices.
- Multi-currency transactions (`fx_rates`, `user_settings`).
- Retention purge job.

**Security follow-ups** ([history.md](history.md#open-follow-ups-from-reviews))
- Decide the policy for requests with no `Origin` header.

**Release**
- Decide on hosting again once the refactoring is done (the previous Vercel + Render + Neon setup was removed; see [history.md](history.md)).
