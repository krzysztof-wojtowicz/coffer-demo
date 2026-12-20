# Design

## Context
- `loop.run(ctx, llm, registry, messages, ...)` already does one agent's rounds: streaming, tool calls, the guard, limits and cancel. It emits events that `service` stores (`advisor_llm_calls`, `advisor_tool_calls`) and streams over SSE.
- Measured on the target laptop (MacBook Pro M2 Pro, 16 GB) on 2026-12-19, Ollama 0.40 with a 16k context:

  | Model | Generation | Load |
  |---|---|---|
  | `qwen3:4b` | 47.6 tok/s | 2.3 s |
  | `qwen3:8b` | 29.8 tok/s | 3.7 s |
  | `qwen3.5:9b` (MLX, 7.7 GB) | 27.6 tok/s | 5.2 s |

  The GPU gets about 10–11 GB, enough for one 8–9B model plus a small embedding model, not two chat models.
- Today the registry offers 9 built-in tools (including `portfolio_insights` and the cache-only `get_quote`) plus up to 7 MCP tools to one prompt.

## Goals / Non-Goals

**Goals:**
- Fewer tools and a shorter prompt per LLM call.
- A privacy boundary that holds even when the guard misses a paraphrase.
- Reuse the existing loop, events, storage and UI rows. No second agent framework.

