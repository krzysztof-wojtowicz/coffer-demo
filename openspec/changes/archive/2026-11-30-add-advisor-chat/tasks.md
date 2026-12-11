# Tasks: add-advisor-chat

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Groups 1–4 are backend and 5–7 are frontend, and their files don't overlap. The frontend can start group 5 at once, using the event and endpoint shapes in design D7. It switches to the generated types once 4.3 has run `make openapi`.

Run backend tests with your own DB:
- `COFFER_TEST_DB=coffer_test_advisor` for advisor tests
- `COFFER_TEST_DB=coffer_test_analytics` for analytics tests

No test may need a running Ollama, except the one test marked `ollama`.

## 1. Analytics for the advisor (I-BE, T)

- [x] 1.1 I-BE: add these pure analytics functions (design D4, D11):
  - `coffer/analytics/spending.py` with `category_breakdown(summaries)`: per-category totals for each month and the change vs. the previous month
  - `calc.py` with `evaluate(expression) -> Decimal`: safe `ast` evaluator, limits as in D4, raises `ValueError` on invalid input
  - `planning.py` with `savings_plan(goal, months, annual_rate_pct=None, start_amount=0)`: monthly amount, rounded with `quantize`
  - `usage.py` with `chat_usage(calls, tool_calls)`

  Verify: `make lint` passes.
- [x] 1.2 T: in `tests/analytics/test_analytics.py`, cover:
  - category breakdown totals equal `month_summary` totals to the grosz
  - `evaluate("12500 * 0.19") == Decimal("2375.00")`, and rejected inputs: names, calls, a huge exponent, more than 200 characters
  - savings plan for 20,000 PLN over 24 months, with and without interest
  - `chat_usage` sums and per-tool counts

  Verify: `COFFER_TEST_DB=coffer_test_analytics make test-backend ARGS="tests/analytics"` passes.

## 2. Data model and settings (I-BE, T)

- [x] 2.1 I-BE: create `coffer/advisor/models.py` with the four tables from design D10 (named constraints, CHECKs in `__table_args__`, `user_id` cascades), and migration `alembic/versions/0013_advisor.py`. Add the `COFFER_OLLAMA_*` and `COFFER_ADVISOR_*` settings (D13) to `core/config.py`, and an import-linter contract in `pyproject.toml` that no module imports `coffer.advisor`. Verify, in `src/backend`:
  - `uv run alembic heads` shows one head
  - `alembic upgrade head`, then `alembic check` with no drift
  - `alembic downgrade 0012`, then `alembic upgrade head` both succeed
  - `make lint` passes
- [x] 2.2 T: in `tests/advisor/test_advisor.py`, write a negative test for each CHECK (`role`, both `status` columns). In `tests/accounts/test_accounts.py`, add the scenario "Advisor chats deleted with the account": no rows remain in any of the four tables. Verify: both test files pass with their own test DBs.

## 3. LLM client, tools, snapshot and loop (I-BE, T)

- [x] 3.1 I-BE: write `coffer/advisor/llm.py`, `transactions/service.py` `search`, and `coffer/advisor/tools.py`:
  - `llm.py`: the `LLM` protocol, `OllamaLLM` (streaming `/api/chat`, the model list filtered to tool-capable models, a 60 s cache, `<think>` stripping) and `FakeLLM` (scripted chunks) (D2, D3)
  - `transactions/service.py`: `search(db, user_id, text, category, date_from, date_to, limit)`, returning rows without ids
  - `tools.py`: the registry and the eight built-in tools with Polish labels (D4)

  Verify: `make lint` passes.
- [x] 3.2 I-BE: write `coffer/advisor/snapshot.py`, `prompt.py` (`PROMPT_VERSION`) and `loop.py`. The loop is the generator of D3, with the round limit, a final call without tools, error results for invalid or unknown tools, and cancel checks. Verify: `make lint` passes.
- [x] 3.3 T: using `FakeLLM`, test the spec scenarios:
  - "Spending question uses a tool" (the tool result equals the Summary totals)
  - "Data stays unchanged"
  - "Tool isolation"
  - "Calculator"
  - "Invalid arguments"
  - "Too many rounds"
  - "New user with no data"
  - "Question answered from the snapshot"
  - "Prompt contents": no e-mail, session token or ids in stored requests

  Add the test marked `ollama` (skipped when Ollama is unreachable) for one real round trip with the default model. Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 4. API and streaming (I-BE, T)

- [x] 4.1 I-BE: write `coffer/advisor/runs.py`: the per-user run registry with a cancel event (D9), and marking `streaming` messages as `failed` on startup.
- [x] 4.2 I-BE: write `coffer/advisor/schemas.py`, `service.py` and `api.py`:
  - the endpoints in design D7
  - the SSE generator with short-lived sessions (D8)
  - title rules
  - 404 / 409 / 422 / 503 checked before streaming
  - Polish error messages from the spec

  Register the router in `coffer/main.py`. Verify: `make lint` passes, and `curl -N` against `make dev-api` with Ollama running streams `text` events.
