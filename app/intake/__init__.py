"""Intake package — file checks and duplicate detection.

Public API (import from here, not from submodules):

    from app.intake import check_file, IntakeResult, sha256_of, ALLOWED_MIMES

The internal layout (checks.py, hash_store.py, etc.) is a detail.
Importing from `app.intake` keeps callers stable when files move.
"""

from app.intake.checks import (
    ALLOWED_MIMES,
    MAX_PDF_PAGES,
    MAX_SIZE_BYTES,
    IntakeResult,
    check_file,
    detect_mime,
    pdf_page_count,
    sha256_of,
)

__all__ = [
    "ALLOWED_MIMES",
    "MAX_PDF_PAGES",
    "MAX_SIZE_BYTES",
    "IntakeResult",
    "check_file",
    "detect_mime",
    "pdf_page_count",
    "sha256_of",
]
