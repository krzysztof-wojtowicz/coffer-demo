# Design

## Context
- `add-advisor-orchestration` and `add-legal-knowledge` are archived. A specialist is a `Specialist` record in `advisor/specialists.py` with flags `builtin_tools`, `mcp_tools`, `knowledge_tools`, `snapshot`, `network_input`; `gets(tool)` picks tools by `Tool.source`. Every `source == "builtin"` tool (`REGISTRY`) goes to the analyst, and Stocky gets only `calculate` and `savings_plan` from it. `search_law` set the pattern for a tool that only one specialist gets: its own source and flag, kept out of `REGISTRY`.
- A tool's `run(ctx, params)` returns a dict that goes back to the model (cut at `MAX_RESULT_CHARS = 8000`). Each finished call becomes a `loop.ToolFinished` event, and `service._save_tool_call` stores it right away as an `advisor_tool_calls` row with its `args` and `result`. The SSE event for it is `tool_result`.
- The status endpoint lists specialists with `status`/`reason` (from `add-legal-knowledge`); individual tools (`ToolInfoOut`: `name`, `label`) have no status.
- The data the sandbox needs already has service functions: `transactions.service.list_views(db, user_id, start, end)`, `budget.service.month_summaries(db, user_id, month, count)` and `portfolio.service.summary(db, user_id, cached_only=True)` (holdings with cached prices and FX).
- Docker already runs Postgres for development. On the target Mac (M2 Pro, 16 GB), an isolated container (`--network none --read-only --memory 512m --cpus 1`) starts and stops in 0.3–0.6 s (measured 2026-12-19).
- The default chat model is `qwen3:8b`. Pytest markers `ollama` and `internet` skip tests whose service is unreachable.
- `CLAUDE.md` requires `Decimal` for money and totals only in `coffer.analytics`. The user approved a presentation-only exception for the sandbox (proposal).

## Goals / Non-Goals

**Goals:**
- Any chart a user can describe, from their own data, with no data leaving the machine.
- Strong isolation that doesn't depend on Python-level restrictions.

**Non-Goals:**
- A general code interpreter for other tasks, or notebooks.
- Linux seccomp profiles or gVisor tuning. Docker's defaults plus the flags below are the bar for a local app.

## Decisions

**D1. Docker over WASM or a subprocess.**
- Docker (a VM on macOS) gives a hard network-off switch and resource limits.
- Pyodide on Deno was the plan B: no Docker needed, but 1–3 s startup and a heavier pandas and matplotlib setup.
- A plain `subprocess` with RestrictedPython was rejected: macOS has no seccomp, `sandbox-exec` is deprecated, and Python-level sandboxes have a long history of escapes.

**D2. Image.** `src/sandbox/Dockerfile` starts from `python:3.12-slim` with pinned versions of pandas, numpy and matplotlib, and DejaVu fonts for Polish characters. It copies `stocky.py` and runs `runner.py` as its entrypoint. The tag is `stockatoo-sandbox:<first 12 hex of the sha256 of the files in src/sandbox/>`, computed by `coffer.advisor.sandbox.image_tag()` (the 12 hex alone; `image_ref()` returns the full `name:tag`). `make sandbox-image` runs `python -m coffer.scripts.sandbox_image`, which builds with that tag, so the API and the build always agree. The image is never pulled at chat time.

**D3. Run command.** `advisor/sandbox.py` runs exactly:
`docker run --rm -i --name stocky-run-<uuid4> --network none --read-only --tmpfs /tmp:size=64m --memory 512m --memory-swap 512m --cpus 1 --pids-limit 64 --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges stockatoo-sandbox:<tag>`

It is started with `subprocess.run([...], input=..., timeout=25)` with an argument list, never a shell. The 20 s limit is enforced inside by the runner's alarm, and outside by the subprocess timeout plus `docker kill stocky-run-<uuid4>`. Exit code 137 without a runner result maps to "Przekroczono limit pamięci"; the alarm or the outer timeout maps to "Przekroczono limit czasu".

**D4. Data in, results out.** Stdin is JSON `{code, data}`. `data` holds, for the current user only:
- transactions of the last 36 months (date, amount as string, category, in_budget, description), from `transactions.service.export_rows` (added by this change; `list_views` carries ids and no description)
- the last 24 monthly summaries, from `budget.service.month_summaries`
- holdings with cached prices and FX rates, from `portfolio.service.summary(cached_only=True)`

There are no ids, e-mail or name, and no direct table access (import-linter). Building it makes no network call. `stocky.data` turns it into pandas DataFrames, with amounts as float (the exception, for drawing only).

