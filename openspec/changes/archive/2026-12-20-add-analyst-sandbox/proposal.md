# Proposal

## Why
Users ask for views the app has no screen for: "pokaż wydatki na jedzenie tydzień po tygodniu na tle kursu EUR", or "porównaj moje miesiące z tym samym miesiącem rok temu". A fixed set of chart tools can't cover what people imagine. Letting the analyst write and run a short Python program on the user's own data can, provided the code runs in a sandbox with no internet and nothing but that user's data.

## What Changes
- **`run_python` tool for the analyst.** The analyst writes a short program that uses a prepared `stocky` module (the user's data as tables, plus chart helpers in the app's colours with Polish labels). The program runs in a sandbox and returns a chart image and a short text output. Only the analyst gets the tool; Stocky, the explorer and the legal advisor do not.
- **Sandbox.** A Docker container from our own image with no network, a read-only file system, CPU, memory, process and time limits, and a non-root user. It receives only the current user's data, passed in for that one run. It has no database access, no app files and no secrets.
- **Chart in the chat.** The chart appears in Stocky's message with the caption "Wykres wygenerowany przez Stocky'ego" and a "Pokaż kod" toggle. Charts are saved with the chat and deleted with it and with the account.
- **Errors and retries.** A failing program returns the end of its error to the analyst, which may fix it within its 4 rounds. A program over the limits is stopped and shown as failed with the reason.
- **Presentation only.** Numbers in Stocky's text still come from the `analytics` tools (`Decimal`). The sandbox computes only what it draws, with floats allowed inside it. This is a documented exception to the money rules in `CLAUDE.md`.
- **Works without Docker (N08).** If Docker or the image is missing, `run_python` is not offered, the tools panel shows it as "niedostępny" with the reason, and the rest of the chat works.
- **Spike first:** image size, cold-run time, and whether the default model (`qwen3:8b`) writes working code with the `stocky` module for 10 sample requests.

Out of scope:
- Network access, package installation or file uploads inside the sandbox.
- Interactive charts. Output is a static PNG.
- Running code for any specialist other than the analyst, or code from the user directly.
- Using sandbox numbers as facts in the answer text.

## Capabilities

### New Capabilities
- (none)

### Modified Capabilities
- `advisor`: adds the Python sandbox for the analyst, charts in the chat, sandbox isolation and the unavailable-sandbox behaviour (F31, F36, N03, N04, N08). Account and chat deletion also delete charts.

## Impact
- New `src/sandbox/`: Dockerfile (python 3.12 slim, pandas, numpy, matplotlib, fonts with Polish characters), `runner.py` and the `stocky` helper module. `make sandbox-image` builds it (through `coffer.scripts.sandbox_image`, which computes the tag), and `make setup` builds it too, warning instead of failing when Docker is down.
- Backend `coffer.advisor`:
  - `sandbox.py`, which runs the container through the Docker CLI with fixed flags, and the availability check
  - the `run_python` tool (`source="sandbox"`, outside `REGISTRY`) and a `sandbox_tools` flag on the analyst's specialist record
  - data export through `transactions.service`, `budget.service` and `portfolio.service`
- Migration (next free number after the head; `0018` now that `add-legal-knowledge` took `0017`): table `advisor_charts` (`user_id` FK and tool-call FK, both `ON DELETE CASCADE`).
- API: `GET /api/advisor/charts/{id}` (owner only, else 404); `ToolCallOut` and the SSE `tool_result` event carry `chart_id`; `ToolInfoOut` gets an optional `status` and `reason`. Regenerate `openapi.json` and `schema.d.ts`.
- Frontend: chart block and "Pokaż kod" in `features/advisor`; tool status in the tools panel.
- `CLAUDE.md` and `docs/architecture.md`: the sandbox exception to the money rules.
- Builds on the archived `add-advisor-orchestration` (the analyst specialist).
