# Ledgewise

**AI-assisted invoice processing with deterministic validation, independent dual-reader consensus, bounded investigation agents, and durable human-in-the-loop review.**

<p align="center">
  <a href="https://ledgewise-ai.vercel.app"><img src="https://img.shields.io/badge/Live%20App-ledgewise--ai.vercel.app-0f766e" alt="Live App"></a>
</p>

Businesses receive invoices as PDFs, phone photos, screenshots, Word documents, and spreadsheets. Manual retyping is slow and error-prone; template OCR breaks on new layouts; and fully autonomous LLMs fail **silently**—producing plausible, arithmetically valid numbers for the wrong vendor, purchase-order number, or pre-discount total.

**Ledgewise** solves this by pairing LLM extraction with strict deterministic code, an independent second reader, and a durable human-review workflow:

1. **Deterministic first:** Structured files (CSV, XLSX, DOCX) are parsed by code before any AI is called.
2. **Independent dual-reader consensus:** Reader 1 (`gemini-3.5-flash-lite`) extracts structured fields from text or images; Reader 2 (`openai/gpt-oss-120b` via Groq primary, with `@cf/meta/llama-3.3-70b-instruct-fp8-fast` via Cloudflare Workers AI fallback, blind to Reader 1) independently extracts the same fields with verbatim evidence quotes verified in code. Any disagreement triggers a review flag.
3. **15 deterministic safety rules (`R1–R15`):** Pure-code checks validate arithmetic, ISO currencies, plausible tax rates, date ambiguity, duplicates, and line-item totals.
4. **Bounded investigation & durable HITL:** Flagged documents trigger a read-only LangGraph Investigator agent (capped tool calls, timeout, and cost) and pause cleanly via PostgreSQL checkpoints (`PostgresSaver`) for human **Approve / Reject / Modify** decisions—surviving container restarts and deployments without re-running extraction.
5. **Action-gated AI assistant, batch workflows & delivery:** Supports single and multi-file batch uploads (`POST /batches`), a streaming Chat Assistant answering questions with `[filename p.N]` citations (via `pgvector` + `gemini-embedding-2`) and confirmation-gated actions, plus local Excel/CSV/Word exports and **16 Composio-managed OAuth cloud connectors** (Gmail, Outlook, OneDrive, Google Drive, Box, Dropbox, Zoho Mail, Slack, Microsoft Teams, Google Sheets, QuickBooks Online, Xero, Zoho Books, FreshBooks, Notion, and Airtable).

