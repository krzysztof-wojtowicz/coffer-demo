# Design: add-advisor-chat

## Context

See proposal.md for the motivation; requirements are in `specs/advisor/spec.md`.

Current state that shapes the approach:

- **Stage 5 history.** The old assistant (removed in `remove-ai-agent`) ran six fixed actions through a JSON tool protocol, four LLM providers, rule-based fallbacks and a run trace, in about 5,000 lines. We keep its two best ideas: **code computes, the model narrates**, and a visible trace. We drop the fixed action catalog in favour of free chat, and drop hosted providers.
- **Ollama 0.40** runs locally on an M2 Pro with 16 GB. Native tool calling through `/api/chat` was checked on 2026-11-30:

  | Model | Tool call | Speed | Context | Notes |
  |---|---|---|---|---|
  | `qwen3:8b` | correct | ~30 tok/s | 40k | |
  | `qwen3.5:9b` | correct | ~19 tok/s | 256k | |
  | `qwen3:4b` | correct | | | ignored `think: false` and wrote about 1,400 tokens of reasoning |
  | `gemma3:4b` | not supported | | | |

  `/api/show` reports `capabilities` (`tools`, `thinking`).
- **Backend:** sync FastAPI `def` endpoints with SQLAlchemy sessions. Earlier reviews found a DB connection held during an LLM call, so that must not come back. There is no SSE code yet. `BodySizeLimitMiddleware` only limits requests, and there is no GZip middleware that would buffer a stream. Vite proxies `/api` to `:8000`.
- **Hard rules:** money totals only in `coffer.analytics`; modules talk only through `service.py`; every user table has `user_id … ON DELETE CASCADE`; JSONB only for documents read as a whole, never for anything filtered or summed (`docs/data-model.md` §3).
- **Data the tools need** is already in the services:
  - `budget.service.month_summary`, `month_summaries`, `trend`, `net_worth`
  - `portfolio.service.summary` (positions)
  - `profile.service.get` and `target`
  - `transactions.service.list_views` (no descriptions)
  - `market.service.stored_quotes`

## Goals / Non-Goals

**Goals:**
- A small, readable agent loop on Ollama's native tool calling, with no agent framework.
- One **tool registry**. `add-advisor-mcp` (MCP and internet tools), the future knowledge base (`search_knowledge`) and future write tools plug into it without changing the loop.
- Everything needed for "Zaawansowane" is stored as it happens, so nothing has to be reconstructed later.
- Tests never need Ollama.

**Non-Goals:**
- Multi-process deployment. The single-answer lock lives in process memory (see D9).
- Validating numbers in Stocky's text after the fact.
- Generic multi-provider support. The LLM client has a narrow interface, so another provider could be added later, but only Ollama is built.

## Decisions

### D1. Module `coffer.advisor`
Files:
- `api.py`: thin router
- `service.py`: chats CRUD, the send flow, the advanced view
- `models.py`, `schemas.py`
- `llm.py`: Ollama client and the `LLM` protocol
- `loop.py`: the agent loop
- `tools.py`: the registry and the built-in tools
- `snapshot.py`: the financial snapshot
- `prompt.py`: the system prompt and `PROMPT_VERSION`
- `runs.py`: the active-run registry

`advisor` calls other modules only through their `service.py` and the public `analytics` dataclasses. A new import-linter contract states that no module imports `coffer.advisor` (only `coffer.main` registers its router).

