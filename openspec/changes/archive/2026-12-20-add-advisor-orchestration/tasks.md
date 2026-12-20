# Tasks: add-advisor-orchestration

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

`add-portfolio-insights` is merged, so the analyst gets `portfolio_insights` from the start. Group 1 gates the rest. Groups 2–3 are backend and 4 is frontend (it starts once 3.1 generates the schema). Tests use the scripted `FakeLLM` and the fake MCP server.

## 1. Spike (I-BE)

- [x] 1.1 I-BE: run the spike of design D7 on `qwen3.5:9b` and `qwen3:8b` with 10 fixed questions (4 data, 3 market, 2 direct, 1 mixed). Record per model the correct delegations, rounds and median time in design.md under D7, and adjust the prompts or limits if below the gate. Verify: the results table is in design.md, and the gate is met or the revised decision is written down.

## 2. Specialists and loop (I-BE, T)

- [x] 2.1 I-BE: add `advisor/specialists.py` (D2) and the `ask_analyst` / `ask_explorer` tools that run `loop.run` recursively (D1). Share `cancel` and `Taint` (D5), guard the explorer's task (`network_input`), and enforce the limits (D6). Split the prompts (D3, `PROMPT_VERSION` 4). Keep the `COFFER_OLLAMA_MODEL` default `qwen3:8b` (decided after 5.2). Verify: `make lint` passes.
- [x] 2.2 I-BE: add `specialist` and `parent_call_id` to the events, to `advisor_tool_calls` and `advisor_llm_calls` (migration `0016`, reversible, nullable) and to the advanced-view stats. Verify: `make migrate`, `alembic downgrade 0015` and `upgrade head` succeed.
- [x] 2.3 T: in `tests/advisor/test_advisor.py`, test with `FakeLLM`:
  - "Data question delegated to the analyst", "Greeting answered directly" and "Market question delegated to the explorer"
  - "Analyst cannot reach the internet" and "Explorer gets no snapshot" (inspect the raw requests)
  - "Amount in a task for the explorer"
  - "Fourth delegation", "Stop during a delegation" and "Too many rounds" (specialist)
  - "Change model mid-chat" (specialists use the chat model)
  - "Dominant market question" and "Currency effect question" now go through the analyst: update the existing `portfolio_insights` tests to the delegated flow

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 3. API (I-BE, T)

- [x] 3.1 I-BE: expose `specialist` and `parent_call_id` in the SSE events, the saved-chat messages and the advanced view, group the tools endpoint by specialist, and run `make openapi`. Verify: `make lint` passes, and `schema.d.ts` has the new fields.
- [x] 3.2 T: test "Reopen a saved chat" (nested calls returned in order), "Stats with a delegation" and "Open the panel" at the API level. Verify: the advisor suite passes.

## 4. Frontend (I-FE, T)

- [x] 4.1 I-FE: in `features/advisor`, add the delegation row with the specialist name, task, state and duration, with nested `ToolCallRow`s grouped by `parent_call_id`, live and in saved chats. Group the "Co potrafi Stocky?" panel by specialist, and add the specialist columns to the advanced view. Strings go in `i18n/pl.ts` ("Analityk", "Eksplorator", "Analityk analizuje dane…", "Eksplorator szuka w internecie…"). Verify: `make check-web` passes, and a delegation renders against the dev API with Ollama.
- [x] 4.2 T: in `AdvisorPage.test.tsx` and `AdvancedView.test.tsx`, test "Running delegation", the blocked delegation row and grouping by specialist. Verify: `make check-web` passes.

## 5. Docs and verification (D, I-BE)

- [x] 5.1 D: update `docs/architecture.md` (coordinator and specialists, the data-boundary diagram), `docs/glossary.md` (koordynator, specjalista, delegacja), `docs/development.md` (default model `qwen3:8b`) and the README. Verify: the docs describe both specialists and their tool sets.
- [x] 5.2 I-BE: run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then with Ollama, ask the 6 presets and check the delegation rows and timings. Verify: every command exits 0, and answers without delegation take under 60 s and answers with delegation under 90 s.

## Workflow follow-up
- Reviewer agent on the diff (focus: data boundary, guard on delegations), then archive with `openspec-archive-change`.
