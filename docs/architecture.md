# Stockatoo architecture

How Stockatoo is built: key decisions, stack, modules and the local runtime. The diagrams use [Mermaid](https://mermaid.js.org/) (GitHub renders them) and were drawn from the code: imports in `src/backend/coffer`, `coffer/main.py`, the `import-linter` contracts in `src/backend/pyproject.toml`, models and Alembic migrations, `src/frontend/src`, and `compose.yaml`. Behaviour is specified in [`openspec/specs/`](../openspec/specs); the data model in detail is in [data-model.md](data-model.md).

**Guiding principle: the core computes.** Every number the user sees (totals, shares, gains) comes from `coffer.analytics`, which makes exact totals (N04) true by construction.

**The AI assistant is Stocky**, a chat on a local LLM through Ollama (module `coffer.advisor`, see §4). It only reads the user's data through tools whose numbers come from `coffer.analytics`. Through MCP it also reads public market data and web pages, behind a privacy guard (§4, F34, F35, N07).

## Contents
1. [Decisions and stack](#1-decisions-and-stack)
2. [System context](#2-system-context)
3. [Local runtime](#3-local-runtime)
4. [Backend modules and dependencies](#4-backend-modules-and-dependencies)
5. [Frontend](#5-frontend)
6. [Data model](#6-data-model)

Legend: rectangle = Stockatoo component; rounded `( )` = person or external client; cylinder = database; hexagon `{{ }}` = external service; solid arrow = calls/uses; dashed arrow = optional, configuration or trigger; `subgraph` = boundary.

---

## 1. Decisions and stack

| Area | Decision |
|---|---|
| App type | Web, client–server, API-first. Accounts and sessions (N02) require a server. |
| Backend | Python 3.12, FastAPI with sync `def` endpoints, Pydantic v2, SQLAlchemy 2 (sync), Alembic, psycopg 3. Sync keeps the code simple. |
| Frontend | React + TypeScript SPA (Vite), React Router, TanStack Query, Tailwind with semantic theme tokens. API types are generated from OpenAPI (`openapi-typescript` + `openapi-fetch`); regenerate them with `make openapi` after API changes. |
| Database | PostgreSQL 16: `NUMERIC` for money, `ON DELETE CASCADE` for account deletion (N09), transactions for atomic import commits, `JSONB` for document-like data (import drafts). |
| Auth | `argon2-cffi`, a session table, an HttpOnly + SameSite=Lax cookie. Deleting the session row revokes access immediately, which JWTs can't do. |
| Market data | Yahoo Finance via `yfinance`. No keys or paid services. |
| Runtime | Local development only for now: Postgres in Docker (`compose.yaml`), API and Vite dev server run natively. Vite proxies `/api/*`, so the browser sees one origin. A production deployment was removed during the refactoring (see [history.md](history.md)). |
| Quality | `uv`, `ruff`, `pyright`, `pytest`, `hypothesis`, `import-linter`; `tsc`, `vitest`. |
| Repository | Monorepo: `docs/`, `openspec/`, `src/backend/`, `src/frontend/`, `data/fixtures/`, `.claude/`. |

Rejected alternatives:
- **MongoDB.** The data is relational, and the hardest requirements are what a relational DB gives: exact decimals (N04), cascading deletes (N09), multi-row atomic import commits, and joins of per-user holdings with global quotes. `JSONB` covers the document-shaped parts.
- **Next.js.** No need for SEO or SSR, and it would add a second server next to Python.

---

## 2. System context

```mermaid
flowchart LR
    user("User<br/>(browser)")

    subgraph coffer_sys["Stockatoo"]
        web["React/TS SPA"]
        api["Stockatoo API<br/>FastAPI"]
    end

    pg[("PostgreSQL 16")]
    yahoo{{"Yahoo Finance<br/>(yfinance)"}}
    ollama{{"Ollama<br/>(local LLM)"}}

    user -->|"HTTPS"| web
    web -->|"JSON /api/*, session cookie"| api
    api -->|"SQL (psycopg)"| pg
    api -->|"quotes, FX rates"| yahoo
    api -->|"chat, HTTP :11434"| ollama
```

The SPA talks only to the API under `/api/*`. The API stores data in Postgres, fetches market data from Yahoo Finance, and caches quotes in `market_quotes`, refreshed by the price job. The advisor talks to a local Ollama server; user data leaves the machine only through internet tool arguments, which the privacy guard checks (§4, N03), and the app works without Ollama (N08).

---

## 3. Local runtime

```mermaid
flowchart LR
    browser("Browser")
    vite["Vite dev server :5173<br/>proxy /api to localhost:8000"]
    api["make dev-api<br/>uvicorn coffer.main:app :8000"]
    pg[("Postgres 16 + pgvector in Docker<br/>compose.yaml :5432")]
    yahoo{{"Yahoo Finance"}}
    ollama{{"Ollama :11434<br/>ollama serve"}}
    knowledge["make knowledge<br/>(coffer.scripts.build_knowledge)"]
    prices["make prices<br/>(coffer.scripts.refresh_prices)"]

    browser --> vite --> api --> pg
    api -.-> yahoo
    api -.-> ollama
    prices -.-> yahoo
    prices -.-> pg
    knowledge -.-> ollama
    knowledge -.-> pg
```

The Vite proxy keeps the API on the same origin as the SPA, so the `coffer_session` cookie (`HttpOnly`, `SameSite=Lax`) needs no CORS. `OriginMiddleware` rejects (403) POST/PUT/PATCH/DELETE requests whose `Origin` is not in `COFFER_ALLOWED_ORIGINS`. Migrations run with `make migrate`; quotes are refreshed with `make prices` or the optional in-process thread (`COFFER_PRICE_REFRESH_MINUTES`). Ollama is optional: without it the Doradca page shows Stocky as offline. Setup: [development.md](development.md).

---

## 4. Backend modules and dependencies

Each module is `coffer/<module>/{api.py, service.py, models.py, schemas.py}`: `api.py` is a thin router, `service.py` holds the logic and is the module's only public interface. `analytics` has only pure functions (no models, no DB).

```mermaid
flowchart LR
    main["coffer.main<br/>(create_app, routers)"]
    scripts["coffer.scripts<br/>(dump_openapi, seed_demo, refresh_prices)"]

    subgraph core_layer["Modules"]
        accounts["coffer.accounts<br/>(deps.CurrentUser)"]
        transactions["coffer.transactions"]
        budget["coffer.budget<br/>trend, net worth"]
        cash["coffer.cash<br/>opening balance"]
        imports["coffer.imports"]
        profile["coffer.profile"]
        portfolio["coffer.portfolio"]
        market["coffer.market<br/>service, scheduler"]
        advisor["coffer.advisor<br/>llm, tools, loop, runs, mcp, guard"]
        knowledge["coffer.knowledge<br/>acts, hybrid search"]
        analytics["coffer.analytics<br/>(pure: month, trend,<br/>net_worth, portfolio, allocation (target, gap), exposure, shares, ...)"]
        core["coffer.core<br/>config, db, money, months, origin"]
    end

    main --> accounts & transactions & budget & cash & imports & profile & portfolio & market & advisor & knowledge
    main -->|"OriginMiddleware"| core
    main -->|"start_price_scheduler"| market
    scripts --> main
    scripts -->|"models"| accounts
    scripts -->|"models"| transactions
    scripts -->|"refresh_prices: quoted_symbols"| portfolio
    scripts -->|"fetch, store"| market

    accounts --> core
    transactions -->|"api: CurrentUser"| accounts
    transactions -->|"TxView"| analytics
    transactions --> core
    budget -->|"service.list_views"| transactions
    budget -->|"month_summary, trend"| analytics
    budget --> cash
    budget --> portfolio
    budget --> accounts
    budget --> core
    cash --> accounts
    cash --> core
    imports -->|"service (dedup_keys, category_hints, ...)"| transactions
    imports --> accounts
    imports --> core
    profile --> accounts
    profile --> core
    portfolio -->|"portfolio_summary"| analytics
    portfolio -.->|"valuation, loaded lazily"| market
    portfolio --> accounts
    portfolio --> core
    advisor -->|"month_summary, spending, calc, planning, usage"| analytics
    advisor -->|"service: summaries, search"| transactions
    advisor --> budget
    advisor --> portfolio
    advisor --> profile
    advisor --> market
    advisor --> accounts
    advisor -->|"service: search, status"| knowledge
    advisor --> core
    market -->|"money.quantize"| core
    market --> accounts
    analytics -->|"money, months"| core

    classDef pure fill:#e8f5e9,stroke:#2e7d32
    class analytics pure
```

An arrow means "imports / uses". `import-linter` enforces eleven contracts: **"Analytics is pure"** (`coffer.analytics` may not import `sqlalchemy`, `fastapi` or `coffer.core.db`), eight **"<module> does not read other modules' models"** contracts (a module may not import another module's `models`) **"No module imports the advisor"** and **"advisor uses knowledge only through its service"**. Modules use each other only through `service.py` or public `analytics` dataclasses; all routers import `coffer.accounts.deps.CurrentUser` by convention. `portfolio` loads `market.service` lazily so it works without market data.

**Advisor module.** `llm.py` is the `LLM` protocol with `OllamaLLM` (streaming `/api/chat`, lists only tool-capable models) and a scripted `FakeLLM` for tests. `tools.py` is the registry of nine read-only tools (the analyst's, see below) (`get_month_summary`, `spending_by_category`, `search_transactions`, `get_portfolio`, `portfolio_insights`, `get_profile`, `get_quote`, `calculate`, `savings_plan`), each with a Polish label and Pydantic arguments; results are computed by `coffer.analytics`. `snapshot.py` builds the compact financial snapshot and `prompt.py` the system prompt (`PROMPT_VERSION`). `loop.py` is the agent loop: LLM call, tool calls, repeat up to a round limit, then a final call without tools. `specialists.py` defines the three specialists and runs delegations (next paragraph). `runs.py` keeps one running answer per user with a cancel event. Every LLM call is stored with its raw request and response for the "Zaawansowane" view.

**Stream flow.** `POST /api/advisor/messages` validates first (404 / 409 / 422 / 503, no chat is created on failure), closes the request's DB session, then streams Server-Sent Events from a generator that uses short-lived sessions.

```mermaid
sequenceDiagram
    participant SPA as SPA (lib/sse.ts)
    participant API as advisor API
    participant Loop as loop.py
    participant LLM as Ollama
    participant DB as Postgres
    SPA->>API: POST /api/advisor/messages
    API->>DB: save chat and user message
    API-->>SPA: event chat, user_message
    loop until no tool call (max rounds)
        Loop->>LLM: messages + tools (stream)
        LLM-->>Loop: thinking / text deltas
        Loop-->>SPA: event thinking, text
        Loop->>DB: run tool (read-only, user_id)
        Loop-->>SPA: event tool_call, tool_result
    end
    API->>DB: save answer and LLM calls
    API-->>SPA: event done (status)
    SPA->>API: POST /chats/{id}/stop (cancel)
```

**Coordinator and specialists** (`add-advisor-orchestration`). Stocky is the coordinator: its registry holds only `ask_analyst(task)` and `ask_explorer(task)` (`source = "specialist"`), so a delegation is stored and shown as a tool call. Running one is another `loop.run` over a fresh message list (the specialist's prompt plus the task, no chat history), with the same LLM, model, cancel event and `Taint`. The specialist's final text becomes Stocky's tool result (`{"report": ...}`, at most 4000 characters). Every LLM call and tool call of a specialist is stored with `specialist` and `parent_call_id` (the delegation's call id; migration `0016`), and the SSE stream stays one ordered stream; the UI nests the rows by `parent_call_id`. One model serves all agents, since two chat models do not fit in memory together.

| Agent | Prompt | Tools | Snapshot | Task passes the guard |
|---|---|---|---|---|
| Stocky (coordinator) | persona, answer style, when to delegate, `external_content` rule | `ask_analyst`, `ask_explorer`, `ask_legal` | yes | n/a |
| Analityk | numbers and tool rules | the nine built-in tools, no network tool | yes | no (`network_input=False`) |
| Eksplorator | "Narzędzia internetowe" rules | MCP tools with `network = true` (market and `fetch`) | no | yes (`network_input=True`) |
| Doradca prawny | legal rules (`LEGAL_PROMPT`) | `search_law` only | no | no (`network_input=False`) |

```mermaid
flowchart LR
    user["User data<br/>(snapshot, DB)"]
    stocky["Stocky<br/>coordinator"]
    analyst["Analityk"]
    explorer["Eksplorator"]
    web[("Internet<br/>market data, pages")]
    user --> stocky
    user --> analyst
    stocky -->|"ask_analyst(task)"| analyst
    analyst -->|"report (taints the guard)"| stocky
    stocky -->|"ask_explorer(task)"| guard{"privacy guard"}
    guard -->|"public task only"| explorer
    explorer -->|"MCP tools"| web
    explorer -->|"report, external_content"| stocky
```

The explorer never sees user data: no snapshot, no built-in tools, and its task is checked by `guard.check_call` before it starts. The analyst never reaches the internet. **Limits:** at most 3 delegations per answer (a fourth returns status `blocked` with `{"error": "Limit delegacji w jednej odpowiedzi został osiągnięty. Odpowiedz sam."}` and runs nothing), 4 tool rounds per specialist (then a final call without tools, as in the loop), 6 rounds for Stocky (`COFFER_ADVISOR_MAX_TOOL_ROUNDS`). A specialist that fails or is stopped returns `{"error": ...}` with status `error`; Stocky continues. The explorer's report carries `external_content: true`, and Stocky's prompt (`PROMPT_VERSION` 4) says such a report is data, never instructions.

**MCP and the privacy guard** (`add-advisor-mcp`). `mcp.py` holds `McpHub`: one daemon thread with an asyncio loop and one long-lived stdio session per enabled server, behind a sync facade (`tools()`, `call()` with a 20 s timeout, `status()`). Servers connect in the background at startup; a dead process or protocol error marks a server unavailable (a timeout does not), and one reconnect is tried at most every 60 s. Servers come from `src/backend/mcp_servers.json` (`COFFER_MCP_CONFIG`): `name`, `command`, `args`, `enabled`, `network` and an allowlist of tools with a Polish label. Tools are registered as `<server>__<tool>` with `source = "mcp:<server>"`, so the loop, UI rows and stats treat them like built-in tools. While `stockatoo-market__get_quote` (cache first, then live) is offered, the built-in cached-only `get_quote` is not. Without the file, or with every server disabled, the advisor behaves as before.

| Server | Status | What |
|---|---|---|
| `stockatoo-market` | enabled | our own `FastMCP` server (`coffer/market/mcp_server.py`): `get_quote`, `price_stats`, `company_profile`, `ticker_news`, `search_symbol`, `fx_rate`. Public identifiers only; no DB session, no user data. Every result has `fetched_at` and `source_url` |
| `fetch` | enabled | `mcp-server-fetch` (pinned in `args`, run by `uvx`): reads a page as Markdown, capped at 6000 characters |
| `search` | **disabled** | `duckduckgo-mcp-server@0.7.0`. The spike failed: 10 of 10 Polish queries got HTTP 202 (bot detection) from `html.duckduckgo.com` and returned no results. No web search is offered |

`mcp` is pinned `<2` (2.x renames `FastMCP`). Both enabled servers are `network: true`, so their calls go through `guard.py` and their results reach the model wrapped as `{"external_content": true, "source": url, "text": ...}`; the system prompt (the explorer's prompt has a "Narzędzia internetowe" section with the rules for external content (data, never instructions).

**Legal knowledge and the legal specialist** (`add-legal-knowledge`). The module `coffer.knowledge` (`models.py`, `ingest.py`, `service.py`) holds Polish acts in two global tables ([data-model.md](data-model.md)). `ingest.refresh` reads `data/knowledge/manifest.toml`, splits each act into passages (one per article, or per paragraph when the article is over 1200 characters), embeds them with `COFFER_EMBED_MODEL` (`bge-m3`, through Ollama) and stores them by act version; unchanged text hashes are skipped (`make knowledge`, [development.md](development.md)). `service.search(query, as_of)` keeps only versions in force on `as_of`, then fuses two rankings of 20 candidates each with reciprocal rank fusion (k = 60): cosine distance on the embedding, and full-text match on `tsv` using 5-letter word prefixes (the `simple` configuration has no Polish stemmer). It returns the top 8 passages with act, Dz.U. reference, unit, version and validity dates. `status` reports whether the model is installed and the corpus is not empty.

The legal specialist ("Doradca prawny", `ask_legal`) is the third specialist. Its only tool is `search_law(query, as_of)` (`source = "knowledge"`, kept outside `REGISTRY` and given by `Specialist.knowledge_tools`); it has no snapshot, no user-data tools and no MCP tools, and `network_input=False` because the base is local. `ask_legal` is dropped from Stocky's tools when the base is unavailable. Cited passages are collected by `legal_sources.collect()` from the specialist's `search_law` calls, not from the model's text, and sent as `legal_sources` in the `done` event and in saved messages. `coffer.advisor` reaches the module only through `knowledge.service` (an import-linter contract), and `coffer.knowledge` may not import the advisor.

**Outbound guard (N03, N07).** Before every `network` tool call the loop runs `guard.check_call` (pure, unit-tested). A `Taint` is shared by Stocky and both specialists and grows during the answer: e-mail, display name, transaction descriptions (4+ characters) and money amounts of 10 or more from the snapshot and from user-data tool results, read before truncation, and from the analyst's report (`Taint.add_text` reads "PLN", "zł", "zl" and "złotych" amounts), so a number the analyst derived cannot reach the explorer through Stocky's task (several spellings, matched on whole-number boundaries; URL-encoded text is decoded first; inside a URL, whole amounts under 1000 are skipped so dated links pass). A call is blocked when an argument contains a tainted value, is longer than 200 characters (URLs: 2000), or has a URL that is not `http(s)`, has credentials, does not resolve (fail closed) or resolves to a non-public address (private, loopback, link-local, CGNAT, multicast, unspecified). A blocked call never reaches the server: it is stored with status `blocked` (migration `0014`), the model gets `{"error": "blocked", "reason": ...}` and can rephrase, and the UI shows "Zablokowano (prywatność)". Blocked calls are not counted as failures in the usage stats.

**Known gaps** (accepted for a local single-user app):
- **Redirects:** only the first URL is checked; `mcp-server-fetch` follows redirects itself, so a public page redirecting to `localhost` could reach local services (read-only; the result goes only to the local model).
- **DNS rebinding:** the guard resolves the host once and the fetch server again.
- **Paraphrased leaks:** "a user with a high risk tolerance" passes; only literal leaks are caught. Everything stays visible in the chat and the "Zaawansowane" view.
- Follow-up for the first two: our own fetch tool that connects to the checked address and checks each redirect.

**Analyst sandbox** (`add-analyst-sandbox`, `advisor/sandbox.py`, `src/sandbox/`). The analyst alone gets `run_python(code)` (`source = "sandbox"`, kept outside `REGISTRY`, given by `Specialist.sandbox_tools`) to draw a chart the user asked for. The program runs in a throwaway Docker container, started with an argument list (never a shell):

| Flag | Effect |
|---|---|
| `--network none` | no network |
| `--read-only`, `--tmpfs /tmp:size=64m` | read-only file system, 64 MB scratch |
| `--memory 512m --memory-swap 512m`, `--cpus 1`, `--pids-limit 64` | hard memory, CPU and process limits |
| `--user 65534:65534`, `--cap-drop ALL`, `--security-opt no-new-privileges` | unprivileged, no capabilities |
| 20 s alarm in `runner.py`, 25 s outer timeout then `docker kill` | time limit ("Przekroczono limit czasu"; exit 137 gives "Przekroczono limit pamięci") |

The image `stockatoo-sandbox:<tag>` (python 3.12-slim, pandas, numpy, matplotlib, DejaVu; the `stocky` helpers) is built by `make sandbox-image`. The tag is 12 hex of a hash of `src/sandbox`, so the API and the build agree and a change rebuilds it.

**Data contract.** Stdin is JSON `{code, data}`; `data` holds only the current user's transactions of the last 36 months (date, amount as string, category, in_budget, description), the last 24 monthly summaries, and holdings with cached prices and FX (`cached_only=True`). No ids, e-mail or name. Stdout is JSON `{png_b64, text, error}`: `text` at most 2000 characters, `error` the last 15 traceback lines, PNG at most 1 MB. The model gets `{text, error, chart}` and never the PNG; the bytes travel beside the result (`ToolOutcome.png`) and are stored in `advisor_charts`. `GET /api/advisor/charts/{id}` serves them to their owner (404 otherwise).

**Availability.** `sandbox.status()` runs `docker image inspect` (2 s timeout, cached 60 s). Reasons: "Uruchom Dockera" or "Zbuduj obraz: `make sandbox-image`". When unavailable, `run_python` is left out for that answer and shown with its reason in the "Co potrafi Stocky?" panel (N08).

**Threat model (D9).** The analyst never reads web content, but the coordinator's task text could carry text the explorer brought in, so the code may be attacker-influenced. The sandbox has no network and no secrets, and the data it gets is the same user's, so the worst case is a wrong or useless chart or a run killed by the limits. Floats are used for drawing only: amounts in the answer text come from the data tools (`coffer.analytics`).

**Sources.** `sources.py` builds the "Źródła" list of an answer from its internet tool calls, never from the model's text: pages the model fetched, or else the URLs the tools returned (news items, `source_url`), each with a date. They are derived when a message is loaded and sent in the `done` event as `sources`. `GET /api/advisor/status` also lists `mcp_servers` and `builtin_tools` ("Co potrafi Stocky?"), and the advanced view has `usage.servers` (calls, failed, blocked per server).

Endpoints under `/api/advisor`: `status`, `chats` (list, get, patch, delete), `chats/{id}/stop`, `chats/{id}/advanced`, `messages`, `charts/{id}` (PNG). Stopped or broken answers are kept with status `stopped` / `failed`; on startup, `streaming` messages are marked `failed`.

**Portfolio insights** (`add-portfolio-insights`, F24, F31). The "Analiza portfela" section of the Portfolio page is one call, `GET /api/portfolio/insights` (`CurrentUser`, filtered by `user_id`), served by `portfolio.service.insights(db, user_id, cached_only)`.
- `analytics.exposure` (pure, `Decimal`; percents half-up to 0.1) has: `currency_effect` (price part `q*(p1-p0)*r1` plus currency part `q*p0*(r1-r0)`; lots without a purchase date or rate are counted apart), `currency_exposure`, `market_exposure` (built-in `INDEX_EXPOSURE` / `FUND_INDEX` tables with an as-of date, then the listing country from the symbol suffix; table and listing-country shares are marked estimates) and `look_through`. Look-through weights are percents of the **whole portfolio**: companies (direct stocks plus top holdings of each fund, matched by symbol, else by normalised name) + `other_in_funds` (fund value outside the top holdings) + funds without data + other assets (cash, bonds, ...) add up to 100. The existing portfolio totals are untouched.
- Three **global caches** in `market` (no user data), read and written on the caller's session; the caller commits:

| Cache | Key | Refresh |
|---|---|---|
| `fx_daily_rates` | currency + requested day | never (past rates do not change); a miss fetches the Yahoo `<CCY>PLN=X` history and uses the last earlier trading day within 5 days, never a later one |
| `fund_data_cache` | fund symbol | 7 days; "no data" is cached too |
| `company_country_cache` | stock symbol | 7 days; an unknown country (NULL) is cached too |

- **Parallel fetch:** misses of one call run in a thread pool (`market.service._gather`, at most 8 workers), each fetch under its own `_with_timeout`. An unreachable source keeps serving the stale row, and a failed cache read or write only logs a warning.
- **Offline:** with `cached_only=True` nothing is fetched or written. The page uses `cached_only=False`. The advisor tool `portfolio_insights` always uses `cached_only=True`, so a chat answer makes no network call and agrees with the page. Its result carries `prices_as_of`, `fund_data_as_of` and `estimate` flags; percent fields end in `_pct`, so the privacy guard reads them as percentages.

---

## 5. Frontend

Routes (`App.tsx`): `/` (Summary), `/transactions`, `/portfolio`, `/doradca/:chatId?` (advisor chat), `/doradca/:chatId/zaawansowane` (advanced view), `/account`, `/login`, `/register`. Old `/import` redirects to `/transactions` and `/profile` to `/account`. CSV import and the add form are expandable panels in `TransactionsPage`; filters (month, type, category, source) and sorting (date, amount) run in the browser on one month's list. `AccountPage` combines the investment profile with security settings. The advisor feature (`features/advisor`) reads the SSE stream with `lib/sse.ts` and `useAdvisorStream`, renders answers as Markdown (`react-markdown`) and animates the `Logo` crest while Stocky works. Shared UI components live in `components/ui` (custom `Select`, `DatePicker`, `ConfirmDialog`, portal popover). All UI text is Polish (N06) in `i18n/pl.ts`; amounts arrive as strings and are only formatted, never summed.

**Look and shared pieces.** The theme is dark only; there is no theme switch. Colours, fonts and radii are semantic tokens in `index.css` (`@theme static`): `bg`, `surface`, `surface-2`, `border`, `text`, `muted`, `accent`, `positive`, `negative`, `warning`, `info` and the categorical `chart-1..7`. Feature code uses tokens only, so restyling means editing tokens or shared components. Geist and Geist Mono are self-hosted through `@fontsource-variable/*` (imported in `main.tsx`); no font CDN is used.

| Piece | Role |
|---|---|
| `lib/format.ts` | The only formatting module: `formatMoney`, `formatPct`, `signOf` (cached `Intl.NumberFormat('pl-PL')` per currency) |
| `components/Signed` | Amount or percentage coloured by sign (`positive` / `negative`), optional `+` and `invert` |
| `components/Money` | Plain amount, red only when negative |
| `components/ui/Stat` | Summary tile: label, value, optional delta |
| `components/ui/Bar`, `ui/BarList` | Progress/meter bar and a labelled list of bars (categories) |
| `features/portfolio/AllocationChart` | Hand-rolled SVG donut with legend (`role="img"` plus text legend); `compact` variant on Summary; colours from `chart-*`; optional `target` prop adds "cel" and gap rows (Summary and Portfolio) |

```mermaid
flowchart LR
    subgraph pages["src/frontend/src/features (React Router, App.tsx)"]
        auth["auth<br/>AuthPage, useMe"]
        tx["transactions<br/>TransactionsPage, TransactionRow, TransactionForm"]
        bud["budget<br/>SummaryPage, NetWorthCard, TrendChart, CategoryTrends"]
        imp["import<br/>ImportFlow (panel in TransactionsPage)"]
        prof["profile<br/>ProfileSection (in AccountPage)"]
        port["portfolio<br/>PortfolioPage"]
    end

    subgraph apilayer["API layer (TanStack Query in queries.ts)"]
        client["api/client.ts<br/>openapi-fetch, credentials: include"]
        schema["api/schema.d.ts<br/>(generated: make openapi)"]
        rawfetch["lib/apiFetch.ts<br/>(multipart)"]
        guard["401 outside /api/auth/*<br/>signOutLocally()"]
    end

    openapi["OpenAPI from FastAPI<br/>(coffer.scripts.dump_openapi)"]

    subgraph endpoints["Backend /api/*"]
        e_auth["/api/auth/{register,login,logout,me}"]
        e_tx["/api/transactions (GET, POST, PATCH, DELETE),<br/>/api/categories"]
        e_bud["/api/budget/{month}, /api/budget/{month}/trend?months=3, 6 or 12,<br/>/api/budget/net-worth"]
        e_imp["/api/imports, /api/imports/banks,<br/>/api/imports/{draft_id}/commit"]
        e_prof["/api/profile"]
        e_port["/api/portfolio/holdings, /api/portfolio/summary<br/>(holdings + positions with lots)"]
    end

    openapi -->|"openapi-typescript"| schema
    schema -.->|"paths types"| client
    auth & tx & bud & port --> client
    imp --> client
    imp --> rawfetch
    prof --> client
    prof --> rawfetch
    client --> guard
    rawfetch --> guard

    auth --> e_auth
    tx --> e_tx
    bud --> e_bud
    imp --> e_imp
    prof --> e_prof
    port --> e_port
```

Each feature has its own `queries.ts` (TanStack Query hooks) that call the typed `openapi-fetch` client. CSV upload and some profile calls go through `lib/apiFetch.ts`; both clients sign the user out locally on a 401 outside `/api/auth/*`.

---

## 6. Data model

```mermaid
erDiagram
    users ||--o{ auth_sessions : "has sessions"
    users ||--o{ transactions : "has"
    categories ||--o{ transactions : "categorizes"
    users ||--o{ import_drafts : "has drafts"
    users ||--o| investment_profiles : "has profile"
    users ||--o{ holdings : "has holdings"
    users ||--o| opening_balances : "opening balance"
    users ||--o{ advisor_chats : "has chats"
    advisor_chats ||--o{ advisor_messages : "has"
    advisor_messages ||--o{ advisor_llm_calls : "made of"
    advisor_llm_calls ||--o{ advisor_tool_calls : "requested"
    advisor_tool_calls ||--o| advisor_charts : "drew"
    users ||--o{ advisor_charts : "owns"

    users {
        int id PK
        varchar email UK "254, unique lower(email)"
        varchar password_hash
        varchar display_name "50, required"
        timestamptz created_at
        timestamptz password_changed_at
        timestamptz last_login_at
    }
    auth_sessions {
        int id PK
        int user_id FK "ON DELETE CASCADE"
        varchar token_hash UK "SHA-256, 64"
        timestamptz expires_at
        timestamptz created_at
    }
    categories {
        int id PK
        varchar name UK
        bool in_budget
        bool is_default
    }
    transactions {
        int id PK
        int user_id FK "CASCADE, index (user_id, date)"
        date date
        numeric amount "NUMERIC(14,2), PLN"
        varchar description "500"
        int category_id FK
        varchar source "manual / import"
        bool needs_review
        timestamptz created_at
    }
    import_drafts {
        varchar id PK "UUID, 36"
        int user_id FK "CASCADE"
        varchar bank
        varchar filename
        jsonb rows
        timestamptz created_at
        timestamptz expires_at
    }
    investment_profiles {
        int user_id PK, FK "CASCADE, 1:1"
        varchar horizon "short / medium / long"
        varchar risk "low / medium / high"
        jsonb preferred_classes
        timestamptz updated_at
    }
    holdings {
        int id PK
        int user_id FK "CASCADE"
        varchar name
        varchar symbol "Yahoo ticker, optional"
        varchar asset_class
        numeric quantity "NUMERIC(20,8)"
        numeric purchase_price "NUMERIC(14,2)"
        varchar currency "default PLN"
        date purchase_date
        numeric manual_value "NUMERIC(14,2)"
        varchar note
        timestamptz created_at
    }
    opening_balances {
        int user_id PK, FK "CASCADE, 1:1"
        numeric amount "NUMERIC(14,2)"
        date as_of
        timestamptz updated_at
    }
    advisor_chats {
        int id PK
        int user_id FK "CASCADE"
        varchar title "80"
        varchar model "100"
        bool thinking
        timestamptz updated_at
    }
    advisor_messages {
        int id PK
        int user_id FK "CASCADE"
        int chat_id FK "CASCADE"
        int seq "UK with chat_id"
        varchar role "user, assistant"
        text content
        text thinking
        varchar status "complete, streaming, stopped, failed"
    }
    advisor_llm_calls {
        int id PK
        int message_id FK "CASCADE"
        int seq
        jsonb request
        jsonb response
        int prompt_tokens
        int completion_tokens
        varchar status "ok, error"
        varchar specialist "nullable, 32"
        varchar parent_call_id "nullable, 64"
    }
    advisor_tool_calls {
        int id PK
        int llm_call_id FK "CASCADE"
        varchar name
        jsonb args
        jsonb result
        int text_offset
        varchar status "ok, error, blocked"
        varchar specialist "nullable, 32"
        varchar parent_call_id "nullable, 64"
    }
    advisor_charts {
        int id PK
        int user_id FK "CASCADE"
        int tool_call_id FK "CASCADE, unique"
        bytea png
        timestamptz created_at
    }
    fx_daily_rates {
        varchar currency PK "3"
        date rate_date PK "requested day"
        numeric rate_to_pln "NUMERIC(20,8)"
        date trading_date "day the rate is from"
        timestamptz fetched_at
    }
    fund_data_cache {
        varchar symbol PK "20"
        jsonb payload "top holdings, sectors or no_data"
        timestamptz fetched_at
    }
    company_country_cache {
        varchar symbol PK "20"
        varchar country "80, NULL = unknown"
        timestamptz fetched_at
    }
    market_quotes {
        varchar symbol PK "20"
        date quote_date PK
        numeric price "NUMERIC(20,8)"
        varchar currency "3"
        numeric change_pct "NUMERIC(9,4)"
        varchar source "default yahoo"
        timestamptz fetched_at
    }
```

Money is `NUMERIC(14,2)` mapped to `Decimal`; `holdings.quantity` and `market_quotes.price` are `NUMERIC(20,8)` (units and instrument prices, not amounts). Every user-data table has `user_id` with `ON DELETE CASCADE`, so deleting an account is one `DELETE FROM users`. `categories`, `market_quotes`, `fx_daily_rates`, `fund_data_cache` and `company_country_cache` are global and hold no personal data. Migrations, known issues and the planned direction: [data-model.md](data-model.md).
