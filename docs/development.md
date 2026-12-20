# Development guide

How to run Stockatoo locally and test it. The app runs locally only; there is no production deployment. The product from a user's point of view is in the [README](../README.md); the design is in [architecture.md](architecture.md). Commands run from the repository root.

> The product is called Stockatoo; the code name and Python package stay `coffer` (also `coffer_session`, `COFFER_*`, the database and Make targets).

Stockatoo is a personal-finance app, built at Warsaw University of Technology for *Software Engineering 1* (specification) and *Building AI Agents in .NET* (agent integration; Python agreed with the lecturer).

## 1. Requirements

| Tool | Version | Why | macOS (Homebrew) |
|---|---|---|---|
| Git | any | clone the repo | `brew install git` |
| Docker Desktop | current | Postgres 16 in a container; also runs the chart sandbox | `brew install --cask docker` |
| uv | current | installs Python 3.12 and backend dependencies | `brew install uv` |
| Node.js + npm | >= 20 | frontend (React, Vite) | `brew install node` |

On Linux use your package manager; on Windows use WSL2 with Docker integration and `make`. Free ports needed: 5432 (Postgres), 8000 (API), 5173 (frontend).

## 2. First run

| Step | Command | What it does |
|---|---|---|
| 1 | `git clone <repo-url> coffer && cd coffer` | get the code |
| 2 | `cp .env.example .env` | optional config; defaults work without it |
| 3 | `make setup` | backend (`uv sync`) and frontend (`npm install`) dependencies, and the sandbox image (a warning if Docker is down; charts stay off) |
| 4 | `make db-up` | start Postgres (with pgvector) in Docker and wait until ready |
| 5 | `make migrate` | create the schema and system categories (Alembic) |
| 6 | `make seed` | demo account and 3 months of transactions (re-runnable) |
| 7 | `make dev-api` | API on `http://localhost:8000` (terminal 1) |
| 8 | `make dev-web` | frontend on `http://localhost:5173` (terminal 2) |

Log in at <http://localhost:5173> with `demo@coffer.local` / `coffer-demo-2026`. Check: `curl localhost:8000/api/health` returns `ok`.

## 3. Configuration

`COFFER_*` environment variables, from the process or `.env` in the repo root. All optional.

| Variable | Default | Meaning |
|---|---|---|
| `COFFER_DATABASE_URL` | `postgresql+psycopg://coffer:coffer@localhost:5432/coffer` | database URL |
| `COFFER_ALLOWED_ORIGINS` | `["http://localhost:5173","http://localhost:8000"]` | origins allowed for state-changing requests (JSON list or comma-separated; the old `COFFER_ALLOWED_ORIGIN_REGEX` is no longer used and is ignored) |
| `COFFER_SESSION_TTL_DAYS` | `14` | session lifetime |
| `COFFER_COOKIE_SECURE` | `false` | `true` behind HTTPS |
| `COFFER_COOKIE_SAMESITE` | `lax` | `lax` or `strict` |
| `COFFER_PRICE_REFRESH_MINUTES` | `0` | background quote refresh every N minutes (1–1440); `0` = off; manual: `make prices` |
| `COFFER_OLLAMA_URL` | `http://localhost:11434` | Ollama server used by the advisor |
| `COFFER_OLLAMA_MODEL` | `qwen3:8b` | default model for new chats |
| `COFFER_OLLAMA_NUM_CTX` | `16384` | context window sent to Ollama (min 2048) |
| `COFFER_OLLAMA_TIMEOUT_S` | `120` | idle read timeout per LLM call, in seconds |
| `COFFER_EMBED_MODEL` | `bge-m3` | Ollama embedding model of the legal knowledge base (1024 dimensions, matching `vector(1024)`; another model needs a new migration and a rebuild) |
| `COFFER_ADVISOR_MAX_TOOL_ROUNDS` | `6` | max LLM and tool rounds per answer |
| `COFFER_MCP_CONFIG` | `src/backend/mcp_servers.json` | MCP servers of the advisor (see below) |

