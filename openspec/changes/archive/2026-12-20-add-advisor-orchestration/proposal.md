# Proposal

## Why
Stocky is one agent that gets up to 16 tools at once (9 built-in plus up to 7 MCP) on an 8–9B local model. The more tools it sees, the worse it picks them, and every call carries the full snapshot whether it needs it or not. The planned features (an analyst that runs code, a legal advisor with a knowledge base, an explorer that finds opportunities) would push that to 20+ tools and three very different prompts. Splitting Stocky into a coordinator and specialists keeps each LLM call small and focused. It also enforces the privacy boundary by construction: a specialist cannot leak what it never sees.

## What Changes
- **Stocky becomes the coordinator.** It talks to the user, answers simple questions itself, and delegates a task to a specialist by calling it like a tool. It then writes the final answer from the specialist's report.
- **Two specialists in this change**, made from today's tools without new behaviour:
  - **Analityk** gets the snapshot and the user-data tools (month summary, spending, transaction search, portfolio, profile, calculator, savings plan, `portfolio_insights`). It has no network tools.
  - **Eksplorator** gets the market and web tools (the `stockatoo-market` MCP server, page reading). It gets no user data; it sees only the task text Stocky writes, and that text goes through the outbound privacy guard.

  The legal advisor and the sandbox come in later changes and plug into the same mechanism.
- **One model for everything.** Every specialist uses the chat's model, so nothing is reloaded mid-answer (16 GB machines fit one 8–9B model). The default model stays `qwen3:8b` (faster, and no 7.6 GB download for the team); `qwen3.5:9b` remains selectable. Latency gate: answers without delegation under 60 s, with delegation under 90 s.
- **Delegation shown in the chat.** A delegation appears as an expandable row ("Analityk analizuje dane…"), and the specialist's tool calls are nested in it. Saved chats show the same.
- **Limits.** At most 3 delegations per answer, and at most 4 tool rounds per specialist. Stocky gets a final round without tools.
- **Advanced view and tools panel** group calls and tools by specialist.
- **Spike first.** Before building it, measure delegation accuracy and latency of `qwen3.5:9b` on 10 test questions. The result goes into design.md, and the prompts or limits are tuned to it.

Out of scope:
- New specialists (legal advisor: `add-legal-knowledge`; sandbox: `add-analyst-sandbox`; opportunities and the anonymised portfolio profile: `add-explorer-opportunities`).
- Specialists calling each other, or several specialists in parallel.
- Different models per specialist.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `advisor`: adds the coordinator and specialists, delegation rows and limits. Modifies the financial snapshot (only Stocky's and the analyst's calls carry it), model choice (new default), tool-call limits (per specialist), the tools panel and the advanced view (grouped by specialist) (F31–F33, F36–F38, N03, N08).

## Impact
- Backend `coffer.advisor`:
  - a specialist registry: prompt, tool subset and snapshot or no snapshot
  - `loop.run` reused recursively for a specialist, with events tagged by specialist
  - prompts split per role
  - migration `0016` adds `specialist` and a parent link to the tool-call and LLM-call tables (reversible, defaults keep old rows valid)
- API: SSE events and the advanced-view schema gain a `specialist` field and nesting. Regenerate `openapi.json` and `schema.d.ts`.
- Frontend `features/advisor`: nested delegation rows, the tools panel and advanced-view grouping, Polish labels.
- Config: `COFFER_OLLAMA_MODEL` default `qwen3:8b` (unchanged); `.env.example` and docs.
- Latency: an answer with one delegation takes ~20–40 s on an M2 Pro (measured ~28 tok/s). The spike confirms or corrects this.
