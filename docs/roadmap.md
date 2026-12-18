# Roadmap

What's left. Planned work with a spec lives in [`openspec/changes/`](../openspec/changes) (`openspec list`); this page is the backlog of ideas that don't have a change yet. To start one, create a change with the `openspec-propose` skill.

## Active changes
| Change | Summary |
|---|---|
| `add-advisor-chat` | Done (archived 2026-11-30). "Doradca" tab: chat with Stocky on a local LLM (Ollama), read-only data tools shown in the chat, saved chats, "Zaawansowane" view with raw LLM exchanges, preset questions (F31–F33, F36–F38, N03, N08) |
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
- **Knowledge base of Polish regulations and taxes (RAG):** curated sources (the PIT act including the 19% capital-gains tax, the IKE/IKZE act, treasury bonds, crypto taxation, a PIT-38 guide) split by article and embedded with a multilingual model through Ollama (e.g. `bge-m3`; `nomic-embed-text` is weak in Polish). Stored in pgvector (Compose image `pgvector/pgvector:pg16`) with source, article and effective date, and exposed as one more advisor tool, `search_knowledge`, whose answers cite the act and its version date. Rules change yearly (IKE/IKZE limits), so each passage needs an effective date and a refresh path. RAG is meant for this text corpus, not for the user's own data; see the archived `add-advisor-chat` design D5.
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
