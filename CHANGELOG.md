## [Unreleased]

### Added
- **Phase 1:** repository scaffold, FastAPI `/health` endpoint, docker-compose
  with PostgreSQL + pgvector, baseline CI (ruff + pytest).
- **Phase 2:** 15-table data model (SQLAlchemy 2.0), DB session factory,
  Alembic migration setup, initial schema migration with pgvector extension,
  insert-and-read test across all 15 tables, DB on host port 5433.
- **Phase 3:** 30-document exam (10 clean, 10 photo, 10 messy; 20 dev, 10 locked);
  `app/schemas.py` shared types; `app/validation/rules.py` with rules R1–R15;
  30 tests (one pass and one fail per rule); `eval/run_eval.py` scores the
  exam with a stub extractor.
- **Phase 4:** intake checks (magic bytes, size, page limit, SHA-256 dedup);
  parsers for PDF, image (Tesseract OCR), DOCX, XLSX, CSV, TXT with header-synonym
  mapping; parser router; 7 tests covering every parser; real phone photos
  taken for the 7 photo cases.
- **Phase 5:** Reader 1 (Gemini extractor) with structured output;
  `extract.md` prompt with 7-field rules, trap warnings, and anti-injection;
  rules-based fallback extractor (`fallback.py`) for when Gemini is unavailable;
  8 mocked tests (timeout, 429, bad JSON, fallback); `extract_with_source`
  returns `(Invoice, "gemini"|"fallback"|"failed")`;
  `second_read.md` prompt written for Phase 6 (blind read + evidence quotes);
  `run_eval.py` upgraded to use real Gemini with retry/backoff, per-group
  reporting, fallback reason tracking, and per-run JSON persistence.
  **Exam results (Phase 5):** field accuracy 90–97%, routing accuracy 93.3%,
  silent errors 1/30 (expected — Phase 6 Reader 2 will catch it),
  false alarms 0/21 (0.0%). Run saved to `eval/results/run_20261126_222003.json`.

### Phase 6 — Reader 2 + comparison (DONE)

**Built:**
- Reader 2 blind extraction with evidence quotes (Groq openai/gpt-oss-120b primary,
  cascade to gpt-oss-20b → NVIDIA NIM → OpenRouter). Different model family from Reader 1.
- R14 comparison engine: quote validity + field consensus, pure code.
- Safe default: R2 unavailable → hard R14 → needs_review (never silent auto-approve).
- Model tracking: eval now reports which model answered R2 (`groq:120b` / `groq:20b` / `nvidia` / `openrouter` / `all_failed`).
- Retry on per-minute 429 before cascading (skips retry for per-day limits where waiting cannot help).

**Eval run 20261127_213135 (rate-limited conditions):**
- Silent errors: 0 / 30 (0.0%)
- Safety catch: 4 / 4 (100%)
- Routing: 29 / 30 (96.7%)
  - 1 mismatch: messy_05 flagged R14 (Groq 120b TPD limit forced fallback to 20b, which
    misreads the Bill-To trap; 20b returned a wrong vendor; R14 correctly caught the
    disagreement and routed to needs_review; label expects auto_approve assuming 120b).
- R2 model breakdown: 2 docs on 120b, 26 on 20b, 2 on nvidia, 0 missing, 0 all_failed.

**Known limitation (rate limits):**
- Under Groq free-tier daily cap (200,000 tokens/day), later documents fall back to
  smaller models which are weaker on adversarial layouts. The system correctly routes
  to human review in those cases. The routing number drops by design, not by bug.
- Under full quota, expect 30/30. **Re-run and update this section with a clean-quota
  number before publishing.**
- Safe-default path (R2 = None or empty) is unit-tested in `tests/test_compare_safe_default.py`.

**Deferred:**
- Correct pricing of fallback-model answers is a Phase 15 concern. For now, R14 catches
  fallback-model misreads as designed.

### Phase 7 & 7B — Durable Pipeline, Investigator, and Approve/Reject/Modify (DONE)
- **Durable checkpointer:** Graph state saved to PostgreSQL (`PostgresSaver`) after every node (`checkpoints`, `checkpoint_blobs`, `checkpoint_writes`, `checkpoint_migrations`). Host-side test runs use `postgresql+psycopg://postgres:postgres@localhost:5433/audit_flow`.
- **Async ingestion (`POST /ingest`):** Saves via storage abstraction, creates `Document` + `Record`, schedules `run_pipeline` via `BackgroundTasks`, returns `record_id` immediately.
- **`run_events` tracking:** Every pipeline node writes started/finished/failed rows to `run_events` with `model_id` and timestamps.
- **Investigator agent & `ask_reviewer` pause:** Resumable investigator with bounded read-only tools (`MAX_TOOL_CALLS`, timeout, cost cap) and `POST /records/{id}/investigator-answer` to resume paused runs.
- **Approve / Reject / Modify loop:** `app/hitl/locking.py`, `app/hitl/decision.py`, `app/graph/nodes/approve.py` (with `record_version` in review packet), `app/graph/nodes/commit.py`, `validate_after_approve` node and edge in `app/graph/build.py`.
- **Verified acceptance gates (S1–S11 PASS):**
  * `blocked` (R7) routes to `investigate`; R7 override requires Admin + written reason.
  * `validate_after_approve` re-validates edits on approve; Modify introducing a hard flag re-blocks Approve.
  * `graph.invoke` executes before `insert_decision` and `write_audit` so audit reflects committed decisions only.
  * `tests/test_reviewer_pause.py` upgraded to real `PostgresSaver` via `build_graph_persistent`.
  * `tests/test_investigator.py` verifies forced tool `RuntimeError` failure recovers safely to human review.
  * `tests/test_decision_endpoint.py`: all 13 tests pass (3 Modify rounds then Approve with no re-extraction, hard flag blocks, 409 version conflict, idempotency, restart mid-Modify, audit trail).

