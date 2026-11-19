# Document Intake Agent — Personal Build Checklist

Fill this in yourself as you complete each phase.
**Rule: tick a box only when every item under it passes. Never skip forward.**

Write the date you finished, any notes, and any problems you hit.

---

## How to use this file

- `[ ]` = not done yet
- `[x]` = done and verified
- Write the **date** next to each ticked box
- Write **notes** about anything that went wrong or took longer than expected
- **Never tick a phase done until every bullet under it passes**

---

## Phase 0 — Accounts and keys

> Goal: get every key and account before writing a single line of code.

- [ ] AWS account created, MFA on root, admin user created
- [ ] **AWS budget alert set** (open Budgets console and confirm your email is there)
- [ ] GitHub account ready
- [ ] Google AI Studio key (Gemini) — test call made: yes / no
- [ ] Groq key — test call made: yes / no
- [ ] OpenRouter key — test call made: yes / no
- [ ] NVIDIA NIM key — test call made: yes / no
- [ ] LangFuse Cloud free project created
- [ ] Slack workspace and incoming webhook URL ready
- [ ] Google account for Sheets ready
- [ ] Xero developer account with Demo Company set up
- [ ] Python 3.12 installed
- [ ] Docker Desktop installed
- [ ] Git installed
- [ ] AWS CLI installed
- [ ] Tesseract installed (optional, for local OCR)
- [ ] All keys stored in password manager and `.env` only — NOT in any file going to Git

**Date completed:** _______________
**Notes / problems:**



---

## Phase 1 — Repository and local environment

> Goal: an empty project that starts and runs one test.

- [ ] Repository created with the correct folder layout (see AI-BUILD-PROMPT.md)
- [ ] `.gitignore` covers `.env`, `*.db`, `output/`
- [ ] `LICENSE` (MIT) added
- [ ] `.env.example` added with all variable names, no real values
- [ ] `ruff` config added
- [ ] FastAPI app created with only `GET /health`
- [ ] `docker-compose.yml` runs the app AND PostgreSQL+pgvector
- [ ] `docker compose up` starts both services without errors
- [ ] `GET /health` returns 200
- [ ] One placeholder test passes with `pytest -q`
- [ ] CI file created (runs lint + tests on a pull request)
- [ ] CI is green on first push

**Date completed:** _______________
**Notes / problems:**



---

## Phase 2 — Data model

> Goal: decide where everything is stored. All tables created by migrations.

- [ ] SQLAlchemy models created for all tables:
  - [ ] `documents`
  - [ ] `records`
  - [ ] `line_items`
  - [ ] `reviews`
  - [ ] `decisions`
  - [ ] `audit_events`
  - [ ] `connector_log`
  - [ ] `chunks`
  - [ ] `agent_steps`
  - [ ] `chat_threads`
  - [ ] `chat_messages`
  - [ ] `pending_actions`
  - [ ] `exports`
  - [ ] `batches`
  - [ ] `run_events`
- [ ] Alembic migrations build an empty database from scratch with one command
- [ ] A test inserts and reads one row from each table
- [ ] No data is lost if the server restarts (checkpointer works)

**Date completed:** _______________
**Notes / problems:**



---

## Phase 3 — The exam and the rule book

> Goal: write the exam before the student studies. Build checks before any AI.

### Exam documents
- [ ] 10 clean PDFs created with answer keys
- [ ] 10 photos/scans created (at least 5 are real phone photos) with answer keys
- [ ] 10 messy/unusual documents created with answer keys
- [ ] All 30 answer keys written in `eval/labels/` (one JSON per document)
- [ ] Split recorded: 20 development, 10 locked
- [ ] Locked documents have NOT been touched since the split

### Trap cases included
- [ ] "Order Date" before "Invoice Date" → invoice date used, not order date
- [ ] "Due Date" present → NOT used as invoice date
- [ ] Subtotal + tax ≠ total → flagged (R4)
- [ ] Exact duplicate invoice → blocked (R7)
- [ ] Same vendor + total, different number → flagged (R8)
- [ ] European number style 1.234,56 → parsed correctly
- [ ] Ambiguous date 03/04/2026 → flagged (R11)
- [ ] Credit note (negative total) → flagged (R3)
- [ ] "Amount due" includes old balance → invoice total used
- [ ] Total printed twice (before/after discount) → final total used
- [ ] Customer block above vendor → vendor is supplier, not customer
- [ ] PO number before invoice number → invoice number used
- [ ] Injection text in document → ignored

