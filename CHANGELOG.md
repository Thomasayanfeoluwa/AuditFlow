## [Unreleased]

### Changed & Added (2026-12-11 — Ledgewise Rebrand & Hardening)
- **Rebrand to Ledgewise:** Renamed user-facing branding, UI headers, browser title, prompts, exports (`X-Ledgewise-Export-Stamp`), and documentation to **Ledgewise** (preserving existing PostgreSQL database and encrypted connector keys).
- **SaaS Landing Page (`frontend/src/pages/Landing.tsx`):** Added an institutional fintech landing page with floating verification cards, real measured benchmark highlights, integration overview, future installer/download slot, and **Get Started** navigation into Sign In.
- **Help & FAQ Page (`frontend/src/pages/Help.tsx`):** Added `/help` with searchable, grouped plain-language guides covering every screen, all 15 safety rules (`R1–R15`), Approve/Reject/Modify workflows, connected apps, exports, and roles.
- **Connector Options Resilience (`options.py`, `routes.py`, `Settings.tsx`):** Surfaced QuickBooks `401 / code 120` errors and added `environment` (`sandbox` / `production`) persistence; kept FreshBooks `account_id`/`document_type` usable on `403` with explicit scope guidance; distinguished Teams license vs. expired-token `401`s; cleaned up Airtable empty-base state; expanded Zoho Books/Mail probing to all 7 regions with `api_domain` persistence and honest `HTTP 500` surfacing.
- **Chat UX & Global Error Handling (`Chat.tsx`, `ChatThread.tsx`, `chat.md`, `tools.py`, `main.py`):** Switched composer to an auto-resizing `<textarea>` (`Enter` sends, `Shift+Enter` inserts newline), added full Markdown rendering and `[overflow-wrap:anywhere]` wrapping, updated Slack/Sheets previews for Composio, hid internal tool names in chat replies, and added CORS-preserving JSON error responses (`503` / `500`) in `structured_request_logging`.
- **Verified:** `ruff check .` (0 errors), `pytest -q` (210/210 passed on `audit_flow_test`), frontend `vitest` (4/4 files, 12/12 passed), `tsc --noEmit && vite build` clean, and multi-stage Docker build + `/health` verified.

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
- Correct pricing of fallback-model answers is a Phase 15 concern. For now, R14 catches fallback-model misreads as designed.

**Clean-quota re-run 20261207_120433 (`--sleep 7.0`, zero fallback):**
- R1: 30/30 `gemini` | R2: 30/30 `groq:120b` (0 fallback to `20b`).
- Field accuracy: 204/210 (97.1%), Line items: 34/34 (100.0%), Safety catch: 4/4 (100.0%), Silent errors: 0/30 (0.0%), False alarms: 0/15 (0.0%), Routing accuracy: **30/30 (100.0%)** (`dev: 20/20`, `locked: 10/10`).
- 3-way comparison (`Rules` vs `R1` vs `R1+R2`) recorded in `README.md` §20 (`run_rules_all_20261207_114331.json`, `run_r1_all_20261207_115257.json`, `run_r1_r2_all_20261207_120433.json`).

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
  * Selectable **Dark** (`#09090b` / `#111113`) and **Executive Crisp Light** (`#f8fafc` / `#ffffff`) themes.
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

### Phase 9B — The Chat Assistant (DONE)
- **Settings & Prompt (`app/config.py`, `.env.example`, `app/prompts/v1/chat.md`):**
  * Added `chat_model_provider`, `chat_model`, `chat_max_tool_calls`, `chat_daily_messages_per_user`, `chat_max_cost_usd`, `pending_action_ttl_minutes`, and optional LangFuse settings.
  * Added versioned `v1/chat.md` prompt enforcing `[filename p.N]` citations, currency-separated tool numbers, labelled general knowledge, role boundaries, and untrusted-data injection defense.