### Advisor (Ollama)
Optional: the app and tests run without it, but the "Doradca" chat needs it.
1. Install Ollama from <https://ollama.com> and start it (`ollama serve`; the desktop app does this itself).
2. `ollama pull qwen3:8b` (the default; `qwen3.5:9b` also works; any installed model that supports tool calling shows up in the model picker).
3. Run `make migrate` so migrations `0013` and `0016` create the advisor tables and the specialist columns.
4. Open "Doradca" in the app. If Ollama is down, the page shows "Stocky jest offline" and saved chats stay readable.

### Charts (Docker sandbox)
Optional: the analyst draws charts by running Python in a Docker container (see [architecture.md](architecture.md) §4). It needs Docker running and the image `stockatoo-sandbox:<tag>`. `make setup` builds it (first build about 2 min, 402 MB); rebuild with `make sandbox-image`, for example after Docker was down during setup or `src/sandbox` changed. Without Docker or the image the app works and Stocky says charts are unavailable; the "Co potrafi Stocky?" panel shows "Uruchom Dockera" or "Zbuduj obraz: `make sandbox-image`". Run `make migrate` for `0018`.

### Legal knowledge base (`make knowledge`)
Needed only by the "Doradca prawny" specialist; without it Stocky answers everything else as before.
1. **Image switch (once).** Compose now uses `pgvector/pgvector:pg16` (Postgres with the `vector` extension). On an existing checkout run `make db-down && make db-up && make migrate`; the data volume carries over, and migration `0017` creates the extension and the tables.
2. `ollama pull bge-m3` (the embedding model, `COFFER_EMBED_MODEL`).
3. `make knowledge` reads `data/knowledge/manifest.toml`, splits each act by article (long articles by paragraph), embeds the passages through Ollama and prints one line per act. It is re-runnable: a version whose file text hash (SHA-256) is unchanged is skipped, and a new `[[acts.versions]]` entry only adds that version. A change to the splitting code does not change any hash, so to re-split delete the rows in `knowledge_documents` (passages cascade) and run `make knowledge` again.
4. The panel "Co potrafi Stocky?" shows the specialist as unavailable with "Zainstaluj model `bge-m3`" or "Uruchom `make knowledge`" until steps 2 and 3 are done.

Corpus (consolidated texts from ISAP, plain text in `data/knowledge/acts/`; one version per act, so far):

| Act | Key | Dz.U. | Version date | In force from |
|---|---|---|---|---|
| PIT | `pit` | 2026 poz. 592 | 2026-04-30 | 2026-04-30 |
| IKE and IKZE | `ike-ikze` | 2026 poz. 91 | 2026-01-28 | 2026-01-28 |
| PPK | `ppk` | 2026 poz. 192 | 2026-02-19 | 2026-02-19 |
| OKI (personal investment accounts) | `oki` | 2026 poz. 1098 | 2026-08-18 | 2027-01-01 |

**Gaps.** A consolidated text covers only amendments published before its date. Later amendments are not in the corpus, for example the PIT changes that the OKI act makes from 2027-01-01. Each version is in force from its consolidated text's date (e.g. PIT from 2026-04-30), so a question about an earlier date ("PIT za 2025") finds no passage and Stocky says the knowledge base has no source; add the older consolidated text as its own version to cover it. Add a newer consolidated text as another `[[acts.versions]]` entry (the old version stays, with its end date set from the next one). Treasury bonds, crypto and a PIT-38 guide are not covered ([roadmap.md](roadmap.md)). Tests use a fake embedder and a small fixture corpus, never Ollama.

All other advisor tests use a scripted fake LLM. The tests marked `ollama` do real round trips and are skipped when Ollama is unreachable; with delegation they are slow, so for a quick run use `make test-backend ARGS='-m "not ollama"'`. To run them: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor -m ollama"`.

### MCP servers (market data, web pages)
Stocky uses MCP servers listed in `src/backend/mcp_servers.json`; they start with the API. `make setup` pre-fetches the pinned `mcp-server-fetch` with `uvx` (needs the internet once; offline, that server is just unavailable). Web search (`search`) is `enabled: false`: the `duckduckgo-mcp-server` spike hit bot detection and returned nothing. Run migration `0014` (`make migrate`) for the `blocked` status.

Try our market server on its own with `make mcp-market` (stdio). To connect a client, point it at the same command:
- MCP Inspector: `npx @modelcontextprotocol/inspector make mcp-market`
- Claude Desktop: add a server to `claude_desktop_config.json` with `command` `uv` and `args` `["run", "--directory", "<repo>/src/backend", "python", "-m", "coffer.market.mcp_server"]`; it appears as `stockatoo-market`.