- [x] 4.3 I-BE: run `make openapi` and commit the regenerated `openapi.json` and `schema.d.ts`. Verify: `schema.d.ts` contains `/api/advisor/messages`.
- [x] 4.4 T: with `FakeLLM` via a dependency override, test:
  - "Chat appears after the first message"
  - "Empty new chat is not saved" (no chat after a 422 or 503)
  - "Rename and delete"
  - "Isolation" (404 on every chat endpoint)
  - "Long first message"
  - "Blank rename"
  - "Message too long"
  - "Second message during an answer" (409)
  - "Stop mid-answer" (status `stopped`, partial text kept)
  - "Ollama stops mid-answer" (status `failed`)
  - "Ollama not running" (503)
  - "No tool-capable model installed"
  - "Change model mid-chat"
  - "Stats after an answer with tools" (the advanced endpoint)
  - "Very long chat" (trimmed request still has the system prompt, the snapshot and the new message)

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 5. Frontend foundation (I-FE, T)

- [x] 5.1 I-FE: set up the advisor's frontend foundation:
  - add `react-markdown` and `remark-gfm`
  - the "Doradca" nav link after "Portfel" in `components/Layout.tsx`, with the same page width as the other pages
  - routes in `App.tsx`
  - the `pl.advisor` strings (all Polish texts from the spec)
  - `StockyAvatar` (`Logo` with an `animated` crest that respects `prefers-reduced-motion`)
  - the stream reader `lib/sse.ts`
  - `features/advisor/queries.ts` and the `useAdvisorStream` hook (D12)

  Verify: `make check-web` passes.
- [x] 5.2 T: test the SSE parser (events split across chunks, keepalive comments ignored). Extend `Layout.test.tsx` for the "Doradca" link and "Open the advisor". Verify: `make check-web` passes.

## 6. Chat UI (I-FE, T)

- [x] 6.1 I-FE: build the chat UI from design D12, using theme tokens only:
  - `AdvisorPage`
  - `ChatSidebar` (date groups, rename/delete menu, "Zaawansowane" button)
  - `ChatView`
  - `MessageList`
  - `AssistantMessage` (Markdown, text split at tool offsets)
  - `ToolCallRow`
  - `ThinkingBlock`
  - `Composer` (Enter / Shift+Enter, "Zatrzymaj")
  - `PresetQuestions` with the six presets
  - `ModelPicker` with the thinking toggle shown only for thinking models
  - `OfflineBanner`
  - the "Nie znaleziono czatu." state
  - the disclaimer below the input

  Verify: `make check-web` passes, and in `make dev-web` with Ollama running, a preset question streams an answer with a visible tool row.
- [x] 6.2 T: in `features/advisor/*.test.tsx`, test:
  - "Assistant message"
  - "Working indicator"
  - "Start from a preset"
  - "Presets only in an empty chat"
  - "Running tool"
  - "Expand a finished call"
  - "Thinking on" / "Thinking off"
  - "Model without tool support"
  - "Ollama not running" (input disabled, saved chats still open)
  - "Another user's chat in the URL"
  - a stopped answer labelled "Zatrzymano"

  Verify: `make check-web` passes.

## 7. Advanced view (I-FE, T)

- [x] 7.1 I-FE: build `AdvancedView` at `/doradca/:chatId/zaawansowane` with three tabs:
  - "Przegląd": models, LLM calls, tokens, time, tok/s, calls per tool
  - "Oś czasu": LLM and tool calls in order
  - "Surowe": pretty JSON request and response per call, with a copy button

  Verify: `make check-web` passes, and the view opens from both the sidebar and the chat header.
- [x] 7.2 T: test "Stats after an answer with tools" and "Raw request" (the raw JSON is shown unformatted and the copy button copies it). Verify: `make check-web` passes.

## 8. Docs (D)

- [x] 8.1 D: update the docs. Verify: `grep -rn "was removed" docs CLAUDE.md openspec/config.yaml` no longer says the AI assistant is removed.
  - `docs/architecture.md`: the advisor module, the Ollama box in the context and runtime diagrams, the stream flow
  - `docs/data-model.md`: the four tables
  - `docs/glossary.md`: Stocky, advisor, tool call, snapshot
  - `docs/development.md`: install Ollama, `ollama pull qwen3:8b`, the settings, and running the `ollama` test
  - `docs/history.md`: an entry for this change
  - `docs/roadmap.md`
  - the AI lines in `CLAUDE.md` and `openspec/config.yaml`

## 9. Integration check

- [x] 9.1 Run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all must pass. Then, with Ollama and `qwen3:8b`, ask each of the six presets on the demo user (`make seed`), and check that the tool rows, stop and the advanced view work. Then run the reviewer agent on the diff.

## Workflow follow-up

- Archive with `openspec-archive-change` after review. Commit only when the user asks.
- `add-advisor-mcp` starts after this change is archived, because it builds on the `advisor` spec and the tool registry.