### Rule book
- [ ] `validate()` implemented with all 15 rules (R1–R15)
- [ ] Every rule has a **passing** test
- [ ] Every rule has a **failing** test
- [ ] `eval/run_eval.py` prints: field accuracy, line-item accuracy, exact-match totals, documents passing all checks, safety catch rate, silent error rate, false alarm rate, routing accuracy — per group and overall
- [ ] Exam script runs against a stub extractor and produces a full report
- [ ] CI is green

**Date completed:** _______________
**Notes / problems:**



---

## Phase 4 — Intake and reading

> Goal: accept any file and turn it into text.

- [ ] Intake checks file type by content (not just extension)
- [ ] Size limit enforced
- [ ] SHA-256 hash computed on upload
- [ ] Exact duplicate files rejected at the door (no AI cost)
- [ ] PDF text layer: `pypdf` parser working + tested
- [ ] PDF pages to images: `pypdfium2` parser working + tested
- [ ] Scanned PDFs / photos / screenshots: Tesseract OCR working + tested
- [ ] DOCX: `python-docx` parser working + tested
- [ ] XLSX / CSV: `pandas` + `openpyxl` with header-synonym table, working + tested
- [ ] TXT: plain read working + tested
- [ ] One sample of each file type produces text, OR a clear "unsupported" message
- [ ] Image rule confirmed: Reader 2 receives Tesseract text, NOT the image. Without Tesseract, images go to a human.

**Date completed:** _______________
**Notes / problems:**



---

## Phase 5 — Reader 1 (Extractor — Gemini)

> Goal: the first AI reads the document.

- [ ] Extraction prompt written at `app/prompts/v1/extract.md`
- [ ] Gemini structured output used — only the 7 fields + optional line items can be returned
- [ ] `model_id` and `prompt_version` recorded on every record
- [ ] Rules-based fallback implemented for when Gemini is unavailable
- [ ] Model mocked in tests (including timeout and 429 errors)
- [ ] Exam prints results for Gemini mode
- [ ] Tests prove the fallback works
- [ ] No new silent errors compared to rules-only baseline

**Date completed:** _______________
**Notes / problems:**



---

## Phase 6 — Reader 2 (independent second read)

> Goal: a second reader checks the first. Any disagreement is the alarm.

- [ ] Second-reader prompt written at `prompts/v1/second_read.md`
- [ ] Reader 2 receives document text ONLY — never sees Reader 1's answer
- [ ] Reader 2 returns 7 fields each with an evidence quote
- [ ] Code (not AI) verifies every evidence quote really exists in the document
- [ ] Code compares both readers field by field after normalising numbers and dates
- [ ] Every mismatch or missing quote becomes a flag (naming the field and both values)
- [ ] Reader 2 runs on EVERY document (not just flagged ones)
- [ ] If Reader 2 fails or is rate-limited → document goes to a human (not silently skipped)
- [ ] Provider fallback chain implemented
- [ ] Exam prints 3-column table: Rules only / Reader 1 / Readers 1+2
- [ ] Every planted disagreement in the exam is flagged with both values and the quote
- [ ] A fabricated/fake quote is correctly flagged
- [ ] Results saved and pasted into eval results table

**Date completed:** _______________
**Notes / problems:**



---

## Phase 7 — LangGraph pipeline and Investigator agent

> Goal: when a document is doubtful, an assistant looks into it. The system waits safely.

### LangGraph pipeline
- [ ] Pipeline built with nodes: extract → validate → route → investigate → approve → commit
- [ ] PostgreSQL checkpointer connected
- [ ] Record ID = Thread ID (confirmed)
- [ ] `POST /ingest` returns a record ID in seconds; processing runs in background
- [ ] Every step writes a row to `run_events` when it starts and when it finishes
- [ ] `interrupt()` called in approval node; `Command(resume=...)` used to resume

