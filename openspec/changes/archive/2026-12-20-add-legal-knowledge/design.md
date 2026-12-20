# Design

## Context
- `add-advisor-orchestration` is archived. A specialist is a `Specialist` record in `advisor/specialists.py` (prompt, `builtin_tools`, `mcp_tools`, `snapshot`, `network_input`); `Specialist.gets(tool)` picks its tools from the answer's registry, and each record becomes an `ask_<name>` tool for Stocky. `MAX_DELEGATIONS = 3`, `SPECIALIST_ROUNDS = 4`.
- `gets()` hands every `source == "builtin"` tool to the analyst, and `REGISTRY` in `advisor/tools.py` is the analyst's tool set. A new tool that only one specialist may use needs its own source.
- "Źródła" are not stored: `sources.collect()` derives them from the stored tool calls, both for the SSE `done` event and for `get_chat`.
- The status endpoint lists specialists as `SpecialistInfoOut(label, tools)`, with no status; only MCP servers have one.
- Postgres 16 runs in Compose from `postgres:16`; tests create `COFFER_TEST_DB` and run Alembic. Ollama serves the chat model, default `qwen3:8b` (~5 GB); `bge-m3` (~1.2 GB) fits next to it, also next to `qwen3.5:9b`, on 16 GB.
- The roadmap picked `bge-m3` (strong in Polish) over `nomic-embed-text`, and pgvector. The archived `add-advisor-chat` design D5 says RAG is for text corpora, not the user's own data.
- The OKI act was confirmed on 2026-12-19: Dz.U. 2026 poz. 1098, passed 2026-07-03, in force from 2027-01-01.

## Goals / Non-Goals

**Goals:**
- Answers grounded in cited, dated passages, and honest "no source" answers.
- Fully local at chat time, and reproducible from a manifest.

**Non-Goals:**
- A general document store or user uploads.
- Reranking with a second model. It might not fit in memory, and the spike decides if it is needed.

## Decisions

**D1. pgvector in our Postgres, not a separate vector DB.** One database, the existing backups and tests. A Chroma or Qdrant container would add a service for a corpus of ~2–3k passages. The image becomes `pgvector/pgvector:pg16`. The migration runs `CREATE EXTENSION IF NOT EXISTS vector` and creates:
- `knowledge_documents (id, act_key, title, dz_u_ref, version_date, in_force_from, in_force_to NULL, source_url, sha256, created_at)`, unique `(act_key, version_date)`
- `knowledge_passages (id, document_id FK CASCADE, ord, unit, text, embedding vector(1024), tsv tsvector GENERATED ALWAYS AS (to_tsvector('simple', text)) STORED)`, with a GIN index on `tsv`

No vector index: an exact cosine scan of ~3k rows takes milliseconds and stays correct under the date filter, which an HNSW index would apply after the scan. Add one only if the corpus grows by an order of magnitude.

These are global tables with no `user_id`, so the users-cascade rule does not apply. `coffer.knowledge.models` uses `pgvector.sqlalchemy.Vector`.

**D2. Corpus and manifest.** `data/knowledge/manifest.toml` lists, per act, its key and title, and per **version**: Dziennik Ustaw reference, version date, `in_force_from`, optional `in_force_to`, ISAP URL and the path of the text file under `data/knowledge/acts/`. A version's `in_force_to` defaults to the next version's `in_force_from`. The consolidated texts are downloaded once from ISAP, converted to plain text and committed. This is allowed because acts are excluded from copyright (art. 4 pkt 1), and it keeps `make knowledge` offline and deterministic. TOML avoids a YAML dependency (`tomllib` is in the standard library).

**D3. Splitting.** Split on `Art. N[a-z]*` headings. Articles over ~1200 characters are split further on `ust.` and keep the article in the unit label. The text sent to the embedder is prefixed with the act title and unit, which improves recall for short passages; the stored `text` is the passage alone.

**D4. Embeddings.** `coffer.knowledge` calls Ollama `/api/embed` with `bge-m3` (1024 dimensions) through `httpx` at `settings.ollama_url`, batched 32 at a time, behind a small `Embedder` protocol so tests inject a deterministic fake. The model name is a setting, `COFFER_EMBED_MODEL` (default `bge-m3`).

**D5. Hybrid search.** `knowledge.service.search(db, embedder, query, as_of, limit=8)`:
1. Restrict both candidate queries to documents in force on `as_of`: `in_force_from <= as_of AND (in_force_to IS NULL OR as_of < in_force_to)`. Filtering first means passages from other versions never crowd out valid ones.
2. Take the top 20 by cosine distance and the top 20 by `ts_rank` with `websearch_to_tsquery('simple', query)` (Postgres has no built-in Polish dictionary).
3. Combine with reciprocal rank fusion (k=60) and return the top `limit` as `Passage` dataclasses (act title, `dz_u_ref`, unit, text, version date, in-force dates, ISAP URL).

