Ledgewise — Complete Handover Note (End of Phase 9)
================================================================

FOLLOW-UP WORK STATUS (2026-12-05)
---------------------------------
- Reviewer guide screenshots: Done. Three screenshots (Inbox, Dashboard, Pipeline) were captured from the live local UI in a fresh sandbox and linked from `docs/reviewer_guide.md`. All show empty states; no invoice was uploaded.
- Auth configuration hygiene: Done in the worktree. `app/config.py` no longer has hardcoded creator credentials or auth-secret fallbacks. The auth secret requires at least 32 characters; creator credentials cannot be blank.
- CI settings: Done. `.github/workflows/ci.yml` supplies test-only creator credentials and auth secret; no real credentials are used in CI. `.env.example` remains blank for these values, and the local `.env` is Git-ignored.
- Verification: `tests/test_auth.py` and `tests/test_api.py` passed (8 tests); Ruff passed for `app/config.py`; blank auth settings were verified to fail validation. These changes are local and uncommitted.
- `fastembed==0.9.1`: Moved to `requirements-dev.txt` and removed from production `requirements.txt`.
- Docker rebuild: Done. The app image was rebuilt successfully; the app and PostgreSQL containers are healthy.
- Live `/ask` smoke check: Done. A live query against `zenith_logistics_terms.pdf` returned the correct cold-chain surcharge with the `[zenith_logistics_terms.pdf p.1]` citation. Ask latency was 19.88 seconds, and the notebook assertions passed.

NEXT STAGE AND REMAINING WORK
-----------------------------

### Next stage: Phase 9B — Chat Assistant

- Wire `frontend/src/pages/Chat.tsx` to `/chat/threads`, retrieval/database tools, SSE streaming with a 15–20 second heartbeat, and `/chat/actions/{id}/confirm` plus `/cancel`.
- Keep action tools behind explicit human confirmation.

### Later implementation phases

- **Phase 10 — Connectors:** Load per-company credentials from the `company_connectors` table instead of relying only on global `.env` keys. Wire `check_xero_for_bill` in `app/agent/tools.py`, currently a `not_available` stub.
- **Phase 11 — Charts and reports:** Connect the Dashboard's Generate plots button to `POST /plots` and render real `matplotlib` charts.
- **Phase 11B — Downloads:** Wire Excel, Record PDF Evidence Pack, and Executive Report PDF downloads to backend `openpyxl` / `reportlab` endpoints. CSV and JSON client downloads already work.
- **Phases 11–14 — Data retention and privacy:** Add an Admin "Delete All Company Data" control and an automated `RETENTION_DAYS` purge job for old uploads and records.

### Before deployment and the Phase 16 Pilot

- **Before cloud deployment:** Configure and verify the real auth/creator secrets in AWS SSM or Modal Secrets; the cloud configuration has not been verified.
- **Before the Phase 16 Pilot:** Run the deferred retrieval scale stress test. Expand `eval/make_retrieval_docs.py` with 100–150+ synthetic distractor pages, then recheck `RETRIEVAL_MIN_SCORE=0.73` and whether `HYBRID_SEARCH` helps. This is intentionally deferred; no action is needed now.

### After the pilot / v1.0

- **After v1.0 — App packaging:** Consider a PWA, Tauri desktop installers, Capacitor Android distribution, and Capacitor iOS distribution.
- **After the Phase 16 Pilot — Phase 17 optional extensions:** Email intake via Amazon SES; read-only MCP Server / Enterprise ERP Client integration; Isolation Forest anomaly detection; purchase-order/line-item matching; multi-language support; and an Amazon SQS upload queue.

1. CURRENT STATUS
-----------------
- Phases 0 through 9 are COMPLETE, VERIFIED, and PUSHED to `origin/main`.
- Local Docker stack:
  * ledgewise-db-1: pgvector/pgvector:pg16 on host port 5433 (Alembic rev 2b19d4ef0a11)
  * ledgewise-app-1: Python 3.12 + FastAPI + libmagic1 + tesseract-ocr + matplotlib on port 8000
  * Dockerfile updated with BuildKit pip cache + 180s timeout / 10 retries (`ce5f10e`).
- Verification status:
  * Backend tests (`$env:DATABASE_URL="postgresql+psycopg://postgres:postgres@localhost:5433/audit_flow"; .venv\Scripts\pytest.exe -q`): 113 passed (0 failed, 0 skipped).
    - Phase 8 baseline: 88 passed
    - Phase 9 new tests (+25): test_embed.py (10), test_store.py (3), test_hybrid.py (3), test_qa.py (4), test_retrieval_wiring.py (3), test_retrieval_eval.py (2)
  * Backend lint (`.venv\Scripts\ruff.exe check .`): All checks passed (0 errors).
  * Docker container parity check: `Docker Phase 9 OK: gemini-embedding-2 0.73 False`.

2. PHASE 9 ARCHITECTURE & MEASURED DECISIONS LOCKED
---------------------------------------------------
- Multi-Provider Embedder (`app/retrieval/embed.py`):
  * Supports Gemini (`gemini-embedding-2`, `gemini-embedding-001` with `task_type`), NVIDIA NIM (`nvidia/nemotron-3.5-embed-1b` with `input_type`), and local offline `fastembed==0.9.1` (`sentence-transformers/all-MiniLM-L6-v2`).
  * L2-normalizes all vectors; raises `EmbeddingError` cleanly on failure (never mixes models/dimensions).
