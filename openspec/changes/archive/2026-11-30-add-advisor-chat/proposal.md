# Proposal: add-advisor-chat

## Why

The AI assistant was removed during the refactor (`remove-ai-agent`), so F31–F38 and N03 are unimplemented. The refactor is done, Ollama with tool-capable models (`qwen3:8b`, `qwen3.5:9b`) runs locally, and the app now has a mascot to give the assistant a face. This change brings the assistant back as a chat with "Stocky", the cockatoo: the user asks questions about their own finances, and Stocky answers from their data by calling read-only tools (F38). It is the first of two changes. `add-advisor-mcp` adds the internet and MCP servers on top of it.

## What Changes

- New navbar tab **"Doradca"** (`/doradca`) with a chat with **Stocky**. Its avatar is the cockatoo logo, and the crest animates while Stocky is working.
- **Chat with a local LLM** through Ollama. Answers stream token by token, and the user can stop a running answer.
- **Financial context**: every conversation starts with a compact snapshot of the user's data: investment profile and target allocation, the last full month's summary, net worth, and top positions. Stocky gets details through **read-only tools**: month summary, spending by category over a range, transaction search, portfolio positions, profile, cached quotes, and a calculator with a savings-plan helper. Every number in a tool result is computed by `coffer.analytics`.
- **Tool calls are visible** in the chat. Each call is a collapsible row with a Polish label, its arguments, its status and duration, and its result on expand.
- **Optional thinking** (off by default, a per-chat toggle). When it is on, the model's reasoning is shown in a collapsed "Stocky się zastanawia…" block.
- **Saved chats** in a sidebar grouped by date, with new, rename and delete. The title is the first user message, shortened.
- **"Zaawansowane"** view for each chat:
  - **Overview:** model, tokens in and out, durations, tokens per second, and the tools used.
  - **Timeline:** every LLM call and tool call.
  - **Raw:** each request and response exactly as exchanged with Ollama.
- **Preset questions** as buttons in a new chat (for example "Gdzie mogę zaoszczędzić?" and "Jakie są 3 najlepsze opcje inwestycyjne dla mnie teraz?").
- **Model picker** that lists only installed Ollama models that support tool calling. The default is `qwen3:8b`.
- **Read-only**: Stocky never changes user data. Every answer with a recommendation carries the "not investment advice" disclaimer (vision N3).
- **Works without AI (N08)**: when Ollama is unreachable, the page says Stocky is offline. Saved chats can still be read, and the rest of the app is unaffected.
- **Privacy (N03)**: everything stays on the user's machine. The model receives no e-mail, password or database identifiers.
- Account deletion (N09) also deletes the user's chats.
- New tables for chats, messages, tool calls and LLM calls, in one reversible migration.

Out of scope:
- Internet access, news and MCP servers (`add-advisor-mcp`).
- Tools that change user data (editing transactions or the profile); a later change.
- A knowledge base (RAG) of Polish financial regulations and taxes; a later change, listed in the roadmap.
- Hosted LLM providers (OpenAI, Anthropic, Gemini); Ollama only.
- Daily usage limits and cost tracking. The LLM is local, so there is no per-call cost.
- Generated chat titles, regenerating or editing a sent message, attachments, voice.
- Validating every number in Stocky's text against tool results (the old number validator).

## Capabilities

### New Capabilities
- `advisor`: the chat with Stocky (F31–F33, F36–F38; N03, N08 for the assistant). It covers chats and their history, streaming answers, the financial snapshot, read-only data tools and how they are shown, the advanced view, preset questions, model choice and offline behaviour.

### Modified Capabilities
- `accounts`: account deletion (N09) also deletes the user's advisor chats.

## Impact

- **Backend:**
  - new module `coffer/advisor/` (`api.py`, `service.py`, `models.py`, `schemas.py`, plus the Ollama client, agent loop and tool registry)
  - new analytics functions: spending by category over a range, a safe calculator, a savings plan, and chat usage totals
  - a new `transactions.service.search` for the transaction search tool
  - new `COFFER_OLLAMA_*` and `COFFER_ADVISOR_*` settings in `coffer/core/config.py`
  - router registration in `coffer/main.py`
  - an import-linter contract: no module imports `coffer.advisor`
- **API:** new endpoints under `/api/advisor/*` (status and models, chats CRUD, a streaming message endpoint, the advanced view). Run `make openapi` afterwards.
- **Database:** migration `0013` adds `advisor_chats`, `advisor_messages`, `advisor_tool_calls` and `advisor_llm_calls`, with `ON DELETE CASCADE` from `users`.
- **Dependencies:** backend: none new; Ollama is called over HTTP with `httpx`, which is already a dependency. Frontend: `react-markdown` and `remark-gfm` to render answers. A running Ollama with a tool-capable model is needed to use the chat, but not to run the app or the tests, which use a fake LLM.
- **Frontend:**
  - new `features/advisor/` (page, sidebar, message list, tool-call rows, advanced view, presets, Stocky avatar)
  - a nav link in `components/Layout.tsx`
  - routes in `App.tsx`
  - `pl.advisor` strings in `i18n/pl.ts`
  - a reusable `Logo` crest animation
- **Docs:** `architecture.md`, `data-model.md`, `glossary.md`, `development.md` (Ollama setup), `history.md` and `roadmap.md`, plus the "AI assistant was removed" lines in `CLAUDE.md` and `openspec/config.yaml`.