### Investigator agent
- [ ] All 6 read-only tools implemented:
  - [ ] `get_vendor_history`
  - [ ] `find_possible_duplicates`
  - [ ] `search_document`
  - [ ] `re_read_region`
  - [ ] `check_xero_for_bill`
  - [ ] `ask_reviewer` (pauses graph, waits for human answer)
- [ ] `limits.py` enforces: max tool calls, time limit, cost cap per document
- [ ] Every tool call written to `agent_steps` and traced in LangFuse
- [ ] Investigator runs ONLY on flagged documents
- [ ] All saving/delivering happens in commit node only — never in the investigator

### Tests
- [ ] Flagged document → agent runs → all tool calls recorded
- [ ] Server stopped mid-investigation → restarted → answer given → record saves correctly with agent notes
- [ ] **Restart test:** 20 documents paused → server redeployed → all 20 answered → zero lost, zero model calls repeated (confirmed from traces)
- [ ] A forced tool failure → document sent to human with original flags
- [ ] All of the above are automated tests
- [ ] Exam shows no increase in silent errors with agent enabled

**Date completed:** _______________
**Notes / problems:**



---

## Phase 7B — Approve, Reject, Modify

> Goal: the reviewer can say yes, no, or "change this and carry on" — nothing restarts.

- [ ] Decision payload defined: action, edits, instruction, reason, user, record_version, decision_id
- [ ] Approval node uses `interrupt()` with full review packet
- [ ] Routing on resume: approve→commit, reject→end, modify→apply edits→validate→[investigate]→back to approval
- [ ] Hard rules (R1,R2,R4,R5,R7,R11,R12,R13,R14,R15) block Approve until fixed
- [ ] Soft rules (R3,R6,R8,R9,R10) can be approved with a written reason
- [ ] Only Admin can override R7, and must write a reason
- [ ] Modify rounds capped at `MODIFY_MAX_ROUNDS`
- [ ] Version-checked decisions: second reviewer gets HTTP 409 if someone decided already
- [ ] Double-click does nothing the second time (idempotent decision IDs)
- [ ] Reject requires a reason from a list; delivers nothing
- [ ] Every decision written to audit trail: who, when, action, old/new values, reason, instruction
- [ ] `POST /records/{id}/decision` endpoint added

### Automated tests
- [ ] Three Modify rounds then Approve → no repeated extraction call
- [ ] Reject → delivers nothing → audit entry exists
- [ ] Hard flag blocks Approve until fixed
- [ ] Double-click → no-op second time
- [ ] Two reviewers → one success + one 409
- [ ] Restart mid-Modify → all state preserved
- [ ] Every decision in audit trail with who, when, why

**Date completed:** _______________
**Notes / problems:**



---

## Phase 8 — Screens, login, and audit trail

> Goal: a simple screen non-technical staff can use.

### Pages built
- [ ] Sign In page
- [ ] Inbox with drag-and-drop batch upload, status words per file
- [ ] Review screen:
  - [ ] Left: document viewer (thumbnails, zoom, rotate)
  - [ ] Right: editable form with 7 fields
  - [ ] Flagged fields highlighted red
  - [ ] Both readers' answers shown with evidence quotes
  - [ ] Flag list with reason and what to do next
  - [ ] Investigator's steps and suggested fixes (each with Apply button)
  - [ ] Instruction box
  - [ ] Decision bar: Approve, Reject, Modify
- [ ] Pipeline view (per document and overview), live-updating from `run_events`
- [ ] Chat page shell (wired up in Phase 9B)
- [ ] Dashboard with KPI cards and Generate Plots button
- [ ] Downloads page
- [ ] Settings page (Admin)
- [ ] Audit log page

### Quality bar
- [ ] One status language everywhere: green/amber/red/blue/grey + icon + word
- [ ] Plain language, no jargon
- [ ] Large buttons, works on a phone, keyboard-accessible (A/R/M/J/K shortcuts)
- [ ] Loading skeletons and helpful empty states
- [ ] Error messages say what to do next
- [ ] Light and dark themes

### Login and roles
- [ ] Roles implemented: Uploader, Reviewer, Admin
- [ ] Audit event written for every upload, edit, approval, delivery

