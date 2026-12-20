# Tasks: add-explorer-opportunities

Owners: **I-BE** backend implementer, **I-FE** frontend implementer, **T** tester (writes tests from the spec scenarios only, in the existing per-module test files), **D** docs-writer.

Requires `add-advisor-orchestration` and `add-portfolio-insights`. Archive it after `add-advisor-orchestration`. Group 1 (web server) and group 2 (projection and proposals) touch different files and can run in parallel. Tests use the fake MCP server, a fake SearXNG and a local HTTP test server, never the real internet.

## 1. Web MCP server and SearXNG (I-BE, T)

- [ ] 1.1 I-BE: add SearXNG to Compose (D3: pinned image, `settings.yml`, `127.0.0.1:8888`, JSON on) and `make up-search`. Verify: `curl '127.0.0.1:8888/search?q=orlen&format=json'` returns results.
- [ ] 1.2 I-BE: add `coffer/web/mcp_server.py` with `web_search` and `read_page` (D2: checked-IP connect, manual redirects re-checked, 6000-character cap, `external_content`). Replace `fetch` and `search` with `stockatoo-web` in `mcp_servers.json`. Verify: `make lint` passes, and the MCP Inspector lists both tools.
- [ ] 1.3 T: create `tests/web/test_web.py` with a local HTTP test server and a fake SearXNG. Test "Local address", "Redirect to a local address", more than 5 redirects, the text cap, "Search service stopped" and a public redirect being followed. Verify: `COFFER_TEST_DB=coffer_test_web make test-backend ARGS="tests/web"` passes.

## 2. Projection and proposals (I-BE, T)

- [ ] 2.1 I-BE: add `advisor/projection.py` (D1) and render it into the explorer prompt (D5, `PROMPT_VERSION` + 1). Verify: `make lint` passes.
- [ ] 2.2 I-BE: add the `propose_opportunity` tool with the validation of D4, migration `0019` (`advisor_opportunities`, cascades, reversible) and opportunities in SSE and saved messages. Compute "already held" server-side. Run `make openapi`. Verify: `make migrate`, `alembic downgrade 0018` and `upgrade head` succeed, and `schema.d.ts` has the opportunity type.
- [ ] 2.3 T: in `tests/advisor/test_advisor.py` with `FakeLLM`:
  - "Profile contents" and "No profile set" (raw request inspected, plus the whitelist-keys test of D1)
  - "Explorer sees the profile, not the snapshot"
  - "Valid proposal", "Made-up source", "Unknown symbol" and the fourth proposal being rejected
  - "Asset already held"
  - account and chat deletion removing opportunities

  Verify: `COFFER_TEST_DB=coffer_test_advisor make test-backend ARGS="tests/advisor"` passes.

## 3. Frontend (I-FE, T)

- [ ] 3.1 I-FE: in `features/advisor`, add the "Okazje" cards (asset, thesis, fit, risks, dated sources, "Masz już: N% portfela") under the answer, live and saved, and the search status in the tools panel. Strings go in `i18n/pl.ts`. Verify: `make check-web` passes, and the cards render against the dev API with Ollama and SearXNG.
- [ ] 3.2 T: in `AdvisorPage.test.tsx`, test the cards, the "already held" line and "Reopen a chat with cards". Verify: `make check-web` passes.

## 4. Docs and verification (D, I-BE)

- [ ] 4.1 D: update `docs/architecture.md` (`stockatoo-web`, redirect and IP pinning, the projection whitelist, and the removal of the two documented gaps), `docs/data-model.md` (`advisor_opportunities`), `docs/development.md` (`make up-search`) and `docs/roadmap.md` (remove the web search and own-fetch items). Verify: architecture §4 no longer lists the redirect or rebinding gaps.
- [ ] 4.2 I-BE: run `make lint`, `make test-backend`, `make check-web`, `make openapi` (no diff afterwards) and `openspec validate --all --strict`; all pass. Then with Ollama and SearXNG, ask "Jakie są 3 najlepsze opcje inwestycyjne dla mnie teraz?" on the demo account and check the cards and their sources. Verify: every command exits 0, and each card's sources open.

## Workflow follow-up
- Reviewer agent on the diff (focus: projection whitelist, `read_page` redirect and IP checks, proposal validation), then archive with `openspec-archive-change` after `add-advisor-orchestration`.
