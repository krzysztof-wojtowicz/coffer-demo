# Design

## Context
- The analyst specialist exists after `add-advisor-orchestration`. A tool is a `Tool` record in the registry, and results go back to the model as JSON.
- Docker already runs Postgres for development. On the target Mac (M2 Pro, 16 GB), an isolated container (`--network none --read-only --memory 512m --cpus 1`) starts and stops in 0.3–0.6 s (measured 2026-12-19).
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

**D2. Image.** `src/sandbox/Dockerfile` starts from `python:3.12-slim` with pinned versions of pandas, numpy and matplotlib, and DejaVu fonts for Polish characters. It copies `stocky.py` and runs `runner.py` as its entrypoint. The image is built with `make sandbox-image` (tag `stockatoo-sandbox:<hash of the directory>`) and is never pulled at chat time.

**D3. Run command.** `advisor/sandbox.py` runs exactly:
`docker run --rm -i --network none --read-only --tmpfs /tmp:size=64m --memory 512m --memory-swap 512m --cpus 1 --pids-limit 64 --user 65534:65534 --cap-drop ALL --security-opt no-new-privileges stockatoo-sandbox:<tag>`

It is started with the Docker CLI through `subprocess.run(..., input=..., timeout=25)` with an argument list, never a shell. The 20 s limit is enforced inside by the runner's alarm, and outside by the subprocess timeout plus `docker kill` of the named container.

**D4. Data in, results out.** Stdin is JSON `{code, data}`. `data` holds the user's transactions (date, amount as string, category, in_budget, description), holdings, last 24 monthly summaries, cached quotes and FX rates. It is built through `transactions.service`, `portfolio.service` and `budget.service`; there is no direct table access. There are no ids, e-mail or name. `stocky.data` turns it into pandas DataFrames, with amounts as float (the exception, for drawing only).

Stdout is JSON `{png_b64, text, error}`:
- `text` is capped at 2000 characters
- `error` holds the last 15 lines of the traceback
- the PNG is capped at 1 MB

The model gets `text` and `error`, never the PNG bytes.

**D5. `stocky` helpers.**
- `chart.line`, `chart.bar`, `chart.stacked` and `chart.scatter`, plus `chart.save()`
- the app's night-ledger colours, `zł` axis formatting and Polish month names

A typical program is then 5–10 lines, which suits an 8–9B model. The tool description shows two short examples.

**D6. Storage.** Migration `0017` adds `advisor_charts`:
- `id`
- `user_id`, FK users `ON DELETE CASCADE`
- `message_id`, FK `advisor_messages` `ON DELETE CASCADE`
- `tool_call_id`
- `png` (bytea), `code` (text)
- `created_at`

`GET /api/advisor/charts/{id}` filters by `user_id` and returns 404 otherwise. SSE `tool_result` carries `chart_id`.

**D7. Availability.** On startup and every 60 s, `docker image inspect stockatoo-sandbox:<tag>` checks the image, with a 2 s timeout. If it fails, `run_python` is left out of the analyst's tools, and the tools panel lists "Sandbox" as "niedostępny".

**D8. Prompt-injection path.** The analyst never reads web content, but Stocky's task text could carry text that the explorer brought in. Even so, the sandbox has no network and no secrets. The worst case is a wrong or useless chart, or a run killed by the limits.

## Risks / Trade-offs
- [The model writes broken code] → The helpers, examples and error feedback with one or two retries. The spike (task 1) measures this. If fewer than 7/10 sample requests produce a chart, add more helpers before group 2.
- [Docker Desktop not running on a team member's machine] → The tool is simply not offered (N08), and the tests that need Docker are marked `docker` and skipped when it is unavailable.
- [Float rounding differs from analytics] → Presentation only. Text amounts come from the tools (spec), and the caption makes the source clear.
- [Large data sets slow the run] → The stdin payload is capped (transactions from the last 36 months). The tool description says so.

## Migration Plan
Migration `0017` adds `advisor_charts` with cascades. Downgrade drops it. Without the image the feature is off, so the rollout is: merge, `make sandbox-image`, restart the API.