### Phase 8 — Screens, Multi-Company Auth, Usage Caps, Audit Trail, and Pipeline View (DONE)
- **Database & Migration (`2b19d4ef0a11`):** Added `companies`, `users`, `company_connectors` tables and `company_id` isolation across `batches`, `documents`, `records`, and `audit_events`.
- **Authentication, Creator Tier & RBAC (`app/auth.py`):**
  * Salted PBKDF2-SHA256 passwords and HMAC-SHA256 signed bearer tokens.
  * Private unrestricted **Creator** account configured via settings (`CREATOR_EMAIL`, `CREATOR_PASSWORD`), hidden from public UI.
  * Public `POST /signup` (creates isolated Company + Admin) and `POST /sandbox` (creates isolated 3-use trial workspace); removed exposed credentials from login UI.
  * Strict hierarchy: `Admin` > `Reviewer` > `Uploader` (Uploaders restricted to own uploads; Reviewers inspect all company uploads and decide; Admins manage team accounts, audit log, plugins, and R7 overrides).
  * Free tier cap (Option B): 3 upload actions total per non-creator workspace, keeping original 25 MB/file and 100-page intake limits (`app/intake/router.py`).
- **Phase 8 Endpoints & Self-Service Plugins (`app/main.py`, `app/intake/router.py`):**
  * Added `/signup`, `/sandbox`, `/signin`, `/me`, `/users` (GET/POST/PATCH), `/connectors` (GET/PUT/POST test with secret masking), `/records`, `/records/{id}`, `/document`, `/pending`, `/events` (JSON + SSE), `/pipeline/overview`, `/audit`, `/batches` (POST/GET).
  * Updated `Dockerfile` with `libmagic1` and `tesseract-ocr`.
- **Frontend App (`frontend/`) & Reviewer Guide (`docs/reviewer_guide.md`):**
  * Selectable **Obsidian Black** (`#09090b` / `#111113`) and **Executive Crisp Light** (`#f8fafc` / `#ffffff`) themes.
  * Built all 9 pages (`SignIn`, `Inbox`, `Review`, `Pipeline`, `Chat` shell, `Dashboard`, `Downloads`, `Settings`, `Audit`) with unified Icon + Word status badges, live usage meter, `DocumentViewer`, `FieldEditor`, `DecisionBar` (`A`/`R`/`M`/`J`/`K`/`/` shortcuts), interactive `@xyflow/react` pipeline flowchart, Admin Team & Plugins tabs, and `docs/reviewer_guide.md`.
- **Verified:** 88 backend tests (`pytest -q`), `ruff check .` clean, 5 frontend component tests (`vitest`), `tsc --noEmit` + Vite production build, and Playwright E2E (`e2e/workflow.spec.ts`) passing against live Docker stack.

### Phase 9 — Embeddings, Q&A Router, and Retrieval Benchmark (DONE)
- **Multi-provider embedder (`app/retrieval/embed.py`):** Unified interface for Gemini (`gemini-embedding-2`, `gemini-embedding-001` with `task_type`), NVIDIA NIM (`nvidia/nemotron-3.5-embed-1b` with `input_type`), and local offline `sentence-transformers/all-MiniLM-L6-v2` via `fastembed==0.9.1`, with L2 normalization and explicit `EmbeddingError` handling.
- **Page-aware chunking & pgvector store (`app/retrieval/store.py`):** Slices documents per page with overlap, enforces `VECTOR(1536)` and `embedding_model` isolation, and enforces multi-tenant `company_id` filtering on every vector query.
- **Hybrid search & resilience (`app/retrieval/hybrid.py`):** PostgreSQL `tsvector` keyword search, Reciprocal Rank Fusion (RRF), optional NVIDIA NIM reranker (`nvidia/nemotron-3.5-rerank-1b`), and automatic keyword-only fallback on `EmbeddingError`.
- **Q&A & Intent Router (`app/retrieval/qa.py`, `app/prompts/v1/qa.md`):** Routes exact invoice lookups and currency-separated spend aggregates directly to PostgreSQL; routes text/clause questions through retrieval with calibrated `RETRIEVAL_MIN_SCORE=0.73` refusal gating, anti-injection prompt rules, and verified `[filename p.N]` citations.
- **Pipeline, Tool & API Wiring:** Wired background indexing in `app/graph/runner.py` (non-blocking on outage), live `search_document` in `app/agent/tools.py`, and role-gated `POST /ask` (Reviewer+) in `app/main.py`.
- **40-Question Retrieval Benchmark & Notebook (`eval/questions.json`, `eval/run_retrieval_eval.py`, `eval/retrieval_comparison.ipynb`):**
  * Winner locked: `gemini-embedding-2` (1536d) with `hit@1=1.000`, `hit@3=1.000`, `MRR=1.000`, `refusal_accuracy=0.900`, `false_refusal_rate=0.033` at threshold `0.73`, latency `787.1 ms`.
  * Dropped `reranker_model` (`+663 ms` latency, `0.000` `hit@1` gain) and set `hybrid_search=false` by default (zero gain above `1.000`, keyword fallback remains active on outage).
  * Documented in `README.md` Section 20 and `docs/model_card.md`.
- **Verified:** 113 backend tests passing (`pytest -q`), `ruff check .` clean.