The `search_law(query, as_of?)` tool wraps it: `as_of` defaults to `ctx.today`, and the result is a list of passages whose numbers continue across the calls of one answer (the counter lives in the tool context), so a cited `[n]` names exactly one passage; each is (~400 tokens each, ~3.2k at most).

**D6. Legal specialist.** `search_law` is a `Tool` with `source="knowledge"`, kept out of `REGISTRY` so the analyst and Stocky never get it. `Specialist` gets a `knowledge_tools: bool` flag, and `gets()` also returns tools with `source == "knowledge"` when it is set. The new record:
- `legal`, "Doradca prawny", "Doradca prawny szuka w ustawach…"
- `builtin_tools=False`, `mcp_tools=False`, `knowledge_tools=True`, `snapshot=False`, `network_input=False` (the tool is local, so the task needs no outbound guard)

Prompt (`LEGAL_PROMPT` in `prompt.py`):
- Answer only from the returned passages, citing them as [1], [2].
- When nothing relevant is returned, say so.
- Mention when a rule starts or ends on a date; pass `as_of` when the task names a date or year.
- Never estimate personal amounts; Stocky gets those from the analyst.

The coordinator prompt gains a routing rule and two examples (legal question → `ask_legal`; legal + personal numbers → `ask_legal`, then `ask_analyst`), and `PROMPT_VERSION` goes up.

**D7. Legal sources.** A new `legal_sources.collect()` in `advisor/` mirrors `sources.collect()`: from one answer's `search_law` calls with status `ok`, it lists the passages whose number the legal report cites (`[n]`); if the report cites no returned passage, the list is empty (an answer without a source shows no "Podstawa prawna" and no disclaimer). Items are unique by (act, unit, version date). They are derived from stored tool calls, so nothing new is stored: `MessageOut.legal_sources` in `get_chat` and `legal_sources` in the SSE `done` event. The frontend shows "Podstawa prawna" and the disclaimer whenever the list is non-empty.

**D8. Availability.** `knowledge.service.status(db, ollama_url)` returns `available`, or `unavailable` with a reason: the embed model is missing from Ollama's `/api/tags` ("Zainstaluj model `bge-m3`") or `knowledge_passages` is empty ("Uruchom `make knowledge`"). When it is unavailable, `ask_legal` is left out of Stocky's tools for that answer, and the coordinator prompt says the knowledge base is unavailable so legal questions are answered with that. `SpecialistInfoOut` gains `status` and `reason`; the analyst and explorer are always `available`.

## Risks / Trade-offs
- [Retrieval misses the right article] → Hybrid search, title prefixes and a spike: 15 known question-to-article pairs, accepted when the right article is in the top 8 for at least 12. Tune the split size or weights if it falls short.
- [The model cites but misreads a passage] → Passages are shown verbatim in the nested tool row, "Podstawa prawna" links to ISAP, and the disclaimer is always shown.
- [In-force dates are approximate] → A consolidated text bundles amendments with different start dates. The manifest's dates follow the consolidated text; an amendment that starts later is added as its own version. Dates before the first version's start have no passages (decided 2026-12-20: keep the consolidated-text dates rather than backdate them); older consolidated texts can be added as versions.
- [Corpus goes stale] → The manifest has version dates, `make knowledge` reports what it processed, and there is a yearly review task in the roadmap.
- [Image switch breaks local databases] → `pgvector/pgvector:pg16` is Postgres 16 with the extension, so the data directory is compatible. The docs tell developers to `make db-down && make db-up`.
- [Migration numbers collide with sibling changes] → Each change takes the next free number and chains `down_revision` to the head it finds; `make migrate` must show one head.

## Retrieval spike (task 2.2)
Run on 2026-12-20 with `bge-m3` over the built corpus (4 acts, 2442 passages), `as_of` 2027-03-01, top 8: **13 of 15** question-to-article pairs hit (PIT 30a/30b, IKE art. 3/13/13a/34, PPK art. 26/31/32, OKI art. 2/3/25). The two misses were the IKZE tax relief in PIT art. 26 and the 10% flat tax on IKZE withdrawals. The full-text side uses an OR of 5-letter word prefixes, because Polish inflection defeats exact words and Postgres has no Polish stemmer. Passages longer than 3000 characters are cut on their points (`art. 21 ust. 1 pkt 1–3b`).

## Migration Plan
Change the Compose image, run the migration, `ollama pull bge-m3`, then `make knowledge`. Downgrade drops the two tables and the extension. Without the corpus or the model, the legal specialist is simply off.

## Open Questions
- The exact consolidated-text versions (tekst jednolity) of the PIT, IKE/IKZE and PPK acts to commit. Resolved on 2026-12-20: PIT Dz.U. 2026 poz. 592, IKE/IKZE Dz.U. 2026 poz. 91, PPK Dz.U. 2026 poz. 192, plus the OKI act poz. 1098. Amendments published after these texts (and the OKI act's changes to PIT from 2027-01-01) are not in the corpus yet; they come with the next consolidated text.
