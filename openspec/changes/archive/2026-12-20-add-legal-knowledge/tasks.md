# Tasks: add-legal-knowledge

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Builds on the archived `add-advisor-orchestration`. It can run in parallel with `add-analyst-sandbox` and `add-explorer-opportunities`: different files, except `specialists.py`/`prompt.py` (small additive edits) and the migration chain (take the next free number, keep one head). Tests use a fake embedder (deterministic vectors) and a small fixture corpus, never Ollama.

## 1. Infrastructure and corpus (I-BE)

- [x] 1.1 I-BE: switch `compose.yaml` to `pgvector/pgvector:pg16`, add the `pgvector` dependency, and add the migration (next free number; extension, `knowledge_documents`, `knowledge_passages` with the generated `tsv` and its GIN index; D1, reversible). Verify: `make db-down && make db-up && make migrate`, `alembic heads` shows one head, and downgrade by one plus `upgrade head` succeed.
- [x] 1.2 I-BE: add `data/knowledge/manifest.toml` and the plain-text acts (PIT, IKE/IKZE, OKI Dz.U. 2026 poz. 1098, PPK) from ISAP (D2), with version and in-force dates. Verify: each manifest version has a file, an ISAP URL and dates.

## 2. Knowledge module (I-BE, T)

- [x] 2.1 I-BE: add `coffer.knowledge` (`models.py`; `ingest.py` with splitting D3 and versioned refresh; `service.py` with the `Embedder` protocol and Ollama embedder D4, `search(...)` D5 and `status(...)` D8), the setting `COFFER_EMBED_MODEL`, the script `coffer/scripts/build_knowledge.py` and `make knowledge` (`$(BACKEND) python -m coffer.scripts.build_knowledge`). Add `coffer.knowledge` to the "No module imports the advisor" contract, and a contract forbidding `coffer.advisor` from importing `coffer.knowledge.models`/`ingest`. Verify: `make knowledge` builds the corpus and reports it, and `make lint` passes.
- [x] 2.2 I-BE: run the retrieval spike (15 question-to-article pairs, design Risks) and record the hit rate in design.md. Verify: at least 12/15 have the right article in the top 8, or the tuning is written down.
- [x] 2.3 T: create `tests/knowledge/test_knowledge.py` with the fixture corpus and the fake embedder. Test "Passage metadata", "Act not yet in force", "Same question for a future date", "Offline search" (no network fixture), "Unchanged sources" and "New version of an act". Verify: `COFFER_TEST_DB=coffer_test_knowledge make test-backend ARGS="tests/knowledge"` passes.

## 3. Legal specialist (I-BE, T)

- [x] 3.1 I-BE: add the `search_law` tool (`source="knowledge"`, outside `REGISTRY`), the `knowledge_tools` flag and the `legal` specialist record with `LEGAL_PROMPT` (D6), the coordinator routing rule and examples (bump `PROMPT_VERSION`), `legal_sources.collect()` with `legal_sources` in `MessageOut` and the SSE `done` event (D7), and availability (D8): `ask_legal` dropped when unavailable, `status`/`reason` in `SpecialistInfoOut`. Run `make openapi`. Verify: `make lint` passes, and `schema.d.ts` has the legal source type and the specialist status.
- [x] 3.2 T: in `tests/advisor/test_advisor.py` with `FakeLLM` and a fake embedder, test "Tax question", "Nothing in the knowledge base", "Legal rules combined with the user's numbers" (the legal advisor's raw request has no snapshot and no user-data or MCP tools), "Legal question delegated to the legal advisor", "Cited passages listed", "No knowledge base used", "Embedding model missing", "Empty knowledge base" and "Open the panel". Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 4. Frontend (I-FE, T)

- [x] 4.1 I-FE: in `features/advisor`, add the "Podstawa prawna" block next to `Sources.tsx` (act, unit, version date, ISAP link) and the disclaimer "To nie jest porada prawna ani podatkowa." under answers with legal sources, live (`done` event in `useAdvisorStream.ts`) and saved. In `Capabilities.tsx`, show each specialist's status and the unavailable reason. Add the preset "Czym różni się IKE od IKZE i OKI?". Strings go in `i18n/pl.ts`. Verify: `make check-web` passes, and the block renders against the dev API.
- [x] 4.2 T: in `AdvisorPage.test.tsx`, test the block, the disclaimer, its absence without legal sources, the unavailable reason in the panel and the new preset. Verify: `make check-web` passes.

## 5. Docs and verification (D, I-BE)

- [x] 5.1 D: update `docs/architecture.md` (knowledge module, hybrid search, the legal specialist), `docs/data-model.md` (two global tables, extension), `docs/development.md` (`ollama pull bge-m3`, `COFFER_EMBED_MODEL`, `make knowledge`, the image switch) and `docs/roadmap.md` (replace the RAG backlog item with the remaining follow-ups: treasury bonds, crypto, PIT-38 guide; add a yearly corpus review). Verify: the docs list the corpus acts and the refresh command.
- [x] 5.2 I-BE: run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then with Ollama, ask 5 legal questions including one about OKI before and after 2027-01-01. Verify: every command exits 0, and the answers cite passages.
  - Done 2026-12-20: all commands exit 0 (backend 893 passed, web 305 passed). The live check with Ollama (5 legal questions) was not run and is left to the user.

## Workflow follow-up
- Reviewer agent on the diff, then archive with `openspec-archive-change`.
