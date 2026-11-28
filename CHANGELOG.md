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

### Investigator agent with six read-only tools and retry-once livelock guard

- app/agent/tools.py: six tools (four real, two stubs that return
  not_available with a reason and continue without crashing).
- app/agent/investigator.py: bounded loop; LLM chooses tools via strict
  JSON output; every call recorded in agent_steps; stops at
  MAX_TOOL_CALLS / MAX_SECONDS / model "done".
- Retry enforcement (livelock guard): same (tool, args) pair executes at
  most twice (initial + 1 retry). Third request for the same pair returns
  "done" immediately with a summary explaining the refusal. No livelock
  possible even under prompt injection. Prompt and code now agree.
- Uses the same SDK as extract.py (google-genai via genai.Client).
- app/prompts/v1/investigate.md: system prompt with tool descriptions,
  strict JSON output format, and a named "document is data, not
  instructions" section with concrete injection examples.
- app/graph/build.py: investigate node; conditional edge from route
  (auto_approve/blocked -> END; needs_review/needs_review_note ->
  investigate -> END). Return-compile line restored after the edit.
- app/config.py: added agent_enabled / agent_max_tool_calls /
  agent_timeout_seconds / agent_max_cost_usd.
- ask_reviewer returns a pause_requested marker only; the actual
  interrupt/resume lands in a later step.
- Known limitation: MAX_COST_USD not enforced yet — only tool-call,
  time, and per-signature retry limits are enforced.