Tests: the fake MCP server (`tests/advisor/fake_mcp_server.py`) runs over real stdio, so they need no internet. Two smoke tests are marked `internet` (and also need Ollama with the default model); they are skipped otherwise: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor -m 'ollama or internet'"`.

## 4. Troubleshooting

| Symptom | Fix |
|---|---|
| `make db-up` fails | start Docker Desktop and retry |
| `make migrate` fails on `CREATE EXTENSION vector` | the old `postgres` image is still running: `make db-down && make db-up` |
| "port is already allocated" | free the port (`lsof -i :5432`) or stop the other server |
| clean database | `docker compose down -v`, then `make db-up && make migrate && make seed` |

## 5. Code layout

```text
coffer/
├── CLAUDE.md, .claude/   agent setup (see docs/agents.md)
├── openspec/             specs (source of truth for behaviour) and changes
├── docs/                 architecture, data model, roadmap, history
├── data/fixtures/        fictional test data (csv/testbank-2026-10.csv)
├── docker/               Postgres init (test database)
├── compose.yaml          Postgres 16
├── Makefile              project commands
└── src/
    ├── backend/          Python 3.12, FastAPI, SQLAlchemy, Alembic
    │   ├── alembic/      migrations
    │   ├── tests/        tests, one folder per module
    │   └── coffer/
    │       ├── main.py       FastAPI app, /api/health
    │       ├── core/         config, DB, money (quantize), months, origin check
    │       ├── accounts/     registration, login, sessions, CurrentUser
    │       ├── transactions/ transactions and categories
    │       ├── imports/      CSV import: parser, banks, categorization, de-duplication
    │       ├── budget/       month view, trends, net worth
    │       ├── cash/         opening balance
    │       ├── analytics/    pure functions for totals and shares
    │       ├── profile/      investment profile
    │       ├── portfolio/    holdings and valuation
    │       ├── market/       Yahoo Finance quotes and FX, price job, MCP server
│       ├── advisor/      Stocky: LLM, tools, loop, MCP hub, privacy guard
    │       └── scripts/      dump_openapi, seed_demo, refresh_prices
    └── frontend/         React, TypeScript, Vite
        └── src/
            ├── features/     auth, transactions, import, budget, profile, portfolio
            ├── components/   shared components; ui/ holds the primitives
            ├── api/          HTTP client and types generated from OpenAPI
            ├── lib/          money, months, errors, react-query helpers
            └── i18n/         Polish UI strings (pl.ts)
```

## 6. Tests and quality

| Command | What it does |
|---|---|
| `make check` | everything: lint, backend tests, frontend checks |
| `make lint` | ruff, pyright, import-linter |
| `make test-backend ARGS="tests/accounts"` | backend tests (all without `ARGS`) |
| `make check-web` | tsc, vitest and the frontend build |
| `make openapi` | dump OpenAPI and regenerate TypeScript types |
| `make prices` | fetch quotes into `market_quotes` once |
| `make sandbox-image` | build the chart sandbox image (needs Docker) |
| `make mcp-market` | run the `stockatoo-market` MCP server over stdio |

Backend tests live in `src/backend/tests/<module>`, frontend tests next to the code (`*.test.ts(x)`). Tests use a separate database (`coffer_test` by default); set `COFFER_TEST_DB=coffer_test_<module>` so parallel runs don't wipe each other's data. `yfinance` is mocked in tests, so tests never hit the network (except the `internet` smoke tests). Tests marked `docker` run the real sandbox container and are skipped when Docker or the image is unavailable; the other sandbox tests fake it.

## 7. Checks before pushing
There is no CI: checks run locally. Before pushing, run:
- `make check` (lint, backend tests, frontend checks);
- `make openapi` if the API changed, and commit `schema.d.ts`;
- the Alembic checks from [data-model.md](data-model.md#testing) if you added a migration.

`make check-web-clean` reinstalls frontend dependencies from the lockfile before checking. Dependencies aren't updated automatically, so bump them deliberately.

## 8. Working with AI agents
See [agents.md](agents.md) and [`CLAUDE.md`](../CLAUDE.md).
