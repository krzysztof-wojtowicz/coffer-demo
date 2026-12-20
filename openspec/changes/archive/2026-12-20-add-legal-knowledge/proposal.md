# Proposal

## Why
Users ask Stocky about taxes and accounts: "Czy zapłacę podatek Belki od ETF-u na IKE?", "Ile mogę wpłacić na IKZE w 2027?", "Czym jest OKI?". An 8–9B model answers these from memory, which is outdated or wrong. Polish rules change every year (IKE/IKZE limits), and the act on personal investment accounts (OKI) takes effect on 2027-01-01. Answers need to come from the current text of the acts, with the article and version cited.

## What Changes
- **Knowledge base of Polish acts.** A local corpus, split by article (and paragraph where long). Each passage keeps its act, unit ("art. 30a ust. 1 pkt 2"), Dziennik Ustaw reference, version date, effective dates and source URL. First set:
  - the PIT act (personal income tax, including the 19% capital-gains tax)
  - the IKE/IKZE act
  - the OKI act (Dz.U. 2026 poz. 1098, in force from 2027-01-01)
  - the PPK act

  Acts are not protected by copyright (art. 4 of the copyright act), so the corpus texts can live in the repository.
- **Local search.** Hybrid search: semantic, with a multilingual embedding model on Ollama, plus full-text. Only passages in force on a date (today, or a date the question asks about) are searched. Everything runs locally.
- **Legal advisor specialist ("Doradca prawny").** A third specialist next to "Analityk" and "Eksplorator", with one tool, `search_law`. It writes a report that cites passages, and gets no user data and no internet tools. Stocky combines it with the analyst for personal numbers (e.g. "ile zaoszczędzę na IKZE przy moich dochodach").
- **"Podstawa prawna" under answers.** A list of the cited passages, with act, unit, version date and a link to ISAP. Like "Źródła", it is derived from the stored tool calls, not from the model's text. A legal answer shows "To nie jest porada prawna ani podatkowa." under it.
- **Availability in the tools panel.** "Co potrafi Stocky?" shows each specialist's status; the legal advisor is "niedostępny" with a reason when the embedding model or the corpus is missing.
- **Corpus refresh.** `make knowledge` (re)builds the corpus from a manifest that lists every kept version of each act. A new version keeps the old one for questions about past dates.

Out of scope:
- Court rulings, tax interpretations (KIS) and commentary.
- Downloading acts at chat time. The corpus is built ahead of time.
- Treasury bond terms and other non-act documents (possible follow-up).
- Legal advice on the user's personal tax return.

## Capabilities

### New Capabilities
- `legal-knowledge`: the corpus of acts with versions and effective dates, local hybrid search filtered by date, and the refresh command.

### Modified Capabilities
- `advisor`: adds the legal advisor specialist, the "Podstawa prawna" list, the legal disclaimer and the knowledge-base availability (F35, N03, N07, N08); extends the specialist list, the tools panel (specialist status) and the presets.

## Impact
- Infrastructure:
  - Compose image `postgres:16` becomes `pgvector/pgvector:pg16` (same Postgres 16, plus the `vector` extension)
  - Ollama model `bge-m3` (~1.2 GB) alongside the chat model (default `qwen3:8b`); both fit in 16 GB
- Backend:
  - new module `coffer.knowledge` (`models.py`, `service.py`, `ingest.py`) and the script `coffer.scripts.build_knowledge`
  - new dependency `pgvector` (SQLAlchemy `Vector` type); the manifest is TOML, read with the standard `tomllib`
  - one reversible migration (the next free number after the head at implementation time; `0018` if `add-analyst-sandbox` lands first): extension plus two global tables, no user data
  - the `search_law` tool, the `legal` specialist, the legal sources and the specialist status in `coffer.advisor`
  - import-linter: `coffer.knowledge` must not import the advisor; the advisor uses only `knowledge.service`
- Data: `data/knowledge/` with `manifest.toml` and the act texts.
- API: `MessageOut` and the SSE `done` event carry `legal_sources`; `SpecialistInfoOut` gets `status` and `reason`. Regenerate `openapi.json` and `schema.d.ts`.
- Frontend: "Podstawa prawna" block, disclaimer, specialist status and a new preset in `features/advisor`.
- Builds on the archived `add-advisor-orchestration`. Independent of `add-analyst-sandbox` and `add-explorer-opportunities` except for the migration chain.
