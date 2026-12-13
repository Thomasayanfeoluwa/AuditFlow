# Ledgewise

**AI-assisted invoice processing with deterministic validation, independent dual-reader consensus, bounded investigation agents, and durable human-in-the-loop review.**

[![Live Demo](https://img.shields.io/badge/Live%20App-ledgewise--ai.vercel.app-0f766e)](https://ledgewise-ai.vercel.app)
[![Backend](https://img.shields.io/badge/AWS-ECS%20Express%20Mode%20(eu--north--1)-232f3e)](docs/runbook.md)
[![Tests](https://img.shields.io/badge/Backend%20Tests-221%20Passing-16a34a)](#evaluation--benchmarks)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

Businesses receive invoices as PDFs, phone photos, screenshots, Word documents, and spreadsheets. Manual retyping is slow and error-prone; template OCR breaks on new layouts; and fully autonomous LLMs fail **silently**—producing plausible, arithmetically valid numbers for the wrong vendor, purchase-order number, or pre-discount total.

**Ledgewise** solves this by pairing LLM extraction with strict deterministic code, an independent second reader, and a durable human-review workflow:
1. **Deterministic first:** Structured files (CSV, XLSX, DOCX) are parsed by code before any AI is called.
2. **Independent dual-reader consensus:** Reader 1 (`gemini-3.5-flash-lite`) extracts structured fields from text or images; Reader 2 (`openai/gpt-oss-120b` via Groq, blind to Reader 1) independently extracts the same fields with verbatim evidence quotes verified in code. Any disagreement triggers a review flag.
3. **15 deterministic safety rules (`R1–R15`):** Pure-code checks validate arithmetic, ISO currencies, plausible tax rates, date ambiguity, duplicates, and line-item totals.
4. **Bounded investigation & durable HITL:** Flagged documents trigger a read-only LangGraph Investigator agent (capped tool calls, timeout, and cost) and pause cleanly via PostgreSQL checkpoints (`PostgresSaver`) for human **Approve / Reject / Modify** decisions—surviving container restarts and deployments without re-running extraction.
5. **Action-gated AI assistant, batch workflows & delivery:** Supports single and multi-file batch uploads (`POST /batches`), a streaming Chat Assistant answering questions with `[filename p.N]` citations (via `pgvector` + `gemini-embedding-2`) and confirmation-gated actions, plus local Excel/CSV/Word exports and **16 Composio-managed OAuth cloud connectors** (Gmail, Outlook, OneDrive, Google Drive, Box, Dropbox, Zoho Mail, Slack, Microsoft Teams, Google Sheets, QuickBooks Online, Xero, Zoho Books, FreshBooks, Notion, and Airtable).

> **Project Scope:** Personal showcase system running on synthetic/demo data with free-tier/credit cloud services. Live frontend: [ledgewise-ai.vercel.app](https://ledgewise-ai.vercel.app).

---

## Table of Contents

- [Architecture & Document Journey](#architecture--document-journey)
- [AI Models, Providers & Routing](#ai-models-providers--routing)
- [Evaluation & Benchmarks](#evaluation--benchmarks)
- [Build Progression (Phases 0–15)](#build-progression-phases-015)
- [Tech Stack](#tech-stack)
- [Security & Safety Guardrails](#security--safety-guardrails)
- [Quick Start (Local Development)](#quick-start-local-development)
- [Key API Endpoints](#key-api-endpoints)
- [Known Limitations](#known-limitations)
- [Documentation & Repository Layout](#documentation--repository-layout)

---

## Architecture & Document Journey

```text
Document Upload (PDF / Image / Screenshot / DOCX / XLSX / CSV / TXT)
   │
   ▼
1. INTAKE        Magic-byte check, size/page limits, SHA-256 deduplication
   │
   ▼
2. READ          Deterministic parsers first (pypdf, python-docx, pandas/openpyxl)
   │             Images & scans → pypdfium2 + Tesseract OCR
   ▼
3. EXTRACT (R1)  Reader 1 (Gemini) → 7 core fields + optional line items (rules fallback)
   │
   ▼
4. VALIDATE      Pure-code Rule Book (R1–R15): arithmetic, dates, currency, duplicates
   │
   ▼
5. SECOND READ   Reader 2 (Groq gpt-oss-120b, blind to R1) + verbatim quote verification (R14)
   │
   ├── No flags ──────────────────────────────────────────► 8. COMMIT & AUDIT
   │                                                               │
   └── Any flag (R1–R15 or R14 disagreement)                       ▼
          │                                                 9. DELIVER (Excel, Slack, Sheets, Xero...)
          ▼                                                        │
   6. INVESTIGATE  Bounded LangGraph Agent (7 read-only tools)     ▼
          │                                                10. OBSERVE & LEARN (LangFuse, Plots, Eval Loop)
          ▼
   7. HUMAN REVIEW LangGraph interrupt() persisted in PostgreSQL
                   Approve → Commit | Reject → End | Modify → Re-validate & loop (no re-extraction)
```

### The AI Cast (2 Single-Call Extractors, 2 Bounded Agents)

| Component | Role | Agent? | Model / Engine | Guardrail |
|---|---|---|---|---|
| **Reader 1 (Extractor)** | Extracts 7 fields + line items from file/image | No | `gemini-3.5-flash-lite` | Strict JSON schema + rules fallback |
| **Reader 2 (Verifier)** | Blind re-read + verbatim evidence quotes | No | `openai/gpt-oss-120b` (Groq → NIM → OpenRouter) | Quotes verified in source text; outage → `needs_review` |
| **Rule Book (`R1–R15`)** | Arithmetic, dates, currency, duplicates, line items | No | Pure Python (`app/validation/rules.py`) | Runs on every path, including human edits |
| **Investigator** | Researches flagged docs & asks at most 1 question | **Yes** | LangGraph + Gemini | 7 read-only tools, step/time/cost caps |
| **Chat Assistant** | Q&A over docs/DB + proposes workspace actions | **Yes** | LangGraph + Gemini (SSE) | Citations required; actions require UI Confirm card |

---

## AI Models, Providers & Routing

Ledgewise routes every model call through a single settings-driven interface (no hard-coded model names) across four providers: **Google Gemini**, **Groq**, **NVIDIA NIM** (optional OpenAI-compatible catalog), and **OpenRouter** (fallback), plus local **Tesseract OCR**.

| Job | Primary Model | Challenger / Fallback | Failure Policy |
|---|---|---|---|
| **Reader 1 (Extractor)** | `gemini-3.5-flash-lite` (Google AI Studio) | Rules-based extractor | Falls back to rules; record flagged for review |
| **Reader 2 (Second Reader)** | `openai/gpt-oss-120b` (Groq) | `gpt-oss-20b` → NVIDIA NIM → OpenRouter | `REVIEWER_FAILURE_POLICY=review` (routes to human) |
| **Investigator Agent** | `gemini-3.5-flash-lite` | `gpt-oss-120b` (Groq) | Skips investigation; routes to human with flags |
| **Chat Assistant** | `gemini-3.5-flash-lite` | `gpt-oss-120b` (Groq) / NVIDIA NIM | Graceful busy error; no unconfirmed actions |
| **Embeddings** | `gemini-embedding-2` (1536d) | `all-MiniLM-L6-v2` (384d, local `fastembed`) | Falls back to PostgreSQL `tsvector` keyword search |
| **Image OCR** | Tesseract OCR (local) | — | Images without OCR text route to human review |

**Why Reader 2 uses a different model family:** Two calls to the same model tend to repeat the same mistakes. Using an independent model family (`openai/gpt-oss-120b` on text/OCR) blind to Reader 1's output turns model disagreement into a reliable silent-error alarm.

---

## Evaluation & Benchmarks

All metrics below are measured across **116 structured synthetic evaluation cases**: a **30-document synthetic exam** (`eval/cases.json`: 20 dev, 10 locked—including real phone photos and adversarial trap cases like "Order Date before Invoice Date", "Bill-To above Vendor", "Amount Due with prior balance", European decimals, and prompt injections; expanded to **31 documents** in Phase 15 with `learning_01.pdf`), **5 Investigator Agent trap cases**, **40 Retrieval questions**, and **40 Chat Assistant cases**.

### 1. Extraction & Consensus (30-Doc 3-Way Comparison)

Measured via `python -m eval.run_eval` (`run_rules_all_20261207_114331.json`, `run_r1_all_20261207_115257.json`, `run_r1_r2_all_20261207_120433.json`; under `--sleep 7.0`, 30/30 Reader 1 on Gemini and 30/30 Reader 2 on `groq:120b` with zero fallback).

| Metric | Rules Only | Reader 1 (Gemini) | Reader 1 + Reader 2 (`groq:120b`) |
|---|---|---|---|
| **Field-level accuracy (7 fields)** | 82.4% (173/210) | 97.1% (204/210) | **97.1% (204/210)** |
| **All 7 fields correct** | 56.7% (17/30) | 86.7% (26/30) | **86.7% (26/30)** |
| **Line-item accuracy (P / R)** | 0.0% (0/0) / 0.0% (0/34) | 100.0% (34/34) / 100.0% (34/34) | **100.0% (34/34) / 100.0% (34/34)** |
| **Exact-match rate for totals** | 76.7% (23/30) | 96.7% (29/30) | **96.7% (29/30)** |
| **Safety catch rate** | 84.6% (11/13) | 100.0% (4/4) | **100.0% (4/4)** |
| **False alarm rate** | 0.0% (0/13) | 0.0% (0/15) | **0.0% (0/15)** |
| **Routing accuracy** | 93.3% (28/30) | 76.7% (23/30) | **100.0% (30/30)** *(20/20 dev, 10/10 locked)* |
| **Silent errors** | 6.7% (2/30) | 0.0% (0/30) | **0.0% (0/30)** |

*Without Reader 2, Gemini auto-approved 7 degraded phone photos (`76.7%` routing). The 4 remaining field misses are deliberate impossible/ambiguous traps (`clean_06`, `photo_09`, `messy_04`, `messy_08`), all 4 caught and routed to human review.*

<details>
<summary>Group breakdown (Clean / Photos / Messy) & Dev vs. Locked split</summary>

| Metric | Clean (10) | Photos & Scans (10) | Messy (10) | All 30 |
|---|---|---|---|---|
| Field accuracy | 95.7% (67/70) | 98.6% (69/70) | 97.1% (68/70) | **97.1% (204/210)** |
| Exact-match totals | 100.0% (10/10) | 90.0% (9/10) | 100.0% (10/10) | **96.7% (29/30)** |
| Safety catch / Silent errors | 100% / 0% | 100% / 0% | 100% / 0% | **100.0% / 0.0%** |
| Routing accuracy | 100.0% (10/10) | 100.0% (10/10) | 100.0% (10/10) | **100.0% (30/30)** |

- **Dev (20):** 97.1% field acc, 100.0% line items, 100.0% exact totals, 100.0% routing, 0/20 silent errors.
- **Locked (10):** 97.1% field acc, 100.0% line items, 90.0% exact totals, 100.0% routing, 0/10 silent errors.

</details>

### 2. Investigator Agent, Retrieval & Chat Assistant

- **Investigator Agent (`eval/run_investigator_eval.py`):** **100.0% (5/5)** proposal accuracy (mock & live Gemini), `1.2` avg tool calls/doc (cap: 5), `<$0.002`/doc (cap: `$0.02`), `0.0%` silent error delta.
- **Retrieval Benchmark (`eval/run_retrieval_eval.py`, 40 questions across 44 page-chunks from `eval/docs/` + `eval/retrieval_docs/` [6 synthetic multi-page contracts]):** Selected **`gemini-embedding-2` (1536d)** with `hit@1 = 1.000`, `hit@3 = 1.000`, `MRR = 1.000`, `refusal_accuracy = 0.900` (`3.3%` false refusal at `RETRIEVAL_MIN_SCORE=0.73`), `787.1 ms` latency. Benchmarked against `all-MiniLM-L6-v2` (`0.933` hit@1), `gemini-embedding-001` (`16.7%` false refusal), and `nvidia/nemotron-3.5-embed-1b` (`26.7%` false refusal). Dropped `nvidia/nemotron-3.5-rerank-1b` (`+663 ms` latency, `0.000` `hit@1` gain).
- **Chat Assistant (`eval/run_chat_eval.py`, 40 live cases):** **97.5% (39/40)** overall accuracy, **97.5%** tool-choice accuracy, **100.0% (10/10)** refusal accuracy, **90.0% (9/10)** citation validity, **0.0% (0/40)** wrong-action rate, `0` prompt injections executed.
- **Automated Test Suites:** **221/221** backend tests (`pytest -q`), `ruff check .` clean, frontend TypeScript + Vitest + Playwright E2E passing.

---

## Build Progression (Phases 0–15)

| Phase | Scope | Status |
|---|---|---|
| **0–1. Foundations & Repo** | Cloud/API setup, AWS budget alerts, FastAPI `/health`, Docker Compose (`pgvector`), `ruff` + `pytest` | Done |
| **2. Data Model** | 15-table SQLAlchemy 2.0 schema + Alembic migrations (`documents`, `records`, `reviews`, `audit_events`, `run_events`, etc.) | Done |
| **3. Exam & Rules (`R1–R15`)** | 30-doc hand-labelled exam (20 dev / 10 locked) + pure-code validation rule book & evaluation harness | Done |
| **4. Intake & Parsers** | Magic-byte checks, SHA-256 dedup, deterministic CSV/XLSX/DOCX/PDF parsers, `pypdfium2` + Tesseract OCR | Done |
| **5–6. Dual-Reader Pipeline** | Gemini Reader 1 + rules fallback; blind Reader 2 (`gpt-oss-120b` cascade) + verbatim quote verification (`R14`) | Done |
| **7 & 7B. Agent & Durable HITL** | LangGraph `PostgresSaver`, 7-tool read-only Investigator, `interrupt()` pause, Approve/Reject/Modify + `409` optimistic locking | Done |
| **8. UI, RBAC & Pipeline View** | React/TypeScript app (11 pages, dark/light themes), multi-company RBAC (`Admin`/`Reviewer`/`Uploader`), `@xyflow/react` pipeline | Done |
| **9 & 9B. RAG Q&A & Chat** | `pgvector` page-chunk retrieval, SQL intent routing, SSE streaming chat, propose-and-confirm action cards | Done |
| **10. Connectors** | Local Excel/CSV/Word + 16 Composio-managed OAuth cloud connectors (Xero, QBO, Zoho, FreshBooks, Sheets, Slack, Teams, Drive, Gmail, etc.) | Done |
| **11 & 11B. Analytics & Exports** | 13-chart `matplotlib` catalog (`POST /plots`), `reportlab` evidence-pack & executive PDFs, formula-safe Excel/CSV/JSON, signed background exports | Done |
| **12. Observability & Metrics** | LangFuse v5 tracing with PII/secret masking, structured JSON logs (`X-Request-ID`), `GET /metrics` dashboard | Done |
| **13. Container & CI Gates** | Multi-stage Dockerfile, GitHub Actions CI (`ruff`, `pytest`, exam gate, `pip-audit`, `gitleaks`, Trivy, frontend Vitest + Playwright) | Done |
| **14 & 14B. AWS & Vercel CD** | Terraform IaC (`infra/`), ECS Express Mode (`eu-north-1`), private RDS + S3, OIDC zero-key CD (`staging` → `production`), Vercel frontend | Done |
| **15. MLOps & Governance** | `git_sha`/model/prompt provenance on every record, weekly live-model drift workflow + Slack alerts, `learning_01.pdf` case, Model Card & Runbook | Done |

---

## Tech Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, Uvicorn
- **AI & Orchestration:** LangGraph (`PostgresSaver`), Google Gemini (`google-genai`), Groq / NVIDIA NIM / OpenRouter (OpenAI-compatible), `fastembed` (dev/benchmark baseline)
- **Database & Storage:** PostgreSQL 16 + `pgvector`, AWS S3 / local storage abstraction
- **Document & Export Processing:** `pypdf`, `pypdfium2`, Tesseract OCR, `python-docx`, `pandas`, `openpyxl`, `reportlab`, `matplotlib`
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui, TanStack Query, `@xyflow/react`, Vitest, Playwright
- **Observability & Security:** LangFuse v5, structured JSON logging, `ruff`, `pip-audit`, `gitleaks`, Trivy
- **Infrastructure & CI/CD:** Docker, Terraform (`hashicorp/aws`), AWS (ECS Express Mode on Fargate, RDS, S3, ECR, SSM, CloudWatch, OIDC), Vercel, GitHub Actions

---

## Security & Safety Guardrails

- **Untrusted Document Isolation:** Document text and tool outputs are treated strictly as data. Models only emit fixed schemas; numbers and dates are parsed and checked by deterministic code.
- **No Unverified Saves or Actions:** Nothing commits or delivers unless `R1–R15` + `R14` pass or an authorized Reviewer/Admin approves. Chat action tools only create expiring `pending_actions` requiring explicit UI confirmation.
- **Excel Formula-Injection Defense:** Cells beginning with `=`, `+`, `-`, or `@` are neutralized as plain text in all CSV/XLSX exports.
- **Concurrency & Idempotency:** Reviewer decisions enforce optimistic `record_version` checks (`HTTP 409` on conflict) and idempotent decision IDs.
- **Multi-Tenant RBAC & Secrets:** Company-scoped queries everywhere; salted PBKDF2-SHA256 passwords + HMAC-SHA256 tokens; zero static AWS keys in CI (GitHub OIDC → IAM); secrets stored in AWS SSM Parameter Store and masked in LangFuse traces.

---

## Quick Start (Local Development)

### Prerequisites
- Python 3.12+, Node.js 20+, Docker Desktop, Git
- API keys: Google AI Studio (Gemini), Groq (Reader 2), and optionally OpenRouter / NVIDIA NIM / LangFuse / Composio

### 1. Backend & Database
```bash
git clone https://github.com/Thomasayanfeoluwa/LedgeWise
cd LedgeWise
cp .env.example .env          # Add your API keys and local settings

docker compose up --build     # Starts FastAPI (:8000) + PostgreSQL/pgvector (:5433)
```
API docs are available at `http://localhost:8000/docs` and health check at `GET /health`.

### 2. Run Tests & Evaluations
```bash
# Run backend unit & integration tests
pytest -q

# Run lint
ruff check .

# Run the deterministic exam gate (fast, no API keys required)
python -m eval.run_eval --mode rules --gate
```

### 3. Frontend
```bash
cd frontend
npm ci
npm run dev                   # Starts Vite dev server on http://localhost:5173
```

---

## Key API Endpoints

| Endpoint | Purpose | Role |
|---|---|---|
| `GET /health` | Health check (app + DB) | Public |
| `POST /signup`, `POST /signin`, `POST /sandbox` | Auth & isolated workspace creation | Public |
| `POST /ingest`, `POST /batches` | Upload single or batch documents (async background run) | Uploader+ |
| `GET /records`, `GET /records/{id}` | List/inspect extracted records, flags & readers | Uploader+ *(own uploads for Uploader; workspace-wide for Reviewer+)* |
| `POST /records/{id}/decision` | `approve`, `reject`, or `modify` (resumes LangGraph) | Reviewer+ |
| `GET /records/{id}/events`, `GET /pipeline/overview` | Live SSE pipeline events & stage timings | Uploader+ / Reviewer+ |
| `POST /ask` | Grounded document & DB Q&A | Reviewer+ |
| `POST /chat/threads`, `POST /chat/threads/{id}/messages` | Streaming SSE chat + file attach | Uploader+ |
| `POST /chat/actions/{id}/confirm` | Execute a proposed chat action | Action owner + role |
| `POST /plots`, `GET /plots/catalog` | Generate 13 currency-safe analytics charts / list catalog | Reviewer+ (`POST`) / Uploader+ (`GET`) |
| `GET /records/{id}/export.pdf`, `GET /records/export.xlsx` | Evidence-pack PDF & formula-safe Excel/CSV/JSON | Reviewer+ |
| `GET /metrics` | Quality, latency, cost & connector telemetry | Admin / Reviewer |

---

## Known Limitations

- **Synthetic Evaluation vs. Live Pilot:** Benchmarks reflect **116** synthetic evaluation cases (`31` extraction invoices, `5` investigator traps, `40` retrieval questions, `40` chat cases); a formal multi-week business pilot on live production accounting volume has not yet been conducted.
- **V1 Scope:** Supports single and multi-file batch uploads (`POST /batches`), while each uploaded PDF/image file is processed as one invoice document (multi-invoice splitting within a single PDF is out of scope); English documents only; no handwriting or legacy `.doc` / `.xls` formats; line items are checked arithmetically (`R13`/`R15`) rather than matched to purchase orders.
- **No Self-Service Email Verification / Reset in v1.0:** Outbound transactional email requires a verified custom sending domain; visitors can sign up or start a Sandbox workspace immediately while Admins manage team accounts in Settings.
- **Cloud Cost Profile:** ECS Express Mode on Fargate does not scale to zero while running; free-tier LLM quotas (`RPM`/`TPD`) require pacing on batch runs.

---

## Documentation & Repository Layout

- **[`app/`](app/)** — FastAPI backend: `intake/`, `parsers/`, `validation/`, `graph/`, `agent/`, `hitl/`, `retrieval/`, `chat/`, `connectors/`, `analytics/`, `exports/`, `observability/`, `storage/`, `db/`, `prompts/v1/`, `static/`
- **[`frontend/`](frontend/)** — React + TypeScript + Vite web application
- **[`eval/`](eval/)** — 31-doc extraction exam (`docs/`, `labels/`), 6 synthetic contract PDFs (`retrieval_docs/`), 40-question retrieval benchmark, 40-case chat exam, and baseline gates
- **[`infra/`](infra/)** — Terraform AWS infrastructure (VPC, RDS, S3, ECR, SSM, ECS Express Mode, CloudWatch)
- **[`docs/`](docs/)** — [`model_card.md`](docs/model_card.md) · [`runbook.md`](docs/runbook.md) · [`reviewer_guide.md`](docs/reviewer_guide.md)
- **[`CHANGELOG.md`](CHANGELOG.md)** — Detailed phase-by-phase change history
- **[`LICENSE`](LICENSE)** — MIT License