Stdout is JSON `{png_b64, text, error}`:
- `text` is capped at 2000 characters
- `error` holds the last 15 lines of the traceback
- the PNG is capped at 1 MB

The model gets `{text, error, chart: true|false}`, never the PNG bytes. The PNG travels beside the result in a new optional `ToolOutcome.png` / `ToolFinished.png` field, so it never enters the model's context or the stored `result`.

**D5. `stocky` helpers.**
- `chart.line`, `chart.bar`, `chart.stacked`, `chart.scatter` and `chart.pie` (added after the live check), plus `chart.save()`
- the app's night-ledger colours, `zł` axis formatting and Polish month names

A typical program is then 5–10 lines, which suits an 8–9B model. The tool description shows two short examples.

Spike results (2026-12-20, M2 Pro, Docker 24, `qwen3:8b` with thinking off, up to 4 rounds with error feedback, synthetic data):
- Image: 402 MB on disk (python 3.12-slim, pandas 2.2.3, numpy 2.1.3, matplotlib 3.9.2, DejaVu); first build about 2 min.
- Cold run with pandas and matplotlib imported and a line chart drawn: 1.1–1.5 s (the font cache is baked into the image and copied to the tmpfs; without it a run took 3.4 s).
- Endless loop stopped at 20.4 s; a socket connection fails inside the sandbox; a 900 MB allocation is killed.
- 9 of 10 sample requests produced a chart (7 on the first program, 2 after one or two fixes); the failure was a category name that does not exist in the synthetic data (KeyError). No extra helpers were needed.

**D6. Tool and specialist.** `run_python(code: str ≤ 4000 chars)` is a `Tool` with `source="sandbox"`, label "Wykres z kodu", in a `SANDBOX_TOOLS` dict outside `REGISTRY`. `Specialist` gets `sandbox_tools: bool = False`, and `gets()` returns `source == "sandbox"` tools when it is set; only the analyst sets it. The analyst prompt gets one short rule: use `run_python` only for a chart the user asked for, and take amounts for the text from the data tools.

**D7. Storage.** The migration adds `advisor_charts`:
- `id`
- `user_id`, FK users `ON DELETE CASCADE`
- `tool_call_id`, FK `advisor_tool_calls` `ON DELETE CASCADE`, unique
- `png` (bytea)
- `created_at`

The program is not stored again: it is the tool call's `code` argument, which "Pokaż kod" shows. `_save_tool_call` inserts the chart row in the same transaction when `ToolFinished.png` is set. Chat deletion cascades through messages and tool calls; account deletion through `user_id`.

`GET /api/advisor/charts/{id}` (`CurrentUser`) filters by `user_id`, returns `image/png`, and returns 404 otherwise. `ToolCallOut.chart_id` (saved chats) and `chart_id` in the SSE `tool_result` event (live) point to it. The frontend shows every chart of the message's tool calls, nested ones included, under the answer text.

**D8. Availability.** `sandbox.status()` runs `docker image inspect stockatoo-sandbox:<tag>` with a 2 s timeout and caches the result for 60 s. Reasons: "Uruchom Dockera" (the CLI is missing or the daemon does not answer) and "Zbuduj obraz: `make sandbox-image`" (the image is missing). When unavailable, `run_python` is left out of the analyst's tools for that answer, and the analyst prompt says charts are unavailable, so Stocky can say so. `ToolInfoOut` gains optional `status` and `reason`, set for `run_python` in the analyst's tool list in the panel.

**D9. Prompt-injection path.** The analyst never reads web content, but Stocky's task text could carry text that the explorer brought in. Even so, the sandbox has no network and no secrets, and the data it gets is the same user's. The worst case is a wrong or useless chart, or a run killed by the limits.

## Risks / Trade-offs
- [The model writes broken code] → The helpers, examples and error feedback with one or two retries. The spike (task 1) measures this. If fewer than 7/10 sample requests produce a chart, add more helpers before group 2.
- [Docker Desktop not running on a team member's machine] → The tool is simply not offered (N08), and the tests that need Docker are marked `docker` and skipped when it is unavailable.
- [Float rounding differs from analytics] → Presentation only. Text amounts come from the tools (spec), and the caption makes the source clear.
- [Large data sets slow the run] → The stdin payload is capped (transactions from the last 36 months). The tool description says so.
- [Migration numbers collide with sibling changes] → Take the next free number and chain `down_revision` to the head found; `alembic heads` must show one head.

## Migration Plan
The migration adds `advisor_charts` with cascades. Downgrade drops it. Without the image the feature is off, so the rollout is: merge, `make sandbox-image`, restart the API.