**Non-Goals:**
- Parallel specialists, specialist-to-specialist calls, or long autonomous plans.
- Per-specialist models (see Context: they don't fit in memory together).

## Decisions

**D1. A specialist is a tool.** Stocky's registry holds `ask_analyst(task)` and `ask_explorer(task)`, plus `calculate` and `savings_plan` (added after task 5.2: on `qwen3.5:9b` Stocky answered plan questions from the snapshot with its own, sometimes wrong, arithmetic instead of delegating; both tools read no user data and reach no network, so the data boundary is unchanged). Running one calls `loop.run` with:
- the specialist's own system prompt
- its tool subset
- a fresh message list (system prompt plus the task)
- the same `llm`, model, `cancel` event and taint, and `max_rounds=4`

The specialist's final text becomes the tool result Stocky sees, capped at 4000 characters.
- Alternative considered: a classifier router that picks one agent to answer. Rejected, because Stocky could not combine reports or answer follow-ups in its own voice, and it adds a second decision path.
- Alternative considered: LangGraph or a similar framework. Rejected, because it adds a dependency that duplicates `loop.run` and our event and storage model.

**D2. Specialist registry (as built).** `advisor/specialists.py` defines one frozen `Specialist` record per specialist:
- `name`, `label_pl`, `working_pl`, `description` (shown to Stocky's model) and `prompt`
- `builtin_tools`, `mcp_tools`: which tool groups it gets. `gets(tool)` is true for `source == "builtin"` tools when `builtin_tools`, and for `mcp:*` tools with `tool.network` when `mcp_tools`.
- `snapshot`: bool
- `network_input`: bool. When true, the task argument passes `guard.check_call` before the specialist starts (the `ask_*` tool is registered with `network=True`).

The analyst gets the built-in tools and the snapshot. The explorer gets the MCP tools with `network=true`, no snapshot, and `network_input=True`. Later changes add the legal advisor and `run_python` by adding a record.

A delegation over the limit (D6) does not run: it returns status `blocked` with `{"error": "Limit delegacji w jednej odpowiedzi został osiągnięty. Odpowiedz sam."}`. A complete analyst report is also fed to the shared taint with `Taint.add_text` (see D5); the explorer's report is returned with `external_content: true`.

**D3. Prompts.** The system prompt splits into:
- Stocky: persona, answer style, when to delegate, and the "Jak odpowiadać", "Zasady dobrych rad" and "Ograniczenia" sections
- analyst: the "Liczby" and "Kiedy używać narzędzi" sections plus the snapshot
- explorer: the "Narzędzia internetowe" rules

`PROMPT_VERSION` goes to 4. Stocky keeps the snapshot so it can answer simple questions directly. That costs ~1.5k tokens and is cheaper than a delegation.

**D4. Events and storage.** Every event gets `specialist: str | None` and `parent_call_id: str | None`. Migration `0016` adds both columns to `advisor_tool_calls` and `advisor_llm_calls` (nullable, so old rows stay valid). A delegation itself is stored as a tool call with `source = "specialist"`. The SSE stream stays one ordered stream, and the frontend nests rows by `parent_call_id`.

**D5. Taint across specialists.** The answer's single `Taint` is shared. Analyst tool results and the analyst's report text taint it (`Taint.add_text` reads "PLN", "zł", "zl" and "złotych" amounts), so if Stocky later writes a task for the explorer containing an amount the analyst found, the delegation is blocked. This is the same mechanism as today, applied one level up.

**D6. Limits.** Stocky's calls use temperature 0.2 (as in the spike) to make tool choice steadier. Stocky: 6 rounds and at most 3 delegations. Specialist: 4 rounds. A failed specialist returns `{"error": ...}` to Stocky. With one delegation, the latency budget is ~20–40 s (router ~3 s, specialist 10–25 s, final ~6 s at ~28 tok/s).

**D7. Spike before building (task 1).** A throwaway script outside the app (`scripts/spike_orchestration.py`, not committed to `coffer/`) sends 10 fixed Polish questions through a minimal coordinator with two specialists on `qwen3.5:9b` and `qwen3:8b`. It records whether the right specialist was picked, the number of rounds and the wall time. Accept if at least 8/10 are delegated correctly and the median time is ≤ 40 s. Otherwise the prompts or limits are revised here before group 2.

**D7 result (spike run 2026-12-19, M2 Pro, `think: false`, 16k context, stubbed specialist tool results, temperature 0.2, one run per question).** Gate met on both models with the coordinator prompt below, so no prompt or limit change is needed before group 2. The final coordinator prompt (revision 2: explicit "Kiedy delegować" rules plus five examples) is in the scratchpad script `spike_orchestration.py`, reusable in 2.1.

| Model | Correct | Median | Max |
|---|---|---|---|
| `qwen3.5:9b` | 9/10 | 26.7 s | 168.3 s |
| `qwen3:8b` | 8/10 | 8.7 s | 19.6 s |

- `qwen3.5:9b` miss: "Ile wydałem na jedzenie w listopadzie?" was answered directly (6.8 s, 1 round) without the analyst, so it had no data to cite. Outlier: the Tesla news question delegated to the explorer 3 times (168 s, 10 rounds) because the stubbed result never satisfied it. The 3-delegation cap (D6) is what bounded it; its median is within budget but its tail is not.
- `qwen3:8b` misses: two portfolio questions ("largest holding share", "dollar effect on portfolio") went to analyst and then also to explorer (over-delegation, 10.7 s and 18.8 s). The answer still had the analyst data, so the cost is time and a needless web call; the explorer task is guarded, so no privacy impact.
- The mixed question delegated to both specialists on both models; greetings and "Czym jest ETF?" were answered directly on both.
- Decision: keep D6 limits (6 / 3 / 4). Consider, in 2.1, a line telling Stocky to delegate at most once per specialist per question. Not applied here because it was not measured. `qwen3.5:9b` stays the default (better routing on data questions, about 3 times slower at the median); `qwen3:8b` is the faster fallback.

**5.2 measurement (2026-12-20, M2 Pro, presets asked in the app, each question run once, so indicative).** Gate: no delegation under 60 s, with delegation under 90 s.

| Question | `qwen3.5:9b` | `qwen3:8b` |
|---|---|---|
| Gdzie zaoszczędzić | 34 s, direct | 83 s, analyst |
| Podsumuj miesiąc | 26 s, direct | 6 s, direct |
| 3 opcje inwestycyjne | 144 s, analyst + explorer | 75 s, analyst + explorer |
| Portfel vs profil | 31 s, direct | 32 s, analyst |
| Na co wydaję najwięcej | 92 s, analyst | 8 s, direct |
| Ile odkładać | 21 s, `savings_plan` (834.69) | 5 s, `savings_plan` (833.33) |
| Cześć! | 22 s, direct | 9 s, direct |
| Czym jest ETF? | 17 s, direct | 6 s, direct |

Before Stocky had `calculate` and `savings_plan`, `qwen3.5:9b` answered the savings preset with its own arithmetic (833, then a wrong 4167) and delegated nothing.

Decision: the default is `qwen3:8b` (faster, delegates more sensibly in this run, no 7.6 GB download for the team). Delegated answers may take up to 90 s. `qwen3.5:9b` stays selectable.

## Risks / Trade-offs
- [Small model delegates wrongly or not at all] → Few tools per call, explicit "when to delegate" examples in Stocky's prompt, and the spike gate (D7). The fallback is a direct answer, never a crash.
- [Latency doubles for data questions] → Simple questions stay direct, the UI streams delegation rows so progress is visible, and the delegation limit is 3.
- [Specialist report loses detail] → The report cap is 4000 characters, and the specialist's raw tool results stay visible in the nested rows and the raw view.
- [Prompt injection from the web reaches Stocky through the explorer's report] → The report is marked `external_content`, the existing untrusted-content rules apply, and the explorer still sees no user data.

## Migration Plan
Migration `0016` adds two nullable columns. Old chats render as before, with no specialist and flat rows. Downgrade drops the columns. The default model change only affects new chats; existing chats keep their model.