- Page-Aware Chunking & pgvector Store (`app/retrieval/store.py`):
  * Slices documents page-by-page (800 chars, 150 overlap) into `chunks` (`VECTOR(1536)`).
  * Enforces `company_id` multi-tenant isolation (`Record.company_id`) and `embedding_model` isolation on every query.
- Hybrid Search & Resilience (`app/retrieval/hybrid.py`):
  * PostgreSQL `tsvector` / `ts_rank_cd` keyword search, Reciprocal Rank Fusion (RRF), and NVIDIA NIM reranker (`nvidia/nemotron-3.5-rerank-1b`, `nvidia/nemotron-3.5-rerank-8b` — note earlier v2 endpoints returned `410 Gone` in 2026).
  * Automatically falls back to PostgreSQL keyword-only search if `EmbeddingError` occurs.
- Q&A & Intent Router (`app/retrieval/qa.py`, `app/prompts/v1/qa.md`):
  * Exact invoice lookups (`INV-...` fields) and currency-separated spend aggregates route directly to PostgreSQL (never embeddings, never mixing currencies).
  * Text/clause questions route to retrieval, gate on `RETRIEVAL_MIN_SCORE=0.73`, treat document text as untrusted data via versioned `app/prompts/v1/qa.md`, cite `[filename p.N]`, and refuse (`refused=True`) when below threshold or LLM returns `NOT_FOUND`.
- Pipeline, Tool & Endpoint Wiring:
  * `app/graph/runner.py`: Automatically indexes parsed chunks right after `parse()`, wrapped safely so an embedding outage never blocks extraction.
  * `app/agent/tools.py`: Wired `search_document` (returns `not_available` when 0 chunks indexed to preserve Phase 7 tests, `status="ok"` with page matches when indexed).
  * `app/prompts/v1/investigate.md`: Updated item 5 (`search_document`) description.
  * `app/main.py`: Added `POST /ask` (Reviewer+ role gate, strict `company_id` + `record_id` isolation).
- 40-Question Retrieval Benchmark & Notebook:
  * Corpus: 30 existing `eval/docs/` + 6 new multi-page synthetic contracts in `eval/retrieval_docs/` (generated by `eval/make_retrieval_docs.py`) = 44 page-chunks.
  * Questions: `eval/questions.json` (15 `exact_value`, 15 `paraphrase`, 10 `no_answer`).
  * Runner & Notebook: `eval/run_retrieval_eval.py` + `eval/retrieval_comparison.ipynb` (with matplotlib charts).
  * Measured Results (saved in `README.md` §20 & `docs/model_card.md`):
    - `all-MiniLM-L6-v2` (384d): hit@1=0.933, hit@3=0.967, MRR=0.958, Refusal Acc=0.800, False Ref=0.100, 11.7 ms
    - **WINNER `gemini-embedding-2` (1536d):** hit@1=1.000, hit@3=1.000, MRR=1.000, Refusal Acc=0.900 (thresh 0.73), **False Ref=0.033**, 787.1 ms, $0.01102/1k
    - `gemini-embedding-001` (1536d): hit@1=1.000, Refusal Acc=1.000 (thresh 0.70), False Ref=0.167, 785.7 ms
    - `nvidia/nemotron-3.5-embed-1b` (1024d): hit@1=1.000, Refusal Acc=0.900 (thresh 0.43), False Ref=0.267, 696.3 ms
    - `+ hybrid`: hit@1=1.000 (+0.000 gain) -> `HYBRID_SEARCH=false` by default (keyword fallback remains automatic on outage).
    - `+ nemotron-3.5-rerank-1b`: hit@1=1.000 (+0.000 gain), latency 1450.5 ms (+663 ms) -> `RERANKER_MODEL=""` (dropped per §8C rule).

3. PRESERVED ARCHITECTURAL RULES
--------------------------------
- All Phase 8 architectural rules remain active: PBKDF2/HMAC auth, Creator vs Company Admin/Reviewer/Uploader RBAC, 3-use free-tier cap (Option B), 25MB/100-page intake limits, company_id multi-tenancy.
- Remaining work is organized in the "NEXT STAGE AND REMAINING WORK" section above.
- Operating workflow: One file at a time, plain-language Why/What/Where/Example, prompts strictly in `app/prompts/v1/*.md`, real terminal verification (`ruff` + `pytest` on `.venv` with `localhost:5433`) before moving forward.

4. NEXT PHASE: PHASE 9B — THE CHAT ASSISTANT
--------------------------------------------
Starting Prompt for Next Session (or continue directly):
"I am starting Phase 9B (The Chat Assistant). Phases 0–9 are complete, verified (113 tests passing, ruff clean), and pushed to origin/main. Please read app/db/models.py (chat_threads, chat_messages, pending_actions), app/retrieval/qa.py, frontend/src/pages/Chat.tsx, and the NEXT STAGE AND REMAINING WORK section in docs/Handover Note.md so we can build Phase 9B step-by-step."