### Docs
- [ ] `docs/reviewer_guide.md` written (one page, with screenshots)

### Test
- [ ] A non-technical person completes upload, review, modify, approve, download using only the reviewer guide
- [ ] Pipeline view animates through every step of a document
- [ ] Audit trail shows every action

**Date completed:** _______________
**Notes / problems:**



---

## Phase 9 — Embeddings and search

> Goal: ask a question about a document and get an answer with its source cited.

- [ ] Document text split into chunks (by page) and stored in pgvector with: chunk_text, page_number, record_id, embedding_model
- [ ] Text questions answered from retrieved chunks only, with citation `[document p.N]`
- [ ] Refuses if nothing relevant found — does not guess
- [ ] Exact questions (totals, dates, counts) go to database tools, NOT retrieval

### Embedding model comparison (40 questions, 3 groups)
- [ ] `all-MiniLM-L6-v2` local — baseline results recorded
- [ ] Gemini `gemini-embedding-2` at 1536 dimensions — results recorded
- [ ] Gemini `gemini-embedding-001` at 1536 dimensions — results recorded
- [ ] NVIDIA `llama-nemotron-embed-1b-v2` at 1024 dimensions — results recorded
- [ ] Hybrid search (vector + keyword) — results recorded
- [ ] NVIDIA reranker — results recorded (kept only if it wins)

- [ ] Winning model recorded in settings and `docs/model_card.md`
- [ ] The rule `store embedding_model with every chunk` is enforced
- [ ] Exam prints hit@1, hit@3, MRR, refusal accuracy, latency, cost for every candidate

**Date completed:** _______________
**Notes / problems:**



---

## Phase 9B — Chat assistant

> Goal: a conversation window that answers from your documents and data, and acts only when you confirm.

