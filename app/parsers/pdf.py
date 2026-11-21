"""PDF parser: extract text from a PDF using pypdf.

Handles born-digital PDFs (text already inside). Scanned PDFs whose pages are
images produce empty or near-empty text — rule R12 flags them and the image
parser (OCR) handles them next.

No AI. No invoice field extraction. Just raw text and page count.
"""

from __future__ import annotations

from pathlib import Path

from pypdf import PdfReader

from app.parsers.router import ParsedDocument, ParsedPage


def parse(path: Path) -> ParsedDocument:
    """Extract text from a PDF page by page."""
    reader = PdfReader(str(path))
    pages: list[ParsedPage] = []
    for idx, page in enumerate(reader.pages, start=1):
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