- **Database & Migration (`3c2a9f10b8d4`):** Added `company_id` on `chat_threads` and `pending_actions`, and `feedback` (`up`/`down`) on `chat_messages`.
- **Confirmation Engine (`app/chat/pending_actions.py`):** Implemented propose, expire (`PENDING_ACTION_TTL_MINUTES`), cancel, and confirm lifecycle—re-checking user identity, `company_id`, RBAC role (`Admin` >= `Reviewer` >= `Uploader`), expiry (`410`), and optimistic `record_version` (`409`) before resuming LangGraph (`Command(resume=...)`) or starting `run_pipeline`.
- **Workspace-Scoped Chat Tools (`app/chat/tools.py`):** Built read tools (`search_documents`, `get_record`, `list_records`, `vendor_summary`, `explain_flags`, `get_metrics`, `connector_status`, plus honest Phase 11/11B stubs for `generate_chart`, `export_pdf`, `export_excel`) and propose-only action tools (`approve_record`, `reject_record`, `modify_record`, `start_processing`).
- **LangGraph Agent & SSE Streaming (`app/chat/agent.py`, `app/chat/streaming.py`, `app/main.py`):**
  * Built PostgreSQL-checkpointed LangGraph chat loop (`chat:{thread_id}`) supporting Gemini (`google-genai==1.0.0`), Groq, and NVIDIA NIM, with `CHAT_DAILY_MESSAGES_PER_USER` enforcement (**Creator account exempt**).
  * Built SSE streamer with 15-second `: heartbeat` keep-alive frames and added `/chat/threads`, `/chat/threads/{id}`, `/chat/threads/{id}/messages` (JSON + SSE + multipart file attach), `/chat/actions/{id}/confirm`, `/cancel`, and `/chat/messages/{id}/feedback` (persisted + optional LangFuse score).
- **Frontend Chat UI (`frontend/src/api/client.ts`, `Chat.tsx`, `ChatThread.tsx`, `ActionCard.tsx`):** Wired thread sidebar, SSE streaming, tool progress, citation navigation, paperclip file attachment, Confirm/Cancel cards, and thumbs feedback.
- **Verified:** 125 backend tests passing (`pytest -q`), `ruff check .` clean, live Gemini tool calling verified, 40-case Chat Exam (`eval/run_chat_eval.py --mode mock`) scoring `100.0%` accuracy / `100.0%` citation validity / `0.0%` wrong-action rate, and frontend `tsc` + 5 Vitest tests + Vite production build passing.
- **Live 40-case Chat Exam (`--mode live --sleep 8.0`):** `35/40 (87.5%)` strict match (`5/5` document_question, `5/5` data_question, `5/5` action_request, `5/5` permission, `5/5` general_knowledge), `97.5%` tool-choice accuracy, **`0.0% (0/40)` wrong-action rate** (upgraded `eval/run_eval.py` and `eval/run_chat_eval.py` committed).

## Phase 10 — Connectors (2026-12-07)
- Added `app/connectors/base.py`: approval-enforced delivery guardrails, `ConnectorLog` idempotency, `tenacity` retries on transient errors (`429`, `5xx`, timeouts, file locks), and `AuditEvent` logging.
- Added `app/connectors/slack.py`, `sheets.py`, `excel.py`, `csv.py`, `word.py`, and `xero.py` (OAuth 2.0 granular scopes `offline_access accounting.invoices accounting.contacts`, Demo Company `DRAFT` `ACCPAY` bills, read-back total match verification, formula-injection neutralization, and multi-tenant isolation).
- Added central dispatcher `app/connectors/__init__.py` (`deliver_approved_record`, `notify_record_status`, `retry_connector_log`) wired into `app/graph/runner.py`, `app/main.py`, `app/agent/tools.py` (`check_xero_for_bill`), and `app/chat/` (`push_to_xero` propose-and-confirm).
- Added Phase 10 API endpoints (`POST /records/{id}/push/xero`, `GET /connectors/log`, `POST /connectors/log/{id}/retry`, `GET /connect/xero`, `GET /connect/xero/callback`, `POST /export/docx`) and UI controls in `Settings.tsx` and `Review.tsx`.
- Verified: `ruff check .` clean, all 162 backend tests passing (`pytest -q`), frontend `typecheck` + `vitest` (5/5) + `vite build` passing, and Docker container rebuilt and healthy.

