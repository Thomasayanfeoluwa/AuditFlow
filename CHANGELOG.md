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

### Phase 7.2 — Durable checkpointer
- Graph state saved to Postgres after every node. Survives process restart.
- build_graph_persistent() and get_checkpointer() read DATABASE_URL via
  app.config.settings (same pattern as migrations/env.py).
- Checkpoint tables created by LangGraph's .setup() on first call:
  checkpoints, checkpoint_blobs, checkpoint_writes, checkpoint_migrations.
- Dev note: Docker Postgres is exposed on host port 5433 (5432 is taken by a
  native Windows Postgres). Host-side test runs need:
  $env:DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/audit_flow"
  .env keeps db:5432 for in-container use — unchanged.

### Phase 7.3 — POST /ingest (async ingestion)

- Endpoint accepts a file, saves via storage abstraction, creates Document + Record,
  schedules pipeline via FastAPI BackgroundTasks, returns record_id immediately.
- app/graph/runner.py: background worker parses the file, invokes the graph with
  thread_id = record_id, updates Record.status from route.
- app/storage/: one interface (StorageBackend), LocalStorage only; Phase 14 adds S3.
- IntakeResult now exposes mime_type.
- Known limitation: BackgroundTasks in TestClient runs synchronously; the "<2s"
  test mocks the pipeline. Real-socket timing proven in Phase 13.

### run_events written per graph node

- Every graph node writes one run_events row on start (status=started),
  updated to finished (or failed) when the node returns.
- Opt-in: build_graph(write_events=True). build_graph_persistent turns it on.
  Default off so wiring tests stay DB-free.
- model_id captured from the second_read node's r2_model field.
- Non-UUID record_id (test contexts) silently skips the write and runs the
  node — the wrapper never blocks the pipeline on event bookkeeping.
- On node failure the row is marked failed and the exception re-raises so
  routing continues correctly.

### Pause/resume for the ask_reviewer flow (Version B — investigator continues on answer)

- tools.py: ask_reviewer returns status="pause_needed" as a signal, not a pause.
- investigator.py: run_investigator is resumable. Accepts prior messages,
  actions, executions, step, and reviewer_answer. Returns 6-tuple with paused
  flag. On resume, injects reviewer_answer as the ask_reviewer tool result and
  continues — the investigator can act on the human's answer.
- graph/state.py: seven new keys carry investigator progress across the pause:
  investigator_messages, investigator_actions, investigator_executions,
  investigator_step, investigation_paused, pending_question, reviewer_answer.
- graph/build.py: node_investigate rewritten as state bridge.
  node_pause_for_reviewer is the ONLY node calling interrupt() — no side
  effects before the pause, so LangGraph re-runs it correctly on resume.
  New edges: route → investigate → (conditional) → pause_for_reviewer →
  investigate → END.
- Retry-once guard and MAX_TOOL_CALLS / MAX_SECONDS bounds hold across
  resumes because executions and step carry through state.
- Fixed: import json added to graph/build.py.

Tests in this commit:
- tests/test_reviewer_pause.py (3 tests, MemorySaver):
  * Pause happens with the correct question.
  * Resume completes with the human's answer in the summary; ask_reviewer
    executes exactly once.
  * A fresh graph instance against the same checkpointer resumes correctly.
- tests/test_investigator.py (4 tests): each asserts _paused is False on
  the non-pause paths, so a future refactor that flips the flag would fail
  loudly rather than pass silently.

NOT YET TESTED — blocking the Phase 7 "Done when" gate:
- Full kill-and-restart integration: stop the uvicorn process, start a new
  one, resume against a real Postgres PostgresSaver checkpointer (not
  MemorySaver). The current tests prove the mechanism; the restart test
  proves it survives a real process boundary.
- 20-document restart test: pause 20 documents, restart containers, answer
  all 20, verify zero records lost and zero model calls repeated.

These two are the next step. The phase is not done until they pass.

### Approve/Reject/Modify decision endpoint

- app/hitl/locking.py: version check + idempotency helpers.
- app/hitl/decision.py: payload validation, Decision row insertion,
  AuditEvent write.
- app/graph/nodes/approve.py: approval pause node. interrupt() with the
  review packet; on resume, returns the decision. Applies modify edits to
  the state invoice in place, increments decision_rounds.
- app/graph/nodes/commit.py: applies approve/reject to the record.
- app/graph/build.py: wires approve + commit into the needs_review path.
  investigate → approve → (conditional) → commit/reject/END.
- app/graph/state.py: two new keys (decision, decision_rounds).
- app/main.py: POST /records/{id}/decision. Validates payload, checks
  idempotency and version, inserts Decision, writes audit, resumes
  graph with Command(resume=...). Duplicate decision_key returns 200 with
  "duplicate decision (no-op)"; version mismatch returns 409.

Tests in this commit (5 of 7 from README):
- approve → record marked approved, decision row written
- reject → 400 without reason, 200 with reason, record marked rejected
- double-click → 200 on first, "no-op" on second, one Decision row only
- version conflict → 409
- audit event written with event_type=decision.*, actor=user_id

NOT YET TESTED — blocking Phase 7B "Done when":
- Three modify rounds then approve, no re-extract
- Restart mid-modify keeps all state
- Modify with instruction triggers investigator re-run


## Phase 8 — Screens, Login, Audit Trail, and Pipeline View
- Added RBAC authentication (`app/auth.py`) with seeded roles (`uploader`, `reviewer`, `admin`), `/signin`, `/me`, `/users`.
- Added Phase 8 endpoints (`/records`, `/records/{id}`, `/document`, `/pending`, `/events`, `/pipeline/overview`, `/audit`, `/batches`) and upload audit logging.
- Updated `Dockerfile` with `libmagic1` and `tesseract-ocr` for containerized file inspection and OCR.
- Built the full React + TypeScript + Tailwind frontend (`frontend/`) with SignIn, Inbox (single & batch upload), split-screen Review (`DocumentViewer`, `FieldEditor`, `DecisionBar`, keyboard shortcuts), live Pipeline flow chart (`@xyflow/react`), Chat shell, Dashboard, Downloads, Settings, and Audit Trail.
- Added `docs/reviewer_guide.md`, frontend component tests (Vitest), and Playwright E2E test (`e2e/workflow.spec.ts`).