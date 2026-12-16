"""PDF parser: extract layout-preserved text from a PDF using pypdf.

Uses extraction_mode="layout" with horizontal whitespace compaction so
multi-column invoices preserve visual row alignment between labels and values.
Falls back safely to default extraction if a page or mock does not support layout.
"""

from __future__ import annotations

import re
from pathlib import Path

from pypdf import PdfReader

from app.parsers.router import ParsedDocument, ParsedPage


def _compact_layout_text(raw: str) -> str:
    """Collapse excessive horizontal padding spaces while keeping line order."""
    lines = [re.sub(r" {4,}", "  ", line).strip() for line in (raw or "").splitlines()]
    return "\n".join(line for line in lines if line)


def parse(path: Path) -> ParsedDocument:
    """Extract text from a PDF page by page."""
    reader = PdfReader(str(path))
    pages: list[ParsedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
        text = ""
        try:
            text = page.extract_text(extraction_mode="layout") or ""
            text = _compact_layout_text(text)
        except TypeError:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
        except Exception:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
        pages.append(ParsedPage(page_number=idx, text=text))

    full_text = "\n\n".join(p.text for p in pages)
    return ParsedDocument(
        text=full_text,
        page_count=len(pages),
        file_type="pdf",
        metadata={
            "pages": [{"page_number": p.page_number, "text": p.text} for p in pages],
        },
    )