## Phase 12 — Observability and Metrics (2026-12-09)
- Pinned `langfuse==5.3.0` in `requirements.txt`.
- Added `app/observability/tracing.py`: LangFuse v5 client with `mask_sensitive_data` input/output masking (secrets, binary `img_bytes`, emails, Bearer tokens), deterministic trace IDs per record/chat/eval, LangGraph `CallbackHandler` factory, child LLM `generation` span helpers (`extract.py`, `second_read.py`, `investigator.py`, `chat/agent.py`), and score emitters (`score_human_decision`, `score_exam_run`, `score_chat_feedback`).
- Added `app/observability/logging.py`: structured JSON `JsonLogFormatter` with `bind_log_context` (`request_id`, `record_id`, `user_id`) and `X-Request-ID` HTTP logging middleware in `app/main.py`.
- Added `app/observability/metrics.py` and `GET /metrics` (Reviewer/Admin RBAC, company-scoped): aggregates quality, silent error rate, safety catch rate, second-reader catch rate, human correction rate, median/p95 time to approval, per-stage latencies, investigator tool/cost metrics, connector delivery rates, chat thumbs-up rate, export success rate, and latest exam snapshots.
- Updated `app/agent/investigator.py` to persist `duration_ms` and `cost_usd` on `AgentStep` rows, `eval/run_eval.py` to submit exam scores to LangFuse, and `frontend/src/api/client.ts` + `frontend/src/pages/Dashboard.tsx` with the live Observability, Quality & Cost Metrics panel.
- Verified: `ruff check .` clean (0 errors), `tests/test_observability.py` (7/7 passed on `audit_flow_test`), live LangFuse Cloud auth + trace + score submission (`auth_check: True`, zero rejected scores), and frontend `tsc --noEmit` + `vitest` (9/9) + `vite build` passing.

## [Phase 13] - Containerise and automate tests (CI) - 2026-12-11

- Added deterministic exam gate (val/run_eval.py --gate) calibrated against real 30-document measured baseline (val/baseline_rules.json).
- Added unit tests for the exam gate logic (	ests/test_eval_gate.py).
- Upgraded .github/workflows/ci.yml with:
  - Postgres + pgvector service container for Linux CI testing.
  - Dependency vulnerability auditing via pip-audit.
  - Secret scanning via gitleaks/gitleaks-action@v3 with pull-requests: read permission.
  - Multi-stage Docker image build and vulnerability scanning via quasecurity/trivy-action@v0.36.0 with .trivyignore.
- Created .github/workflows/frontend-ci.yml running Node 20 
pm ci, 	sc --noEmit, slint src, itest run, ite build, and full Playwright E2E browser tests against a live backend.
- Verified Phase 13 "Done when" gate proof on GitHub Actions:
  - A pull request with a deliberately broken rule (broken Rule R4) failed the pipeline with exit code 1.
  - Reverted rule passed all 4 workflow jobs 100% green.

## [0.5.0] - 2026-12-12

