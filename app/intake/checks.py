"""Intake checks: reject bad files at the door. No AI, no parsing, no cost.

Checks, in order:
  1. File content is an allowed type (magic bytes, not extension).
  2. File size is within the configured limit.
  3. PDF page count is within the limit (image files skip this).
  4. File hash is not already in the database (exact duplicate).

Anything rejected here is rejected for free — no parser runs, no AI is called.
"""


from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

import magic
from pypdf import PdfReader

# Allowed MIME types (must match parser coverage in app/parsers/).
ALLOWED_MIMES: dict[str, str] = {
    "application/pdf": "pdf",
    "image/png": "image",
    "image/jpeg": "image",
    "image/tiff": "image",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "xlsx",
    "text/plain": "text",
    "text/csv": "csv",
}

MAX_SIZE_BYTES = 25 * 1024 * 1024  # 25 MB
MAX_PDF_PAGES = 100


@dataclass(frozen=True)
class IntakeResult:
    """Outcome of the intake checks. `accepted=True` means safe to parse."""
    accepted: bool
    file_type: str | None
    sha256: str
    size_bytes: int
    mime_type: str | None = None
    reason: str | None = None


def sha256_of(path: Path) -> str:
    """Return the SHA-256 hash of a file. Read in 1 MB chunks."""
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_mime(path: Path) -> str:
    """Return the MIME type as reported by libmagic (content, not extension)."""
    mime = magic.from_file(str(path), mime=True)
    return mime or ""


def pdf_page_count(path: Path) -> int | None:
    """Return page count for a PDF, or None if it cannot be read."""
    try:
        reader = PdfReader(str(path))
        return len(reader.pages)
    except Exception:
        return None


def check_file(
    path: Path,
    existing_hashes: set[str] | None = None,
    *,
    max_size_bytes: int = MAX_SIZE_BYTES,
    max_pdf_pages: int = MAX_PDF_PAGES,
) -> IntakeResult:
    """Run all four intake checks on one file.

    `existing_hashes` — SHA-256 values already stored in the documents table.
    Pass `None` to skip the duplicate check (e.g. first upload of a batch).
    """
    if not path.exists() or not path.is_file():
        return IntakeResult(
            accepted=False, file_type=None, sha256="", size_bytes=0,
            reason=f"File not found: {path.name}",
        )

    size = path.stat().st_size
    sha = sha256_of(path)

    # 1. Size first (fast, no content read needed beyond stat)
    if size == 0:
        return IntakeResult(
            accepted=False, file_type=None, sha256=sha, size_bytes=0,
            reason="File is empty",
        )
    if size > max_size_bytes:
        return IntakeResult(
            accepted=False, file_type=None, sha256=sha, size_bytes=size,
            reason=f"File too large ({size:,} bytes, limit {max_size_bytes:,})",
        )

    # 2. Real type by content
    mime = detect_mime(path)
    file_type = ALLOWED_MIMES.get(mime)
    if file_type is None:
        return IntakeResult(
            accepted=False, file_type=None, sha256=sha, size_bytes=size,
            reason=f"Unsupported file type: {mime or 'unknown'}",
        )

    # 3. PDF page limit
    if file_type == "pdf":
        pages = pdf_page_count(path)
        if pages is None:
            return IntakeResult(
                accepted=False, file_type="pdf", sha256=sha, size_bytes=size,
                reason="PDF cannot be read",
            )
        if pages > max_pdf_pages:
            return IntakeResult(
                accepted=False, file_type="pdf", sha256=sha, size_bytes=size,
                reason=f"PDF too long ({pages} pages, limit {max_pdf_pages})",
            )

    # 4. Duplicate file
    if existing_hashes is not None and sha in existing_hashes:
        return IntakeResult(
            accepted=False, file_type=file_type, sha256=sha, size_bytes=size,
            reason="Exact duplicate of an already uploaded file",
        )

    return IntakeResult(
        accepted=True, file_type=file_type, sha256=sha, size_bytes=size,
        mime_type=mime,
    )
