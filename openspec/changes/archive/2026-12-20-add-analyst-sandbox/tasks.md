# Tasks: add-analyst-sandbox

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Builds on the archived `add-advisor-orchestration` and `add-legal-knowledge`. Group 1 gates the rest. Tests that need Docker are marked `docker` (a new pytest marker, like `ollama`) and skipped when it is not running; all others fake the sandbox runner.

## 1. Spike and image (I-BE)

- [x] 1.1 I-BE: build a first `src/sandbox/` image (D2: Dockerfile, `runner.py`, `stocky.py` with the helpers of D5). Measure the image size, a cold run with pandas and matplotlib imported, and whether `qwen3:8b` produces a chart for 10 sample requests (prompt with the tool description and the helpers). Record the results in design.md under D5. Verify: the numbers are in design.md, and at least 7/10 requests produce a chart (or the helpers are extended until they do).
- [x] 1.2 I-BE: add `coffer.advisor.sandbox.image_tag()`, `coffer/scripts/sandbox_image.py` and `make sandbox-image`, and build the image in `make setup` (warn, don't fail, when Docker is down). Verify: `make sandbox-image` builds and `docker image inspect stockatoo-sandbox:<tag>` succeeds.

## 2. Runner, tool and storage (I-BE, T)

- [x] 2.1 I-BE: add `advisor/sandbox.py` with the exact flags of D3 (argument list, no shell, named container, outer timeout plus `docker kill`, limit reasons), the stdin/stdout contract of D4 (PNG in `ToolOutcome.png`/`ToolFinished.png`, never in the result) and the availability check of D8. Add the `run_python` tool (`source="sandbox"`, `SANDBOX_TOOLS`), the `sandbox_tools` flag set only on the analyst (D6), and the analyst prompt rule and unavailable notice. Build the data export through `transactions.service`, `budget.service` and `portfolio.service`, with no ids or identity. Register the `docker` marker in `pyproject.toml`. Verify: `make lint` passes, including import-linter (no direct table access from advisor).
- [x] 2.2 I-BE: add the migration (next free number, chained to the head; D7: `advisor_charts` with cascades from users and tool calls) and `GET /api/advisor/charts/{id}` (owner only), store the chart in `_save_tool_call`, carry `chart_id` in `ToolCallOut` and the SSE `tool_result` event, and add `status`/`reason` to `ToolInfoOut`. Do not run `make openapi` (the orchestrator does). Verify: `make migrate`, `alembic heads` shows one head, downgrade by one and `upgrade head` succeed.
- [x] 2.3 T: in `tests/advisor/test_advisor.py`:
  - with the runner faked: "Custom chart", "Program fails and is fixed", "Only the analyst runs code", "Docker not running", "Image missing", "Another user's chart", "Chat deleted", "Account deleted" and "Amount in the text"
  - marked `docker`, against the real image: "Program tries the internet", "Endless loop", "Memory hog" and "Only this user's data"

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes, with the `docker` tests run once with Docker up.

## 3. Frontend (I-FE, T)

- [x] 3.1 I-FE: in `features/advisor`, show the chart block under the assistant message text for every tool call with a `chart_id`, nested ones included (image from the chart endpoint, the caption "Wykres wygenerowany przez Stocky'ego", the "Pokaż kod" toggle with the call's `code` argument), live and in saved chats. In `Capabilities.tsx`, show a tool's "niedostępny" status and reason. Strings go in `i18n/pl.ts`. Verify: `make check-web` passes, and a chart renders against the dev API with Ollama and Docker.
- [x] 3.2 T: in `AdvisorPage.test.tsx`, test the chart block (saved and live), the code toggle and the unavailable tool with its reason in the panel. Verify: `make check-web` passes.

## 4. Docs and verification (D, I-BE)

- [x] 4.1 D: add the sandbox exception to the money rules in `CLAUDE.md` (presentation only, text amounts from analytics). Update `docs/architecture.md` (sandbox flags, data contract, threat model D9), `docs/data-model.md` (`advisor_charts`) and `docs/development.md` (Docker needed for charts, `make sandbox-image`, the `docker` marker). Verify: `CLAUDE.md` states the exception in one line under "Money".
- [x] 4.2 I-BE: run `make lint`, `make test-backend` (with Docker up), `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then with Ollama, ask for 3 custom charts. Verify: every command exits 0, and the charts appear.

## Workflow follow-up
- Reviewer agent on the diff (focus: sandbox flags, data export, chart access control), then archive with `openspec-archive-change`.
