# Tasks: add-analyst-sandbox

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Requires `add-advisor-orchestration` (the analyst specialist). Group 1 gates the rest. Tests that need Docker are marked `docker` and skipped when it is not running; all others fake the sandbox runner.

## 1. Spike and image (I-BE)

- [ ] 1.1 I-BE: build a first `src/sandbox/` image (D2) and the `stocky` helpers (D5). Measure the image size, a cold run with pandas and matplotlib imported, and whether `qwen3.5:9b` produces a chart for 10 sample requests (prompt with the tool description and the helpers). Record the results in design.md under D5. Verify: the numbers are in design.md, and at least 7/10 requests produce a chart (or the helpers are extended until they do).
- [ ] 1.2 I-BE: add `make sandbox-image` and build the image in `make setup`. Verify: `make sandbox-image` builds and `docker image inspect stockatoo-sandbox:<tag>` succeeds.

## 2. Runner, tool and storage (I-BE, T)

- [ ] 2.1 I-BE: add `advisor/sandbox.py` with the exact flags of D3 (argument list, no shell, outer timeout plus `docker kill`), the stdin/stdout contract of D4 and the availability check of D7. Add the `run_python` tool to the analyst. Build the data export through `transactions.service`, `portfolio.service` and `budget.service`, with no ids or identity. Verify: `make lint` passes, including import-linter (no direct table access from advisor).
- [ ] 2.2 I-BE: add migration `0017` with `advisor_charts` (D6, cascades from users and messages) and `GET /api/advisor/charts/{id}` (owner only), carry `chart_id` in SSE and saved messages, and run `make openapi`. Verify: `make migrate`, `alembic downgrade 0016` and `upgrade head` succeed, and `schema.d.ts` has `chart_id`.
- [ ] 2.3 T: in `tests/advisor/test_advisor.py`:
  - with the runner faked: "Custom chart", "Program fails and is fixed", "Docker not running", "Another user's chart", "Chat deleted", account deletion removing charts, and "Amount in the text"
  - marked `docker`, against the real image: "Program tries the internet", "Endless loop", a memory-hog program, and "Only this user's data"

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes, with the `docker` tests run once with Docker up.

## 3. Frontend (I-FE, T)

- [ ] 3.1 I-FE: in `features/advisor`, show the chart block in the assistant message (image from the chart endpoint, the caption "Wykres wygenerowany przez Stocky'ego", the "Pokaż kod" toggle with the program), live and in saved chats. Show "Sandbox: niedostępny" in the tools panel. Strings go in `i18n/pl.ts`. Verify: `make check-web` passes, and a chart renders against the dev API with Ollama and Docker.
- [ ] 3.2 T: in `AdvisorPage.test.tsx`, test the chart block, the code toggle and the unavailable sandbox in the panel. Verify: `make check-web` passes.

## 4. Docs and verification (D, I-BE)

- [ ] 4.1 D: add the sandbox exception to the money rules in `CLAUDE.md` (presentation only, text amounts from analytics). Update `docs/architecture.md` (sandbox flags, data contract, threat model D8), `docs/data-model.md` (`advisor_charts`) and `docs/development.md` (Docker needed for charts, `make sandbox-image`). Verify: `CLAUDE.md` states the exception in one line under "Money".
- [ ] 4.2 I-BE: run `make lint`, `make test-backend` (with Docker up), `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then with Ollama, ask for 3 custom charts. Verify: every command exits 0, and the charts appear.

## Workflow follow-up
- Reviewer agent on the diff (focus: sandbox flags, data export, chart access control), then archive with `openspec-archive-change`.
