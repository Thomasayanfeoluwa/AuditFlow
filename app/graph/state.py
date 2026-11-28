"""Graph state — the single dict that flows through every pipeline step.

Each node reads what it needs from this dict, and returns a small partial dict
that LangGraph merges into the running state. Nodes never mutate state directly.

Fields are grouped by stage. None of them is required on entry except
record_id, file_path, text, img_bytes, mime, ocr_text (the input fields).
Everything else is populated by the pipeline itself.
"""

from __future__ import annotations

from typing import Any, TypedDict

from app.schemas import EvidenceQuote, Flag, Invoice


class GraphState(TypedDict, total=False):
    # --- Input (set before the graph runs) ---
    record_id: str          # stable ID; becomes thread_id when checkpointer is added
    file_path: str
    text: str               # extracted text (PDFs: PDF text; images: "")
    img_bytes: bytes | None # raw bytes for Reader 1's vision input (images/PDF)
    mime: str
    ocr_text: str           # text Reader 2 reads (PDFs: same as text; images: Tesseract)

    # --- Reader 1 ---
    inv: Invoice | None
    inv_source: str         # "gemini" | "fallback" | "failed"

    # --- Reader 2 ---
    inv2: Invoice | None
    quotes2: dict[str, EvidenceQuote]
    r2_model: str           # "groq:120b" | "groq:20b" | "nvidia:..." | "openrouter:..." | "all_failed"

    # --- Comparison and validation ---
    r14_flags: list[Flag]
    validation_flags: list[Flag]

    # --- Routing ---
    route: str              # "auto_approve" | "needs_review" | "needs_review_note" | "blocked"

    # --- Investigator (added in P7.5) ---
    investigation_summary: str | None
    investigation_actions: list[dict[str, Any]]
        # --- Investigator pause/resume state ---
    investigator_messages: list[dict[str, Any]]
    investigator_actions: list[dict[str, Any]]
    investigator_executions: dict[str, int]
    investigator_step: int
    investigation_paused: bool
    pending_question: str | None
    reviewer_answer: str | None

    # ---  approval decision ---
    decision: dict[str, Any] | None
    decision_rounds: int

    # --- Human decision (added in P7.6) ---
    decision: dict[str, Any] | None

    # --- Output ---
    error: str | None