### Phase 14 — Deploy to AWS (CD)
- **Infrastructure as Code:** Built complete AWS infrastructure in `infra/` using Terraform with `hashicorp/aws` (~> 6.71): VPC with public subnets (zero NAT gateway fee), private database subnets, RDS PostgreSQL 16 (`db.t4g.micro`, `gp3` encrypted, `pgvector` ready), private S3 bucket (`AES256` encrypted, 30-day lifecycle expiration), ECR repository, and SSM Parameter Store for all runtime secrets.
- **Storage Layer:** Implemented `S3Storage` (`app/storage/s3.py`) with local read-through caching and path-traversal protection, supporting both AWS S3 and S3-compatible endpoints. Added `boto3==1.44.22`.
- **ECS Express Mode on Fargate:** Deployed dual-environment (`staging` and `production`) ECS Express Mode services sharing a single internet-facing Application Load Balancer to optimize compute and networking costs.
- **GitHub Actions OIDC CD (`deploy.yml`):** Implemented zero-static-key continuous deployment via AWS IAM OIDC supporting post-July-2026 GitHub subject formats. Automatically migrates (`alembic upgrade head`) and deploys to Staging on merge to `main`. Deploys to Production upon push of a `v*` tag with human approval gate.
- **Observability & Safety:** Configured CloudWatch error metric filters, SNS alert topic (`ledgewise-alerts`) delivering to `alerts@example.com`, and ECS task stopped event rules.
- **Verified Gate Proof:** All 6 Phase 14 "Done when" checks passed:
  1. Staging auto-deploy verified on merge to `main` (Run #17).
  2. Tagged release `v0.5.0` paused for human approval and deployed to Production upon review.
  3. Live automated smoke tests confirmed `GET /health` (`{"status":"ok","version":"0.1.0"}`) on both Staging and Production.
  4. Deliberate CloudWatch failure alert verified with email delivery to subscriber.
  5. Deployment rollback practiced and verified via `workflow_dispatch` to `:bootstrap`.
  6. RDS database restore drill practiced and verified from snapshot.
- **Runbook:** Documented incident response, alarm recovery, rollback, and database restore procedures in `docs/runbook.md`.

# Changelog

## [Phase 15] - 2026-12-13

### Added & Verified — MLOps: Keep It Good Over Time
- **Provenance & Model Tracking (`runner.py`, `config.py`, `Dockerfile`):**
  - Stamped `git_sha`, `reader1_model_id`, `reader1_prompt_version`, `reader2_model_id`, and `reader2_prompt_version` on every processed `Record` in PostgreSQL.
  - Added `ARG GIT_SHA=dev` and `ENV GIT_SHA` in the multi-stage Dockerfile to ensure full container build traceability.
- **Weekly Drift Monitoring & Slack Reporting (`weekly-eval.yml`, `post_weekly_report.py`):**
  - Activated `.github/workflows/weekly-eval.yml` running every Sunday at 06:00 UTC (and via manual `workflow_dispatch`).
  - Evaluates all 31 documents against live primary models (Gemini + Groq) with safe 7.0s pacing, uploads JSON run artifacts, and posts pass/fail drift reports to Slack.
  - Verified: Live Run #18 passed 100% green with 0 silent errors and full gate compliance.
- **Regression Gate Baseline (`eval/baseline_r1_r2.json`):**
  - Calibrated strict gate baseline locking `max_silent_errors: 0`, `min_safety_catch: 1.0`, and `min_routing_accuracy: 0.90` for live dual-reader runs.
- **Learning Loop (`eval/add_learning_case.py`):**
  - Generated and integrated redacted balance-forward correction exam case `learning_01.pdf` (`eval/docs/`, `eval/labels/learning_01.pdf.json`, and `eval/cases.json`).
  - Verified passing score across both `--mode rules --gate` (31/31 docs) and live dual-reader evaluation.
- **Governance & Runbook Procedures (`docs/model_card.md`, `docs/runbook.md`):**
  - Updated Model Card with clean-quota dual-reader benchmarks (`97.1%` field accuracy, `100.0%` routing), Investigator Agent accuracy (`100.0%`), and Live Chat Exam results (`97.5%` accuracy, `0.0%` wrong-action rate).
  - Added Section 6 to `docs/runbook.md` documenting weekly drift response procedures and the monthly learning loop SOP.
- **Automated Tests (`tests/test_phase15_mlops.py`):**
  - Added unit tests for provenance capture in `run_pipeline`, baseline schema validation, and Slack webhook payload generation (221/221 backend tests passing).


## [Phase 14B] - 2026-12-13
### Added
- Live frontend deployment on Vercel at `https://ledgewise-ai.vercel.app`.
- Vercel Web Analytics tracking (`@vercel/analytics@2.0.1`) integrated into root React tree.
- Wildcard CORS origin matching for dynamic Vercel PR preview URLs (`https://ledgewise-*-thomasayanfeoluwa.vercel.app`).
- Thread-safe LangGraph checkpointer `ConnectionPool` with statement/lock timeouts.
- Synchronous Alembic migration `4d9e8a21c7f0` ensuring `checkpoint_writes.task_path` exists on RDS.
- Automated server startup recovery re-queuing interrupted `processing` / `queued` records.