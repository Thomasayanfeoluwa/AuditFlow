# AuditFlow — Deferred Items, Custom Additions & Future Packaging

Every item below was intentionally deferred to its proper phase or added beyond the base specification. Nothing is dropped; each item activates at the phase listed.

---

## Deferred Minor Polish (From Phases 8 & 9)

- **From Phase 8 (`docs/reviewer_guide.md`):**
  - Capture 2–3 screenshots of the live UI (`localhost:5173`) and link them inside `docs/reviewer_guide.md`.
- **From Phase 8/9 (Pre-CI Security Hygiene — do before Phase 13 `gitleaks`):**
  - Remove hardcoded dev fallback values for `creator_email`, `creator_password`, and `auth_secret` in `app/config.py` (keep real values strictly in `.env` and AWS SSM / Modal Secrets; `.env.example` stays blank).
- **From Phase 9 (Retrieval Scale & Live Endpoint Check):**
  - **Scale stress test (deferred from Phase 9 Option B):** Expand `eval/make_retrieval_docs.py` with 100–150+ synthetic distractor pages and re-verify `RETRIEVAL_MIN_SCORE=0.73` and whether `HYBRID_SEARCH` helps at larger archive sizes (before Phase 16 Pilot).
  - **Live-key `/ask` smoke check:** Run one live `POST /ask` query against Docker with real `GEMINI_API_KEY` on an uploaded PDF to verify end-to-end latency and `[filename p.N]` citation formatting in the running container.
  - **Requirements cleanup:** Keep `fastembed==0.9.1` in `requirements-dev.txt` (dev/eval baseline only) rather than `requirements.txt` so production Docker builds stay ~30 MB slimmer.

---

## Custom Additions Wired in Upcoming Phases

- **Phase 9B (Chat Assistant):**
  - Wire `frontend/src/pages/Chat.tsx` (currently UI shell with `ActionCard`) to live `/chat/threads`, SSE streaming (with 15–20s heartbeat), retrieval/DB tools, and `/chat/actions/{id}/confirm` + `/cancel`.
- **Phase 10 (Connectors):**
  - Update `app/connectors/` to load per-company credentials from the `company_connectors` DB table (built in Phase 8) instead of global `.env` keys alone.
  - Wire `check_xero_for_bill` in `app/agent/tools.py:145` (currently `not_available` stub).
- **Phase 11 (Charts & Reports):**
  - Wire the **Generate plots** button in `frontend/src/pages/Dashboard.tsx` to `POST /plots` and render real `matplotlib` chart images.
- **Phase 11B (Downloads — PDF & Excel):**
  - Wire Excel (`.xlsx`), Record PDF Evidence Pack, and Executive Report PDF buttons in `frontend/src/pages/Downloads.tsx` to backend `openpyxl` / `reportlab` endpoints (CSV & JSON client downloads already work).
- **Phases 11–14 (Data Retention & Privacy Control):**
  - Add an Admin **"Delete All Company Data"** button in Settings + automated `RETENTION_DAYS` purge job for old uploads and records.

---

## Post-v1.0 Packaging & Optional Extensions (After Phase 15)

- **Installable Desktop & Mobile Apps (Single React `frontend/` Codebase):**
  - **PWA (Progressive Web App) — $0:** Installable on Windows, MacBook, Android, and iPhone directly from the browser ("Install App" / "Add to Home Screen").
  - **Tauri — $0:** Native desktop installers (`.exe`/`.msi` for Windows, `.dmg`/`.app` for MacBook).
  - **Capacitor Android — $0 `.apk` / $25 Google Play Store:** Native Android app package.
  - **Capacitor iOS — $99/year Apple Developer Program:** Native iPhone app distribution.
- **Phase 17 Optional Extensions (Only after Phase 16 Pilot):**
  - Email intake via Amazon SES, read-only MCP Server / Enterprise ERP Client integration, Isolation Forest anomaly detector, PO line-item matching, multi-language support, Amazon SQS upload queue.