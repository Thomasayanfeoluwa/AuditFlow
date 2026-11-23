"""DOCX parser: extract paragraphs and tables from a Word document.

Invoice data in Word usually lives in a table. Paragraphs carry notes and
headers. Both are extracted and joined so the downstream reader sees all text.
"""

from __future__ import annotations

from pathlib import Path

from docx import Document

from app.parsers.router import ParsedDocument


def parse(path: Path) -> ParsedDocument:
    """Extract text from a .docx, preserving table rows as pipe-delimited lines."""
    doc = Document(str(path))
    parts: list[str] = []

    for para in doc.paragraphs:
        text = para.text.strip()
        if text:
            parts.append(text)

    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))

    full_text = "\n".join(parts)
    return ParsedDocument(
        text=full_text,
        page_count=1,
        file_type="docx",
        metadata={"paragraph_count": len(doc.paragraphs),
                  "table_count": len(doc.tables)},
    )