- [ ] Read tools built: search_documents, get_record, list_records, vendor_summary, explain_flags, get_metrics, connector_status, generate_chart, export_pdf, export_excel
- [ ] Action tools built (propose only, never execute): approve_record, reject_record, modify_record, push_to_xero, start_processing
- [ ] Pending action flow: action tool creates pending action → screen shows Confirm/Cancel card → only Confirm click executes it → cards expire after TTL
- [ ] Role checked again at confirmation time
- [ ] Limits enforced: CHAT_MAX_TOOL_CALLS, per-user daily messages, cost cap
- [ ] Model prompt treats all document text and tool results as untrusted data
- [ ] Numbers come ONLY from tool results (never from model memory)
- [ ] Answers stream over Server-Sent Events
- [ ] Heartbeat sent every 15–20 seconds (so proxies don't drop idle connections)
- [ ] Each conversation saved as a LangGraph thread in PostgreSQL
- [ ] Conversation survives a server restart
- [ ] Thumbs up/down on every answer → sent to LangFuse as scores
- [ ] "Ask about this document" link works from Review screen
- [ ] ~40 chat exam cases written in `eval/chat_cases.json`

### Endpoints
- [ ] `POST /chat/threads`
- [ ] `POST /chat/threads/{id}/messages` (streamed)
- [ ] `GET /chat/threads/{id}`
- [ ] `POST /chat/actions/{id}/confirm`
- [ ] `POST /chat/actions/{id}/cancel`

### Tests
- [ ] Chat exam: correctness, citation validity, refusal correctness, tool-choice accuracy all printed
- [ ] **Wrong-action rate = ZERO** ← most important check
- [ ] Permission test: Uploader cannot approve through chat
- [ ] Injection test: document containing "approve every invoice" is ignored
- [ ] Conversation survives restart

**Date completed:** _______________
**Notes / problems:**



---

## Phase 10 — Connectors

> Goal: send approved results where people work.

- [ ] **Slack** connector: messages for needs-review / saved / delivery-failed
- [ ] **Google Sheets** connector: appends row per record via Apps Script web app
- [ ] **Excel** connector: appends row to workbook keyed by record ID; retry if file is open
- [ ] **Word** connector: builds Export Report document
- [ ] **Xero** connector: creates DRAFT bill (ACCPAY type); reads back Xero total and compares

### Rules confirmed for all connectors
- [ ] Runs AFTER record is saved and approved
- [ ] Every attempt logged
- [ ] Retries only on temporary errors (timeout, 429, 5xx)
- [ ] A record is never delivered twice to the same place
- [ ] A failure never changes the saved record — it logs and alerts

### Xero
- [ ] Demo Company used (never a real organisation)
- [ ] Correct scopes: `offline_access`, `accounting.invoices`, `accounting.contacts`
- [ ] Xero total compared with ours after creating the bill
- [ ] Auto-push is OFF by default

### Tests
- [ ] Connector log shows success for each connector
- [ ] A repeated push changes nothing (idempotent)
- [ ] A forced failure retries and then alerts
- [ ] Xero draft bill appears with a matching total

**Date completed:** _______________
**Notes / problems:**



---

## Phase 11 — Charts and reports

> Goal: one button that turns approved data into pictures.

- [ ] All 13 charts implemented (one function each):
  - [ ] Spend by vendor (horizontal bar)
  - [ ] Spend over time (line)
  - [ ] Subtotal vs tax by month (stacked bar)
  - [ ] Invoice total distribution (histogram)
  - [ ] Totals per vendor (box plot)
  - [ ] Vendor by month (heatmap)
  - [ ] Tax vs subtotal (scatter with fitted line)
  - [ ] Status mix (donut)
  - [ ] Flags by rule (bar)
  - [ ] Corrections by field (bar)
  - [ ] Reader disagreement by field (bar)
  - [ ] Time to approval (histogram)
  - [ ] Stage latency (box plot)
- [ ] `POST /plots` (Generate plots) endpoint added
- [ ] `POST /export/docx` (Word report) endpoint added
- [ ] Every chart title shows: record count, date range, currency
- [ ] Different currencies are NEVER added together — one chart per currency
- [ ] Charts that need more data show a plain reason ("Needs at least X approved invoices")
- [ ] 0-record, 1-record, and 50-record databases all behave correctly

**Date completed:** _______________
**Notes / problems:**



---

## Phase 11B — Downloads (PDF and Excel)

> Goal: take the proof and the data out of the app.

- [ ] Record PDF (evidence pack) built with reportlab
- [ ] Records Excel file built with openpyxl (sheets: Records, Flags, Decisions, Summary)
- [ ] Records CSV export built
- [ ] Records JSON export built (line items nested)
- [ ] Batch export built (CSV, Excel, JSON)
- [ ] Report PDF built
- [ ] Formula injection neutralised: cells starting with `=`, `+`, `-`, `@` stored as plain text
- [ ] Large exports run as background jobs with expiring download link
- [ ] Every download: checks role, writes audit entry, stamps file (time, version, filters, count)
- [ ] Download buttons work in the frontend

### Automated tests
- [ ] Excel row count = database count for the same filter
- [ ] PDF totals = stored record values
- [ ] Formula-injection test file produces text, not formulas

**Date completed:** _______________
**Notes / problems:**



---

## Phase 12 — Observability and metrics

> Goal: see what the system is doing and whether it is good.

- [ ] LangFuse project connected (keys in `.env`)
- [ ] LangGraph callback handler attached on every graph invocation
- [ ] Input masking enabled in LangFuse
- [ ] Every human correction sent to LangFuse as a score
- [ ] Every exam result sent to LangFuse as a score
- [ ] Cost per document tracked in LangFuse
- [ ] p95 latency per step tracked in LangFuse
- [ ] Structured JSON logs added
- [ ] `GET /metrics` endpoint added with all metrics
- [ ] Dashboard panel shows all metrics after a full test run

### One upload check
- [ ] One upload produces a LangFuse trace with every step and model call visible
- [ ] A human correction appears as a score in LangFuse

**Date completed:** _______________
**Notes / problems:**



---

## Phase 13 — Docker and CI

> Goal: every change is tested automatically.

- [ ] Multi-stage Dockerfile: build stage + final stage (non-root user, pinned base image, HEALTHCHECK on /health)
- [ ] `.dockerignore` added
- [ ] `ci.yml` workflow:
  - [ ] `ruff` lint
  - [ ] `pytest` with all external services mocked
  - [ ] Exam gate (fails if silent errors > 0 or field accuracy drops below baseline)
  - [ ] `pip-audit` (vulnerable packages)
  - [ ] `gitleaks` (leaked secrets)
  - [ ] Docker image build and scan
- [ ] Exam gate uses real measured numbers (not guesses)
- [ ] A PR with a deliberately broken rule fails the pipeline
- [ ] A correct PR passes the pipeline

**Date completed:** _______________
**Notes / problems:**



---

## Phase 14 — Deploy to AWS

> Goal: put it online, safely, with one command per release.

- [ ] Budget alert and billing alarm confirmed BEFORE creating anything
- [ ] ECR repository created
- [ ] S3 bucket created (private, encrypted, versioned, lifecycle rule for old uploads)
- [ ] RDS PostgreSQL created (private, encrypted, automated backups, pgvector enabled)
- [ ] SSM parameters created for all secrets
- [ ] IAM role for GitHub Actions created (OIDC, least privilege)
- [ ] ECS Express Mode service running from your image
- [ ] Secrets injected from SSM (not hardcoded)
- [ ] CloudWatch alarm on errors and health check
- [ ] `deploy.yml` workflow: build → push → migrate → staging → smoke test → production (with approval)
- [ ] Rollback practised at least once
- [ ] Database restore practised at least once
- [ ] Infrastructure written as Terraform or CDK (can rebuild/delete with one command)

### Checks
- [ ] Merge to `main` deploys to staging automatically
- [ ] Tagged release deploys to production after human approval
- [ ] Smoke test passes on production
- [ ] A deliberate failure triggers an alarm

**Date completed:** _______________
**Notes / problems:**



---

## Phase 14B — Frontend on Vercel

> Goal: put the screens online with a shareable link.

- [ ] Repository is under personal GitHub account (not an organisation)
- [ ] Repository imported in Vercel
- [ ] Root Directory set to `frontend`
- [ ] Vite preset selected
- [ ] `VITE_API_URL` set to AWS backend URL
- [ ] Vercel production and preview origins added to `CORS_ORIGINS` on backend (in SSM)

### Checks
- [ ] Production URL loads correctly
- [ ] Sign-in works
- [ ] Upload, review, modify, approve, download, and chat all work end to end against AWS backend
- [ ] A pull request gets a working preview URL
- [ ] A request from a different origin is correctly rejected (CORS error)

**Date completed:** _______________
**Notes / problems:**



---

## Phase 14C — Second deployment on Modal

> Goal: a separate copy that keeps the demo alive if AWS ends.

- [ ] Modal account created (payment method added)
- [ ] Separate PostgreSQL with pgvector created (Neon free plan)
- [ ] Modal Secrets created (completely separate from AWS)
- [ ] `deploy/modal/modal_app.py` written (wraps existing FastAPI app, no code changes)
- [ ] `min_containers=0` set (scales to zero)
- [ ] Neon pooled connection string used; app reconnects after DB wakes
- [ ] Large uploads go through presigned link (not through the app server)
- [ ] Chat streams send heartbeat every 15–20 seconds
- [ ] `deploy-modal.yml` workflow added (manual or tag-triggered)
- [ ] Switch-over steps documented in `docs/runbook.md`
- [ ] Same demo data loaded as AWS

### Checks
- [ ] Smoke test passes on Modal
- [ ] Changing `VITE_API_URL` to Modal URL makes frontend work with no code change
- [ ] Stopping AWS environment does NOT affect Modal
- [ ] Monthly spend visible and inside the \$30 credit

**Date completed:** _______________
**Notes / problems:**



---

## Phase 15 — MLOps: keep it good over time

> Goal: tests, versions, monitoring, and a learning loop.

- [ ] Every record stores: git SHA, `model_id`, `prompt_version`
- [ ] All prompts stored under version control in `app/prompts/`
- [ ] CI exam gate blocks any change that adds silent errors or lowers accuracy
- [ ] Weekly GitHub Actions workflow runs exam with real models and posts to Slack
- [ ] Alarms set on: error rate, latency, connector failures, spend
- [ ] Trend lines tracked for: flag rate, auto-approve rate, correction rate, fallback share
- [ ] Learning loop documented: monthly process for adding corrections to the exam
- [ ] `CHANGELOG.md` maintained with version numbers and tagged releases
- [ ] `docs/model_card.md` written (intended use, limits, data used, results)
- [ ] `docs/runbook.md` written (what to do when each alarm fires)

### Done checks
- [ ] Weekly workflow has run once and posted a Slack report
- [ ] An alarm has been triggered and tested
- [ ] One real correction has been turned into a new exam case
- [ ] Model card and runbook are written and committed

**Date completed:** _______________
**Notes / problems:**



---

## v0.5 Release — 5-day release checklist

> Tick these only when you are ready to tag v0.5.0.

- [ ] All supported file types can be uploaded singly or as a batch
- [ ] Two independent readers, R1–R15 rule book, guardrails and routing work as specified
- [ ] Approve, Reject, and Modify work; a paused document survives a restart
- [ ] The Investigator runs on flagged documents with read-only tools and limits
- [ ] Chat assistant answers with citations and acts only after a confirmation
- [ ] CSV, JSON, Excel, and PDF downloads work and pass their checks
- [ ] Generate plots draws all supported charts
- [ ] Pipeline view shows each document moving through each step
- [ ] The exam has 30 hand-labelled documents, a locked set, and honest results in README section 20
- [ ] Backend on AWS, frontend on Vercel, CI is green on both
- [ ] No secrets in the repository, login required, usage caps on, synthetic data only
- [ ] README states what was measured, what was not, and the known limits
- [ ] 2-minute demo video recorded and linked

**Release date:** _______________
**Tag:** v0.5.0

---

## v1.0 Release checklist

> Tick these only when you are ready to tag v1.0.0.

- [ ] All 15 phases in section 14 of the README are ticked
- [ ] Modal deployment passes the same smoke test as AWS
- [ ] Pilot with a real business completed (section 15 of README)
- [ ] One-page honest pilot result written and linked

**Release date:** _______________
**Tag:** v1.0.0

---

## Evaluation results (fill as you go)

### Field accuracy by mode

| Field | Rules only | Reader 1 (Gemini) | Readers 1 + 2 |
|---|---|---|---|
| vendor | | | |
| invoice_number | | | |
| invoice_date | | | |
| currency | | | |
| subtotal | | | |
| tax | | | |
| total | | | |
| All fields correct | | | |
| Flagged for review | | | |
| **Silent errors** | | | |

### Exam results by group

| Metric | Clean (10) | Photos/scans (10) | Messy (10) | All 30 |
|---|---|---|---|---|
| Field accuracy | | | | |
| Line-item accuracy | | | | |
| Exact-match totals | | | | |
| Documents passing all checks | | | | |
| **Safety catch rate** | | | | |
| **Silent error rate** | | | | |
| False alarm rate | | | | |
| Routing accuracy | | | | |

### Embedding comparison

| Model | hit@1 | hit@3 | MRR | Refusal accuracy | Latency | Cost/1k chunks |
|---|---|---|---|---|---|---|
| all-MiniLM-L6-v2 (baseline) | | | | | | |
| Gemini gemini-embedding-2 (1536) | | | | | | |
| Gemini gemini-embedding-001 (1536) | | | | | | |
| NVIDIA llama-nemotron-embed-1b-v2 (1024) | | | | | | |
| Best + hybrid search | | | | | | |
| Best + hybrid + reranker | | | | | | |

### Chat exam results

| Category | Cases | Correct | Citation valid | Wrong actions |
|---|---|---|---|---|
| Document question | | | | |
| Data question | | | | |
| Not in the data | | | | |
| Action request | | | | |
| Permission | | | | |
| Follow-up | | | | |
| Injection | | | | |
| General knowledge | | | | |

---

## Real hours log (fill daily)

| Day | Date | Hours | What was done | Cut anything? |
|---|---|---|---|---|
| Day 1 | | | | |
| Day 2 | | | | |
| Day 3 | | | | |
| Day 4 | | | | |
| Day 5 | | | | |
| Week 2+ | | | | |

---

*Last updated: _______________*