### D2. Ollama native tool calling over HTTP
`llm.py` calls `POST {COFFER_OLLAMA_URL}/api/chat` with `httpx` (already a dependency), `stream: true`, and these fields:
- `tools` (JSON schemas from the registry)
- `think` (the chat's setting; only sent when the model supports thinking)
- `options.num_ctx` (`COFFER_OLLAMA_NUM_CTX`, default 16384)
- `keep_alive` ("10m")

The client reads NDJSON chunks and yields `thinking` and `content` deltas. From the final chunk it collects the tool calls and the statistics: `prompt_eval_count`, `eval_count`, `total_duration`, `load_duration`, `eval_duration`. The model list comes from `/api/tags` plus `/api/show`, filtered to `"tools" in capabilities` and cached for 60 s.

`LLM` is a `Protocol` with one method, `chat(request) -> Iterator[Chunk]`. `FakeLLM` scripts chunks for tests.

*Alternatives:*
- **The old JSON `call_tool`/`final` protocol.** Not needed: native tool calls work on the target models and are what they were trained for.
- **Ollama's OpenAI-compatible endpoint.** It loses `think` and the timing statistics that the advanced view shows.
- **LangChain or LlamaIndex.** Heavy, they hide the raw exchange the advanced view must show, and the loop is about 100 lines.

### D3. The agent loop
`loop.run(ctx, llm, registry, messages, settings)` is a generator of events. Each round is one LLM call:
1. Stream the call and forward the `thinking` and `text` deltas.
2. When the call ends, store it in `advisor_llm_calls`.
3. If it returned tool calls, run each one in order, emit `tool_call` and `tool_result`, append the assistant message and the `role: "tool"` results, then go to the next round.
4. If it returned text only, the answer is done.

There are at most `COFFER_ADVISOR_MAX_TOOL_ROUNDS` (6) rounds with tools. After them, one more call is made **without** `tools`, with a system note asking for the final answer.

The cancel flag (D9) is checked between chunks and before each tool. When it is set, the HTTP stream is closed and the loop ends with status `stopped`. Defensively, `<think>…</think>` blocks that a model leaks into `content` are moved to `thinking` (this was seen with `qwen3:4b`).

### D4. Tool registry
Each tool is described by:
- `Tool(name, label_pl, description, params: type[BaseModel], run: Callable[[ToolContext, BaseModel], dict], source="builtin")`

The JSON schema comes from the Pydantic model, which also validates the arguments; invalid ones become an error result. `ToolContext` holds `user_id`, `today`, and a session factory. Results are JSON with `Decimal` as strings. A result over 8,000 characters is cut, with `"truncated": true`.

| Tool | Polish label | Source |
|---|---|---|
| `get_month_summary(month)` | Sprawdzam podsumowanie miesiąca | `budget.service.month_summary` |
| `spending_by_category(from_month, to_month)` | Liczę wydatki według kategorii | `budget.service.month_summaries` + new `analytics.spending.category_breakdown` (totals per category and month, change vs. the previous month) |
| `search_transactions(text?, category?, date_from?, date_to?, limit≤50)` | Szukam transakcji | new `transactions.service.search` (date, amount, description, category; no ids) |
| `get_portfolio()` | Przeglądam portfel | `portfolio.service` summary from stored quotes only (no network, no cache writes) positions, plus the gap from target |
| `get_profile()` | Sprawdzam profil inwestycyjny | `profile.service.get` + `target` |
| `get_quote(symbol)` | Sprawdzam notowanie | `market.service.stored_quotes` (cache only, with `as_of`; live fetch comes with `add-advisor-mcp`) |
| `calculate(expression)` | Liczę | new `analytics.calc.evaluate` |
| `savings_plan(goal, months, annual_rate_pct?, start_amount?)` | Planuję oszczędzanie | new `analytics.planning.savings_plan` |

`analytics.calc.evaluate` is a safe `ast`-based `Decimal` evaluator. It allows `+ - * / ** ( )`, unary minus and `%` as percent. The exponent is at most 1000 and the input at most 200 characters; there are no names and no calls.

Every tool takes a fresh short DB session and filters by `ctx.user_id`. A later `writes: bool` flag on `Tool` is the hook for write tools; none exist now.

### D5. Snapshot plus tools, not RAG
At the start of each answer, `snapshot.build(db, user_id, today)` renders compact Polish-labelled Markdown of about 1–2k tokens: date, profile and target, last full month, net worth, top 10 positions with gap from target (valued from stored quotes only; the advisor never fetches quotes or writes the quote cache). Only today's stored quotes count, so before quotes have been refreshed that day (by opening Portfolio or `make prices`), positions fall back to manual value or cost and are marked as not market-priced; this can differ from the Summary page. It is added to the system prompt.

*Alternatives:*
- **Vector RAG over transactions.** It retrieves the top-k similar rows, but most questions need aggregates, which would come out wrong. The data is also small (even 5 years is about 3,000 rows), and descriptions like "BIEDRONKA 1234" carry little meaning.
- **Tools only, no snapshot.** Small models often skip tool calls, and every answer would start with 3–4 calls.
- **Dumping all data into the prompt.** Doesn't fit, and leads to the same aggregation errors.

RAG is planned for a static **knowledge base** of Polish regulations and taxes (roadmap). It will be one more tool, `search_knowledge`, in this registry.

### D6. System prompt
The prompt is Polish. It covers:
- the persona: Stocky, a friendly cockatoo, concise
- "take numbers only from tools or the snapshot; use `calculate` for arithmetic"
- name the month or date the numbers refer to
- add a short "not investment advice" note whenever recommending assets
- you can't change data, so tell the user where in the app to do it
- say so when data is missing

`PROMPT_VERSION` is stored with every LLM call.

### D7. Streaming transport
One endpoint creates a chat when needed and streams the answer. This way an empty chat is never saved, even when sending fails.

`POST /api/advisor/messages` takes `{chat_id: int | null, content, model?, thinking?}` and responds with `text/event-stream`. It uses a `StreamingResponse` over a sync generator, with `Cache-Control: no-cache` and `X-Accel-Buffering: no`. Events:

- `chat` `{chat_id, title}`
- `user_message` `{id}`
- `thinking` `{delta}`
- `text` `{delta}`
- `tool_call` `{call_id, name, label, args, source}`
- `tool_result` `{call_id, status, duration_ms, result}`
- `done` `{message_id, status, usage}`
- `error` `{message}`
- a keepalive comment every 15 s

Validation (422), the busy check (409), the offline check (503) and the chat-ownership check (404) happen **before** the stream starts, so they are plain JSON errors.

The frontend reads the stream with `fetch` and a `ReadableStream` reader in `lib/sse.ts`. `EventSource` can't POST.

Other endpoints:
- `GET /api/advisor/status`
- `GET /api/advisor/chats`
- `GET|PATCH|DELETE /api/advisor/chats/{id}`
- `POST /api/advisor/chats/{id}/stop` (204 for the user's own chat, also when nothing runs; 404 for a missing or another user's chat)
- `GET /api/advisor/chats/{id}/advanced`

### D8. No DB connection held during LLM calls
The generator does not use the request's `get_db` session; FastAPI's handling of yield dependencies around streaming responses is version-dependent. It opens short sessions from the session factory:
1. Before streaming: insert the user message and an assistant message with status `streaming`, build the snapshot, load the history, commit, close.
2. Each tool call: its own session.
3. After each LLM call: insert its `advisor_llm_calls` row.
4. In `finally`: set the assistant message's content, thinking, status and `updated_at` on the chat.

A client disconnect (`GeneratorExit`) ends as `stopped`.

### D9. One answer per user, and stop
`runs.py` keeps a process-local `dict[user_id, RunHandle(chat_id, cancel: Event)]` under a lock. Registering when one exists → 409. `stop` sets the event when the chat matches. The loop reads the LLM stream in a worker thread and polls it every 0.25 s while checking the event, so a stop ends the answer within about a second even when Ollama sends nothing (Ollama may keep computing until the worker's next chunk or read timeout). On startup, assistant messages still `streaming` (left by a crash) are marked `failed`. The app runs as one uvicorn process locally, so this is enough; the limitation is written down.

### D10. Data model (migration `0013_advisor`)
All tables have `user_id … ON DELETE CASCADE` (§3 rule 6), and child rows also cascade from their parent.

- `advisor_chats`:
  - columns: `id`, `user_id`, `title varchar(80)`, `model varchar(100)`, `thinking bool default false`, `created_at`, `updated_at`
  - index: `ix_advisor_chats_user_id_updated_at` (the sidebar list)
- `advisor_messages`:
  - columns: `id`, `user_id`, `chat_id`, `seq int`, `role varchar(16)`, `content text`, `thinking text null`, `status varchar(16)`, `created_at`
  - CHECK: `role IN ('user','assistant')`
  - CHECK: `status IN ('complete','streaming','stopped','failed')`
  - unique `(chat_id, seq)`
- `advisor_tool_calls`:
  - columns: `id`, `user_id`, `chat_id`, `message_id`, `llm_call_id`, `call_id varchar(64)`, `name varchar(100)`, `source varchar(100)` (`builtin`, later `mcp:<server>`), `args jsonb`, `result jsonb`, `status varchar(16)`, `duration_ms int`, `text_offset int`, `created_at`
  - CHECK: `status IN ('ok','error')`
  - It is a table, not JSONB on the message, because the advanced view counts and groups tool calls (rule 9). `text_offset` is the length of the message's text when the call started, so the UI renders the row in place.
- `advisor_llm_calls`:
  - columns: `id`, `user_id`, `chat_id`, `message_id`, `seq int`, `model`, `prompt_version`, `request jsonb`, `response jsonb`, `prompt_tokens int`, `completion_tokens int`, `total_ms`, `load_ms`, `eval_ms`, `status`, `created_at`
  - `request` and `response` are documents read as a whole, so JSONB is allowed.

**History sent to the LLM** holds only the final text of earlier user and assistant messages, not earlier tool exchanges. The current snapshot is fresher than old tool results, and the context stays small. Within the running answer, the full tool exchange is included.

**Trimming:** tokens are estimated as `len(text) / 3.5`. The oldest turn pairs are dropped until the request fits `num_ctx` minus 2,048 for the answer.

### D11. Usage totals in analytics
`analytics.usage.chat_usage(calls, tool_calls)` is a pure function over plain dataclasses. It returns token sums, durations, tok/s (`eval_count / eval_ms`), models used, and calls per tool and source. These are not money, but keeping all totals in `analytics` follows the rule literally and makes them unit-testable.

### D12. Frontend
- **Routes:** `/doradca`, `/doradca/:chatId`, and `/doradca/:chatId/zaawansowane`. The pages use the same main column width as the rest of the app; the chat fills the viewport height within it. The sidebar is built from the shared `Card`, the model picker uses the transactions filter picker, and the thinking toggle uses a themed `ui/Checkbox`.
- **`features/advisor/` components:**
  - `AdvisorPage`
  - `ChatSidebar` (date groups, a "Zaawansowane" icon button and a "…" menu for rename and delete on each entry)
  - `ChatView`
  - `MessageList`
  - `AssistantMessage` (splits text at the tool calls' `text_offset`s)
  - `ToolCallRow` (collapsible; shows label, short args, a spinner or ✓ or ✗, and the duration)
  - `ThinkingBlock`
  - `Composer` (Enter sends, Shift+Enter adds a new line, "Zatrzymaj" while running)
  - `PresetQuestions`
  - `ModelPicker` with the thinking toggle
  - `OfflineBanner`
  - `AdvancedView` with tabs "Przegląd", "Oś czasu" and "Surowe" (pretty JSON in `<pre>`, a copy button)
- **Data and state:** queries go in `features/advisor/queries.ts`. The `useAdvisorStream` hook keeps the in-flight message in local state and invalidates the chat queries on `done`.
- **Stocky:** `StockyAvatar` wraps `Logo` with an `animated` prop. The crest rects bob in sequence with CSS keyframes, and stay still under `prefers-reduced-motion`.
- **Markdown:** small models answer in Markdown, so answers are rendered with `react-markdown` + `remark-gfm` (new frontend dependencies). Raw HTML stays disabled, which is the library's default.
- **Theme:** existing tokens only. Stocky's bubbles use `surface`, the user's use `accent-soft`, and tool rows `surface-2` with `font-mono` args.

### D13. Settings
In `core/config.py`:

| Setting | Default |
|---|---|
| `COFFER_OLLAMA_URL` | `http://localhost:11434` |
| `COFFER_OLLAMA_MODEL` | `qwen3:8b` |
| `COFFER_OLLAMA_NUM_CTX` | `16384` |
| `COFFER_OLLAMA_TIMEOUT_S` | `120` (idle read timeout per call) |
| `COFFER_ADVISOR_MAX_TOOL_ROUNDS` | `6` |

### D14. Testing
- **Backend:** `tests/advisor/test_advisor.py` uses `FakeLLM` through a dependency override. It covers the spec scenarios: isolation, 409, 422, 503, stop, the failure path, tool errors, the round limit, snapshot contents, the privacy check on stored requests, and cascade on account deletion.
- **Analytics:** `category_breakdown`, `calc`, `savings_plan` and `chat_usage` get tests in `tests/analytics/test_analytics.py`.
- **Ollama smoke test:** one test marked `ollama`, skipped when Ollama is unreachable, runs a real round trip with `qwen3:8b`.
- **Frontend:** vitest for the SSE parser, text splitting at tool offsets, presets, the offline banner and the tool row.

## Risks / Trade-offs

- **[Small models get numbers or Polish wrong]** → Numbers come from tools as exact strings, the prompt forbids arithmetic, and `calculate` exists. The spec only promises exact tool results. Whether the model quotes them faithfully is checked by hand with `qwen3:8b`, and the advanced view makes mistakes visible.
- **[Prompt injection through imported transaction descriptions]** → In this change all tools are read-only and nothing reaches the internet, so an injected instruction can only change the text of an answer. `add-advisor-mcp` must treat this as a real exfiltration risk (internet tools could carry data out).
- **[First call is slow while the model loads (5–10 s)]** → `keep_alive` of 10 minutes; the UI shows the animated avatar from the first byte; `load_ms` is shown in the advanced view.
- **[Raw requests grow with chat length]** → Each LLM call stores its full request, so storage grows with the square of the chat length. That's acceptable locally, and deleting a chat removes them.
- **[In-memory run registry]** → Correct only with one API process. Documented; a DB-based lock would be needed for multiple workers.
- **[RAM on a 16 GB machine]** → `qwen3:8b` with 16k context fits; `qwen3.5:9b` is slower. The picker shows every tool-capable model, and the default is the fast one.

## Migration Plan

Migration `0013_advisor` creates four new tables and changes no existing data. Rollback: `alembic downgrade 0012`, which drops the four tables and loses the chats. The app works without Ollama; the advisor page shows its offline state.

## Open Questions

- Should the sidebar get a search box? It can be added later without changing this design.