> **Project Scope:** Showcase system running on synthetic/demo data with free-tier/credit cloud services. Live frontend: [ledgewise-ai.vercel.app](https://ledgewise-ai.vercel.app).

---

## Table of Contents

- [Engineering Challenges & Solutions](#engineering-challenges--solutions)
- [Architecture & Document Journey](#architecture--document-journey)
- [AI Models, Providers & Routing](#ai-models-providers--routing)
- [Evaluation & Benchmarks](#evaluation--benchmarks)
  - [Cross-Benchmark Summary (130 Invoices)](#cross-benchmark-summary-130-invoices)
  - [Exam 1: Synthetic Core (30-Doc 3-Way Comparison)](#exam-1-synthetic-core-30-doc-3-way-comparison)
  - [Exam 2: Unclean Historical Corporate Invoices (50 Docs, 2012–2021)](#exam-2-unclean-historical-corporate-invoices-50-docs-20122021)
  - [Exam 3: Contemporary Corporate Invoices (50 Docs, 2024–2026)](#exam-3-contemporary-corporate-invoices-50-docs-20242026)
  - [Investigator Agent, Retrieval & Chat Assistant](#investigator-agent-retrieval--chat-assistant)
  - [Evaluation Scoring Engine & Formulas](#evaluation-scoring-engine--formulas)
  - [Reader 2 Architecture Study: Vision-Language Models vs. Layout-Preserved Text](#reader-2-architecture-study-vision-language-models-vs-layout-preserved-text)
- [Build Progression (Phases 0–15)](#build-progression-phases-015)
- [Tech Stack](#tech-stack)
- [Security & Safety Guardrails](#security--safety-guardrails)
- [Quick Start (Local Development)](#quick-start-local-development)
- [Key API Endpoints](#key-api-endpoints)
- [Known Limitations](#known-limitations)
- [Documentation & Repository Layout](#documentation--repository-layout)

---

## Engineering Challenges & Solutions

### Validating reviewer edits without creating false positives

**Challenge:** Inline field edits submitted with an approval could bypass deterministic validation. Revalidating every approval, including unchanged records, could also introduce soft flags such as the new-vendor rule when no vendor history was available.

**Solution:** A dedicated `validate_after_approve` workflow node runs the rule book when an approval includes field edits, preventing invalid edits from being committed without adding flags to unchanged approvals.

### Keeping database decisions aligned with workflow state

**Challenge:** Persisting a decision and audit event before resuming the workflow could leave the database showing a finalized decision if the workflow failed during resume.

**Solution:** The decision endpoint performs read-only preflight checks, resumes the workflow, and persists the decision and immutable audit event only after the workflow succeeds.

### Verifying pause-and-resume durability

**Challenge:** In-memory checkpoint tests could not establish that paused reviews or investigator questions survive a container restart.

**Solution:** Integration tests use PostgreSQL-backed `PostgresSaver` checkpoints. The interrupt payload includes `record_version` for optimistic concurrency, and investigator questions have a dedicated resume endpoint.

### Preserving zero-trust safety while allowing date ambiguity override

**Challenge:** Hard safety flags like `R11` (ambiguous date formats e.g. `09/03/2026`) and `R14` (Reader 2 date disagreement) blocked reviewer approvals unless fields were modified, causing review deadlocks on valid documents where the date was visually confirmed by a human.

**Solution:** Scoped an explicit rule-override allowlist strictly limited to `invoice_date` (`R11`/`R14`), requiring an authenticated Reviewer or Admin role and a mandatory written reason that records an immutable `rule_override` audit entry, while keeping financial arithmetic and currency invariants (`R1, R3, R4, R5, R7, R13, R15`) strictly non-overridable.

### Eliminating latency stalls in human review and cloud integrations

**Challenge:** Submitting routine reviewer notes triggered full multi-step LLM investigations (~25s), and unbounded third-party SDK calls froze the UI during connector loading and OAuth connection checks.

**Solution:** Decoupled human notes from deep research via an explicit `instruction_mode: "note" | "research"` toggle, moved telemetry flushes onto background tasks, and wrapped third-party connectors in client pooling with 10s timeouts and 5-minute TTL caching for status and dropdown options.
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
5. SECOND READ   Reader 2 (Groq gpt-oss-120b / Cloudflare llama-3.3-70b, blind to R1) + verbatim quote verification (R14)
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

| Component                | Role                                                | Agent?  | Model / Engine                                       | Guardrail                                               |
| ------------------------ | --------------------------------------------------- | ------- | ---------------------------------------------------- | ------------------------------------------------------- |
| **Reader 1 (Extractor)** | Extracts 7 fields + line items from file/image      | No      | `gemini-3.5-flash-lite`                              | Strict JSON schema + rules fallback                     |
| **Reader 2 (Verifier)**  | Blind re-read + verbatim evidence quotes            | No      | `openai/gpt-oss-120b` (Groq → Cloudflare Workers AI) | Quotes verified in source text; outage → `needs_review` |
| **Rule Book (`R1–R15`)** | Arithmetic, dates, currency, duplicates, line items | No      | Pure Python (`app/validation/rules.py`)              | Runs on every path, including human edits               |
| **Investigator**         | Researches flagged docs & asks at most 1 question   | **Yes** | LangGraph + Gemini                                   | 7 read-only tools, step/time/cost caps                  |
| **Chat Assistant**       | Q&A over docs/DB + proposes workspace actions       | **Yes** | LangGraph + Gemini (SSE)                             | Citations required; actions require UI Confirm card     |

---

## AI Models, Providers & Routing

Ledgewise routes every model call through a single settings-driven interface (no hard-coded model names) across **Google Gemini**, **Groq**, **Cloudflare Workers AI** (fallback), and **NVIDIA NIM** (optional embedding benchmark provider), plus local **Tesseract OCR**.

| Job                          | Primary Model                              | Challenger / Fallback                                                           | Failure Policy                                     |
| ---------------------------- | ------------------------------------------ | ------------------------------------------------------------------------------- | -------------------------------------------------- |
| **Reader 1 (Extractor)**     | `gemini-3.5-flash-lite` (Google AI Studio) | Rules-based extractor                                                           | Falls back to rules; record flagged for review     |
| **Reader 2 (Second Reader)** | `openai/gpt-oss-120b` (Groq)               | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` (Cloudflare Workers AI)              | `REVIEWER_FAILURE_POLICY=review` (routes to human) |
| **Investigator Agent**       | `gemini-3.5-flash-lite`                    | `gpt-oss-120b` (Groq)                                                           | Skips investigation; routes to human with flags    |
| **Chat Assistant**           | `gemini-3.5-flash-lite`                    | `gpt-oss-120b` (Groq) / `@cf/meta/llama-3.3-70b-instruct-fp8-fast` (Cloudflare) | Graceful busy error; no unconfirmed actions        |
| **Embeddings**               | `gemini-embedding-2` (1536d)               | `all-MiniLM-L6-v2` (384d, local `fastembed`)                                    | Falls back to PostgreSQL `tsvector` keyword search |
| **Image OCR**                | Tesseract OCR (local)                      | —                                                                               | Images without OCR text route to human review      |

**Why Reader 2 uses a different model family:** Two calls to the same model tend to repeat the same mistakes. Using an independent model family (`openai/gpt-oss-120b` / `@cf/meta/llama-3.3-70b-instruct-fp8-fast` on text/OCR) blind to Reader 1's output turns model disagreement into a reliable silent-error alarm.

---

## Evaluation & Benchmarks

All metrics below are measured across **115 structured synthetic evaluation cases**—a **30-document synthetic exam** (`eval/cases.json`: 20 dev, 10 locked—including real phone photos and adversarial trap cases like "Order Date before Invoice Date", "Bill-To above Vendor", "Amount Due with prior balance", European decimals, and prompt injections), **5 Investigator Agent trap cases**, **40 Retrieval questions**, and **40 Chat Assistant cases**—plus **100 third-party benchmark invoices** across two progressive corporate PDF datasets (**130 invoices total** across Exam 1, Exam 2, and Exam 3), maintaining **0.0% silent errors** on every single evaluation.

### Cross-Benchmark Summary (130 Invoices)

| Benchmark Stage                         | Dataset & Split                                        | Reader 1 Acc.        | Reader 2 Acc.                 | R14 Disagreements | Auto-Approve / STP Rate                        | Safety Catch Rate   | Silent Error Rate |
| --------------------------------------- | ------------------------------------------------------ | -------------------- | ----------------------------- | ----------------- | ---------------------------------------------- | ------------------- | ----------------- |
| **Exam 1: Synthetic Core**              | 30 docs (Clean, Photos, Scans, Adversarial traps)      | 97.1% (204/210)      | Blind text read (`groq:120b`) | 26.7% (8/30)      | **100.0%** routing (30/30)                     | 100.0% (4/4)        | **0.0% (0/30)**   |
| **Exam 2A: Historical 3P (Baseline)**   | 50 unclean corporate PDFs (2012–2021)                  | 97.4% (294/302)      | 40.7% (123/302)               | 100.0% (50/50)    | **0.0% (0/50)** _(Usability collapse)_         | 100.0% (caught all) | **0.0% (0/50)**   |
| **Exam 2B: Historical 3P (Post-Fixes)** | Same 50 unclean corporate PDFs (2012–2021)             | 97.7% (293/300)      | **95.7% (287/300)**           | **18.0% (9/50)**  | **60.0% (30/50)** operational STP              | 100.0% (caught all) | **0.0% (0/50)**   |
| **Exam 3: Contemporary 3P**             | 50 modern digital PDFs (2024–2026: 45 valid + 5 traps) | **100.0% (350/350)** | **98.0% (343/350)**           | **4.0% (2/50)**   | **97.8% (44/45)** valid STP (2.2% false alarm) | **100.0% (5/5)**    | **0.0% (0/50)**   |

### Exam 1: Synthetic Core (30-Doc 3-Way Comparison)

Measured via `python -m eval.run_eval` (`run_rules_all_20261207_114331.json`, `run_r1_all_20261207_115257.json`, `run_r1_r2_all_20261207_120433.json`; under `--sleep 7.0`, 30/30 Reader 1 on Gemini and 30/30 Reader 2 on `groq:120b` with zero fallback).

| Metric                              | Rules Only               | Reader 1 (Gemini)               | Reader 1 + Reader 2 (`groq:120b`)              |
| ----------------------------------- | ------------------------ | ------------------------------- | ---------------------------------------------- |
| **Field-level accuracy (7 fields)** | 82.4% (173/210)          | 97.1% (204/210)                 | **97.1% (204/210)**                            |
| **All 7 fields correct**            | 56.7% (17/30)            | 86.7% (26/30)                   | **86.7% (26/30)**                              |
| **Line-item accuracy (P / R)**      | 0.0% (0/0) / 0.0% (0/34) | 100.0% (34/34) / 100.0% (34/34) | **100.0% (34/34) / 100.0% (34/34)**            |
| **Exact-match rate for totals**     | 76.7% (23/30)            | 96.7% (29/30)                   | **96.7% (29/30)**                              |
| **Safety catch rate**               | 84.6% (11/13)            | 100.0% (4/4)                    | **100.0% (4/4)**                               |
| **False alarm rate**                | 0.0% (0/13)              | 0.0% (0/15)                     | **0.0% (0/15)**                                |
| **Routing accuracy**                | 93.3% (28/30)            | 76.7% (23/30)                   | **100.0% (30/30)** _(20/20 dev, 10/10 locked)_ |
| **Silent errors**                   | 6.7% (2/30)              | 0.0% (0/30)                     | **0.0% (0/30)**                                |

_Without Reader 2, Gemini auto-approved 7 degraded phone photos (`76.7%` routing). The 4 remaining field misses are deliberate impossible/ambiguous traps (`clean_06`, `photo_09`, `messy_04`, `messy_08`), all 4 caught and routed to human review._

<details>
<summary>Group breakdown (Clean / Photos / Messy) & Dev vs. Locked split</summary>

| Metric                       | Clean (10)     | Photos & Scans (10) | Messy (10)     | All 30              |
| ---------------------------- | -------------- | ------------------- | -------------- | ------------------- |
| Field accuracy               | 95.7% (67/70)  | 98.6% (69/70)       | 97.1% (68/70)  | **97.1% (204/210)** |
| Exact-match totals           | 100.0% (10/10) | 90.0% (9/10)        | 100.0% (10/10) | **96.7% (29/30)**   |
| Safety catch / Silent errors | 100% / 0%      | 100% / 0%           | 100% / 0%      | **100.0% / 0.0%**   |
| Routing accuracy             | 100.0% (10/10) | 100.0% (10/10)      | 100.0% (10/10) | **100.0% (30/30)**  |

- **Dev (20):** 97.1% field acc, 100.0% line items, 100.0% exact totals, 100.0% routing, 0/20 silent errors.
- **Locked (10):** 97.1% field acc, 100.0% line items, 90.0% exact totals, 100.0% routing, 0/10 silent errors.

</details>

### Exam 2: Unclean Historical Corporate Invoices (50 Docs, 2012–2021)

Sourced from `aws-samples/amazon-textract-invoice-processor`, `femstac/Sample-Pdf-invoices`, and `invoice-x/invoice2data` across USD, EUR, and INR.

**Purpose of this test:** Stress-test Ledgewise against **unclean, out-of-distribution real-world documents** to uncover production edge cases before testing contemporary volume.

#### What Made This Dataset "Unclean" (Verified Root Causes)

1. **Stale Invoice Dates (`43/50` docs):** Dated **2012–2021** (>5 years old in 2026), triggering deterministic aging rule `R2`.
2. **Corrupted Invoices (`4/50` docs):** 3 blank `$0.00` SuperStore PDFs missing vendor and invoice number, plus `oyo.pdf` missing an invoice number (`R1`).
3. **Multi-Column Stacked PDF Layouts:** `pypdf`'s default stream extractor jumbled values (e.g. `Dec 25 2012`, `$1,801.67`) above separated label blocks (`Date:`, `Total:`), crippling text-only Reader 2 while Vision Reader 1 saw the visual columns.
4. **Tax-Inclusive & Discounted Line Items (`R13` / `R15`):** International invoices (`coolblue1.pdf`, `FlipkartInvoice.pdf`, `free_fiber.pdf`, `saeco.pdf`) where line items include VAT while the subtotal is pre-tax (`R13`), a per-line discount column in `AzureInterior.pdf` (`R15`), and `$0.02–$0.05` SuperStore rounding gaps.
5. **Dual-Brand Headers, Rotated Text & Image-Only Logos (`R14`):** PDFs printing two entity names (`Global Wholesaler` / `Azure Interior`; `ALEXINUX` / `NETPRESSE`), logos with company text embedded strictly as graphics (`saeco.pdf`), and rotated/incomplete PDF streams (`aws_random_invoice2.pdf`).
6. **Ambiguous Numeric Dates (`2/50` docs) & Non-English Layouts:** Unresolved `dd/mm/yyyy` dates (`06/12/2022`, `8-9-2022`) flagged by `R11`, plus German layouts (`QualityHosting.pdf` prints `Total EUR 34,73` with no separate `Subtotal` line).

#### Before vs. After Benchmark Progression (`eval/third_party/`)

| Metric                                                            | Baseline (`BEFORE`)          | Iteration 1 (Layout + Normalization)                                   | Final (`AFTER_V2`)                                 |
| ----------------------------------------------------------------- | ---------------------------- | ---------------------------------------------------------------------- | -------------------------------------------------- |
| **Reader 1 Accuracy (Gemini Vision)**                             | 97.4% (294/302)              | 98.0% (295/301)                                                        | **97.7% (293/300)**                                |
| **Reader 2 Accuracy (Layout Text)**                               | 40.7% (123/302)              | 90.4% (272/301)                                                        | **95.7% (287/300)**                                |
| **R14 Disagreement Rate**                                         | 100.0% (50/50)               | 44.0% (22/50)                                                          | **18.0% (9/50)**                                   |
| **Reader 2 Providers Used**                                       | Groq 49 / OpenRouter 1       | Groq 28 / Cloudflare 22                                                | **Groq 27 / Cloudflare 23** _(0 failures)_         |
| **Strict Cold-Start Routing** _(2026 date, empty vendor history)_ | 50/50 review _(harness bug)_ | 50/50 review _(harness bug)_                                           | **49 needs_review, 1 needs_review_note**           |
| **Operational STP** _(recurring vendor, sans `R2` 2012 age)_      | 0.0% (0/50)                  | 56.0% (28/50) reader consensus _(50 − 22 R14 flags; sans other rules)_ | **60.0% (30/50) auto-approved**, 1 note, 19 review |
| **Silent Errors (Escaped bad data)**                              | **0.0% (0/50)**              | **0.0% (0/50)**                                                        | **0.0% (0/50)**                                    |

_Key Takeaway:_ In the baseline audit, Ledgewise's safety rules prevented bad data from escaping, but usability collapsed (`100%` human review). After layout extraction, whitespace-normalized quotes, currency symbol mapping, and provider failover, **Reader 2 field accuracy leaped from `40.7%` to `95.7%`**, reader disagreements plummeted from `100%` to `18%`, and operational auto-approval climbed to `60.0%` with **0 silent errors**.

### Exam 3: Contemporary Corporate Invoices (50 Docs, 2024–2026)

To measure modern accounts-payable processing without legacy 2012–2021 dataset age or formatting corruption, we benchmarked against **50 recent English digital PDFs (2024–2026)** from `DrewKraken/invoice-extraction-benchmark` (**45 valid multi-currency invoices** across `USD`, `GBP`, `EUR`, `NAD`, `ZAR`, `ZMW` + **5 deliberate safety traps**: 3 inflated totals, 1 line-sum mismatch, and 1 missing invoice number).

#### Scorecard Results (`eval/recent_third_party/results/benchmark_recent_v1.json`)

| Scorecard Metric                                                   | Target | Measured Result (`recent_v1`)                             |
| ------------------------------------------------------------------ | ------ | --------------------------------------------------------- |
| **1. Reader 1 Field Accuracy (Gemini Vision)**                     | > 95%  | **100.0% (350/350)**                                      |
| **1. Reader 2 Field Accuracy (Cloudflare 47 / Groq 2 / Outage 1)** | > 90%  | **98.0% (343/350)**                                       |
| **2. R14 Disagreement Rate**                                       | < 10%  | **4.0% (2/50)**                                           |
| **3. False-Alarm Rate** _(Valid invoices routed to review)_        | < 5%   | **2.2% (1/45)** _(44 of 45 valid invoices auto-approved)_ |
| **4. Safety Catch Rate** _(Defective invoices caught for review)_  | 100%   | **100.0% (5/5)**                                          |
| **5. Silent Error Rate** _(Bad data auto-approved)_                | 0.0%   | **0.0% (0/50)**                                           |

#### Operational vs. Strict Routing Breakdown

- **Operational Routing (Recurring Vendor History):**
  - **Auto-Approved:** **44 / 50 (88.0% overall STP; 97.8% STP on valid invoices)**
  - **Needs Review (6 / 50):**
    - `clean-us-overpaid-invoice` $\rightarrow$ Caught by `R4` (total inflated by ~23% over subtotal + tax) and `R11`.
    - `hard-lines-vs-subtotal` $\rightarrow$ Caught by `R13` (line item amounts sum to different total than subtotal).
    - `hard-total-inflated` $\rightarrow$ Caught by `R4` (total 19% above subtotal + VAT).
    - `hard-total-small-residual` $\rightarrow$ Caught by `R4` (total 4% above subtotal + VAT).
    - `hard-missing-invoice-number-1` $\rightarrow$ Gemini faithfully refused to hallucinate a missing invoice number, caught by `R1`.
    - `currency-nad-bare-dollar` _(The 1 False Alarm)_ $\rightarrow$ Reader 1 (Gemini) observed the Windhoek, Namibia vendor address and extracted `NAD`, while Reader 2 defaulted bare `$` to `USD`. `R14` caught the disagreement and paused for human review rather than guessing currency.
- **Strict Cold-Start Routing (Empty Vendor History):** 44 routed to `needs_review_note` (`R9` new vendor note), 6 routed to `needs_review` (`0` `R2` date aging flags, verifying 100% contemporary document dates).

### Investigator Agent, Retrieval & Chat Assistant

- **Investigator Agent (`eval/run_investigator_eval.py`):** **100.0% (5/5)** proposal accuracy (mock & live Gemini), `1.0` avg tool calls/doc in deterministic mock mode (`5/5` cases) and `1.2` in live Gemini (`6/5` cases; cap: 5), `<$0.002`/doc (cap: `$0.02`), `0.0%` silent error delta.
- **Retrieval Benchmark (`eval/run_retrieval_eval.py`, 40 questions across 44 page-chunks from `eval/docs/` + `eval/retrieval_docs/` [6 synthetic multi-page contracts]):** Selected **`gemini-embedding-2` (1536d)** with `hit@1 = 1.000`, `hit@3 = 1.000`, `MRR = 1.000`, `refusal_accuracy = 0.900` (`3.3%` false refusal at `RETRIEVAL_MIN_SCORE=0.73`), `787.1 ms` latency. Benchmarked against `all-MiniLM-L6-v2` (`0.933` hit@1), `gemini-embedding-001` (`16.7%` false refusal), and `nvidia/nemotron-3.5-embed-1b` (`26.7%` false refusal). Dropped `nvidia/nemotron-3.5-rerank-1b` (`+663 ms` latency, `0.000` `hit@1` gain).
- **Chat Assistant (`eval/run_chat_eval.py`, 40 live cases):** **97.5% (39/40)** overall accuracy, **97.5%** tool-choice accuracy, **100.0% (10/10)** refusal accuracy, **90.0% (9/10)** citation validity, **0.0% (0/40)** wrong-action rate, `0` prompt injections executed.
- **Automated Test Suites:** **242/242** backend tests (`pytest -q`), `ruff check .` clean, frontend TypeScript + Vitest + Playwright E2E passing.

### Evaluation Scoring Engine & Formulas

Every document is evaluated field-by-field against verified ground truth across the 7 core fields (`vendor`, `invoice_number`, `invoice_date`, `currency`, `subtotal`, `tax`, `total`):

- **Text Fields (`vendor`, `invoice_number`, `currency`):** Whitespace-stripped and case-normalized; exact match scores 1 point (`0` if missing or mismatched).
- **Dates (`invoice_date`):** Converted to ISO `YYYY-MM-DD`; exact match scores 1 point.
- **Financial Amounts (`subtotal`, `tax`, `total`):** Compared within cent tolerance (`abs(predicted - expected) <= 0.01`); match scores 1 point. _(Fields not printed on an invoice and marked `null` in ground truth are excluded from the field-accuracy denominator)._

#### Scorecard Metrics

1. **Field Accuracy (Reader 1 & Reader 2):**

$$\text{Field Accuracy} = \frac{\text{Correct Fields Extracted}}{\text{Total Scored Fields (up to } N \times 7\text{)}} \times 100\%$$

2. **R14 Disagreement Rate:**

$$\text{R14 Disagreement Rate} = \frac{\text{Docs where Reader 2 disagreed with Reader 1, missed a field, or failed quote check}}{\text{Total Invoices } (N)} \times 100\%$$

3. **False-Alarm Rate:**

$$\text{False-Alarm Rate} = \frac{\text{Valid, correctly extracted invoices routed to Human Review}}{\text{Total valid, correctly extracted invoices}} \times 100\%$$

4. **Safety Catch Rate** _(target: `100.0%`)_:

$$\text{Safety Catch Rate} = \frac{\text{Invalid or misextracted invoices flagged for review}}{\text{Total invalid or misextracted invoices}} \times 100\%$$

5. **Silent Error Rate** _(the golden AP safety metric — target: `0.0%`)_:

$$\text{Silent Error Rate} = \frac{\text{Invoices with wrong data or expected review that were auto-approved}}{\text{Total Invoices } (N)} \times 100\%$$

### Reader 2 Architecture Study: Vision-Language Models vs. Layout-Preserved Text

To solve multi-column PDF text scrambling without weakening Ledgewise's zero-trust quote verification (`R14`), we empirically benchmarked Vision-Language Models (VLMs) against layout-preserved text models:

| Candidate Architecture       | Model Tested                               | Avg. Latency    | Observed Behavior & Outcome                                                                                                                                                                        | Verdict      |
| ---------------------------- | ------------------------------------------ | --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| **Vision (OpenRouter)**      | `nvidia/nemotron-3.5-super-vl`             | 21s – 432s      | High extraction accuracy, but severe latency spikes (up to 7+ mins/doc) and OCR punctuation smoothing (e.g. `"August 3, 2014"` vs. `"August 3 , 2014"`) that broke literal substring quote checks. | **Rejected** |
| **Vision (Cloudflare)**      | `llama-3.2-11b-vision-instruct`            | 8.1s            | Ignored JSON schema constraints and hallucinated a 30% discount (`$540.50`) as `tax`.                                                                                                              | **Rejected** |
| **Vision (Cloudflare)**      | `llama-4-scout-17b-16e-instruct`           | 12.5s           | Clean JSON, but returned `quote: null` on currency, triggering false `R14` disagreements.                                                                                                          | **Rejected** |
| **Layout Text (Cloudflare)** | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | **3.8s – 6.0s** | **98.0% accuracy** and 100% quote compatibility with resilient JSON formatting.                                                                                                                    | **Fallback** |
| **Layout Text (Groq)**       | `openai/gpt-oss-120b`                      | **2.7s – 7.6s** | **95.7% accuracy** and character-exact quote matching; pauses cleanly on daily token quotas (Fastest interactive speed).                                                                           | **Primary**  |

**Why Layout-Preserved Text Won:** Because **Reader 1 (Gemini)** operates visually on page images (scoring `100.0%` on contemporary invoices), keeping **Reader 2** on layout-preserved text preserves **true modality independence** (visual rendering vs. textual character streams), eliminates correlated vision errors, and provides fast, sub-6-second consensus with **0.0% silent errors**.

------



https://github.com/user-attachments/assets/c0d2db5f-670f-4ed9-a102-14bb608bfee4



## Production Observability & Telemetry (LangFuse)

LedgeWise instruments every pipeline run, dual-reader consensus check, and human-in-the-loop pause with **LangFuse v5** tracing, PII/secret redaction, and per-span token/cost tracking:

<p>
  <strong>1. End-to-End Pipeline Trace &amp; Dual-Reader Execution Tree</strong><br>
  <img width="1296" height="573" alt="LangFuse End-to-End Pipeline Trace" src="https://github.com/user-attachments/assets/e0842e72-2f1b-4426-8e5f-a357e02ab8d3" />
</p>

<br>

<p>
  <strong>2. Span Latency, Token Consumption &amp; Cost Telemetry</strong><br>
  <img width="1312" height="565" alt="LangFuse Span Latency and Cost Breakdown" src="https://github.com/user-attachments/assets/4efd1eb4-4580-4ee3-be0f-4a81b4f9a7f7" />
</p>

<br>

<p>
  <strong>3. Redacted Metadata &amp; Run Provenance Inspection</strong><br>
  <img width="1285" height="563" alt="LangFuse Redacted Metadata and Provenance" src="https://github.com/user-attachments/assets/3b771ffe-f2f5-4afb-bda5-902f5170474e" />
</p>

---

## Build Progression (Phases 0–15)

| Phase                             | Scope                                                                                                                                                   | Status |
| --------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------ |
| **0–1. Foundations & Repo**       | Cloud/API setup, AWS budget alerts, FastAPI `/health`, Docker Compose (`pgvector`), `ruff` + `pytest`                                                   | Done   |
| **2. Data Model**                 | 15-table SQLAlchemy 2.0 schema (expanded to 18 in Phase 8) + Alembic migrations (`documents`, `records`, `reviews`, `audit_events`, `run_events`, etc.) | Done   |
| **3. Exam & Rules (`R1–R15`)**    | 30-doc hand-labelled exam (20 dev / 10 locked) + pure-code validation rule book & evaluation harness                                                    | Done   |
| **4. Intake & Parsers**           | Magic-byte checks, SHA-256 dedup, deterministic CSV/XLSX/DOCX/PDF parsers, `pypdfium2` + Tesseract OCR                                                  | Done   |
| **5–6. Dual-Reader Pipeline**     | Gemini Reader 1 + rules fallback; blind Reader 2 (`gpt-oss-120b` / `llama-3.3-70b` cascade) + verbatim quote verification (`R14`)                       | Done   |
| **7 & 7B. Agent & Durable HITL**  | LangGraph `PostgresSaver`, 7-tool read-only Investigator, `interrupt()` pause, Approve/Reject/Modify + `409` optimistic locking                         | Done   |
| **8. UI, RBAC & Pipeline View**   | React/TypeScript app (11 pages, dark/light themes), multi-company RBAC (`Admin`/`Reviewer`/`Uploader`), `@xyflow/react` pipeline                        | Done   |
| **9 & 9B. RAG Q&A & Chat**        | `pgvector` page-chunk retrieval, SQL intent routing, SSE streaming chat, propose-and-confirm action cards                                               | Done   |
| **10. Connectors**                | Local Excel/CSV/Word + 16 Composio-managed OAuth cloud connectors (Xero, QBO, Zoho, FreshBooks, Sheets, Slack, Teams, Drive, Gmail, etc.)               | Done   |
| **11 & 11B. Analytics & Exports** | 13-chart `matplotlib` catalog (`POST /plots`), `reportlab` evidence-pack & executive PDFs, formula-safe Excel/CSV/JSON, signed background exports       | Done   |
| **12. Observability & Metrics**   | LangFuse v5 tracing with PII/secret masking, structured JSON logs (`X-Request-ID`), `GET /metrics` dashboard                                            | Done   |
| **13. Container & CI Gates**      | Multi-stage Dockerfile, GitHub Actions CI (`ruff`, `pytest`, exam gate, `pip-audit`, `gitleaks`, Trivy, frontend Vitest + Playwright)                   | Done   |
| **14 & 14B. AWS & Vercel CD**     | Terraform IaC (`infra/`), ECS Express Mode (`eu-north-1`), private RDS + S3, OIDC zero-key CD (`staging` → `production`), Vercel frontend               | Done   |
| **15. MLOps & Governance**        | `git_sha`/model/prompt provenance on every record, weekly live-model drift workflow + Slack alerts, `learning_01.pdf` case, Model Card & Runbook        | Done   |

---

## Tech Stack

- **Backend:** Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2, Uvicorn
- **AI & Orchestration:** LangGraph (`PostgresSaver`), Google Gemini (`google-genai`), Groq, Cloudflare Workers AI, `fastembed` (dev/benchmark baseline)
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
- **Full Accounts-Payable Symmetry & Credit Notes:** Financial connector delivery supports both standard supplier invoices (`ACCPAY` on `/Invoices`) and negative supplier credit notes (`ACCPAYCREDIT` on `/CreditNotes`) with positive line items, explicit subtotal fallbacks, and post-create readback total verification.

---

## Quick Start (Local Development)

### Prerequisites

- Python 3.12+, Node.js 20+, Docker Desktop, Git
- API keys: Google AI Studio (Gemini), Groq / Cloudflare Workers AI (Reader 2), and optionally NVIDIA NIM (embeddings) / LangFuse / Composio

### 1. Backend & Database

```bash
git clone https://github.com/Thomasayanfeoluwa/LedgeWise
cd LedgeWise
cp .env.example .env          # Add API keys and local settings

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

| Endpoint                                                   | Purpose                                                   | Role                                                                 |
| ---------------------------------------------------------- | --------------------------------------------------------- | -------------------------------------------------------------------- |
| `GET /health`                                              | Health check (app + DB)                                   | Public                                                               |
| `POST /signup`, `POST /signin`, `POST /sandbox`            | Auth & isolated workspace creation                        | Public                                                               |
| `POST /ingest`, `POST /batches`                            | Upload single or batch documents (async background run)   | Uploader+                                                            |
| `GET /records`, `GET /records/{id}`                        | List/inspect extracted records, flags & readers           | Uploader+ _(own uploads for Uploader; workspace-wide for Reviewer+)_ |
| `POST /records/{id}/decision`                              | `approve`, `reject`, or `modify` (resumes LangGraph)      | Reviewer+                                                            |
| `GET /records/{id}/events`, `GET /pipeline/overview`       | Live SSE pipeline events & stage timings                  | Uploader+ / Reviewer+                                                |
| `POST /ask`                                                | Grounded document & DB Q&A                                | Reviewer+                                                            |
| `POST /chat/threads`, `POST /chat/threads/{id}/messages`   | Streaming SSE chat + file attach                          | Uploader+                                                            |
| `POST /chat/actions/{id}/confirm`                          | Execute a proposed chat action                            | Action owner + role                                                  |
| `POST /plots`, `GET /plots/catalog`                        | Generate 13 currency-safe analytics charts / list catalog | Reviewer+ (`POST`) / Uploader+ (`GET`)                               |
| `GET /records/{id}/export.pdf`, `GET /records/export.xlsx` | Evidence-pack PDF & formula-safe Excel/CSV/JSON           | Reviewer+                                                            |
| `GET /metrics`                                             | Quality, latency, cost & connector telemetry              | Admin / Reviewer                                                     |

---

## Known Limitations

- **Benchmark Coverage vs. Enterprise Pilot:** The system has been evaluated across **215 total cases**—including the **115-case synthetic test suite** (30 extraction invoices, 5 investigator traps, 40 retrieval questions, 40 chat cases) and **100 third-party benchmark invoices** (50 historical corporate PDFs from AWS Textract / invoice2data + 50 contemporary 2024–2026 multi-currency PDFs incl. 5 traps). While achieving 0.0% silent errors across all 215 cases, a formal multi-week enterprise pilot integrated directly into a live corporate accounting ledger has not yet been conducted.
- **V1 Document & File Scope:** Each uploaded PDF or image is processed as a single invoice document (multi-invoice splitting within a single multi-page PDF is out of scope and routes to human review); optimized for English-language Latin-script invoices across major international currencies (USD, EUR, GBP, INR, ZAR, NAD, ZMW); handwritten receipts and legacy binary `.doc` / `.xls` formats are not supported; line items are validated arithmetically (`R13`/`R15`) rather than 3-way matched to external purchase order databases.
- **No Self-Service Email Verification / Reset in v1.0:** Outbound transactional email requires a verified custom sending domain; visitors can sign up or start an isolated Sandbox workspace immediately while Admins manage team credentials in Settings.
- **Cloud Cost & Free-Tier Provider Quotas:** ECS Express Mode on Fargate does not scale to zero while active; free-tier LLM provider quotas (such as Groq's 200k daily token limit or transient Gemini demand spikes) require batch request pacing (`~7s/doc`) and rely on automated provider failover (Groq $\rightarrow$ Cloudflare Workers AI).

---

## Documentation & Repository Layout

- **[`app/`](app/)** — FastAPI backend: `intake/`, `parsers/`, `validation/`, `graph/`, `agent/`, `hitl/`, `retrieval/`, `chat/`, `connectors/`, `analytics/`, `exports/`, `observability/`, `storage/`, `db/`, `prompts/v1/`, `static/`
- **[`frontend/`](frontend/)** — React + TypeScript + Vite web application
- **[`eval/`](eval/)** — 30-doc extraction exam (`docs/`, `labels/`), 6 synthetic contract PDFs (`retrieval_docs/`), 40-question retrieval benchmark, 40-case chat exam, and baseline gates
- **[`infra/`](infra/)** — Terraform AWS infrastructure (VPC, RDS, S3, ECR, SSM, ECS Express Mode, CloudWatch)
- **[`docs/`](docs/)** — [`model_card.md`](docs/model_card.md) · [`runbook.md`](docs/runbook.md) · [`reviewer_guide.md`](docs/reviewer_guide.md)
- **[`CHANGELOG.md`](CHANGELOG.md)** — Detailed phase-by-phase change history
- **[`LICENSE`](LICENSE)** — MIT License
