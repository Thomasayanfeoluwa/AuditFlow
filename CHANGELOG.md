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
  - **Phase 6:** Reader 2 (Second Read) with independent blind extraction and evidence quotes.
  Added resilient multi-provider fallback cascade (Groq 120b -> Groq 20b -> NVIDIA NIM -> OpenRouter).
  Dual-reader comparison engine (R14) catches quote tampering and field disagreements.
  Enhanced Tesseract OCR preprocessing for mobile photos.
  **Exam results (Phase 6):** Field accuracy 90–100%, routing accuracy 96.7% (29/30),
  **silent errors: 0 / 30 (0.0%)**, safety catch rate: 100% (4/4), false alarm rate: 6.7%.
  Run saved to `eval/results/run_20261127_165301.json`.