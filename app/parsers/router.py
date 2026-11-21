"""Parser router: send each accepted file to the right parser.

The router is the single place that knows "PDF goes here, image goes there".
Everything downstream works with the ParsedDocument it returns, not raw files.

Parsers are imported lazily so that a missing optional dependency for one
file type (say, Tesseract for OCR) does not break the whole application.
"""


from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


@dataclass
class ParsedDocument:
    """What every parser must return. The rest of the app works with this."""

    text: str
    page_count: int
    file_type: str
    metadata: dict[str, Any] = field(default_factory=dict)

@dataclass
class ParsedPage:
    """Used by the PDF parser when the document has multiple pages."""

    page_number: int
    text: str


def parse_pdf(path: Path) -> ParsedDocument:
    """Delegate to the PDF parser."""
    from app.parsers.pdf import parse as parse_pdf_impl

    return parse_pdf_impl(path)


def parse_image(path: Path) -> ParsedDocument:
    """Delegate to the image/OCR parser."""
    from app.parsers.image import parse as parse_image_impl

    return parse_image_impl(path)


def parse_docx(path: Path) -> ParsedDocument:
    """Delegate to the DOCX parser."""
    from app.parsers.docx import parse as parse_docx_impl

    return parse_docx_impl(path)


def parse_xlsx(path: Path) -> ParsedDocument:
    """Delegate to the Excel parser."""
    from app.parsers.xlsx import parse as parse_xlsx_impl

    return parse_xlsx_impl(path)


def parse_csv(path: Path) -> ParsedDocument:
    """Delegate to the CSV parser (same module as Excel)."""
    from app.parsers.xlsx import parse_csv as parse_csv_impl

    return parse_csv_impl(path)


def parse_text(path: Path) -> ParsedDocument:
    """Delegate to the plain-text parser."""
    from app.parsers.text import parse as parse_text_impl

    return parse_text_impl(path)


# One map from file_type (as reported by intake) to parser function.
_PARSERS: dict[str, Callable[[Path], ParsedDocument]] = {
    "pdf": parse_pdf,
    "image": parse_image,
    "docx": parse_docx,
    "xlsx": parse_xlsx,
    "csv": parse_csv,
    "text": parse_text,
}


def parse(path: Path, file_type: str) -> ParsedDocument:
    """Route a file to its parser. Raises ValueError for unknown types.

    `file_type` comes from intake's check_file() result — one of:
    pdf, image, docx, xlsx, csv, text.
    """
    parser = _PARSERS.get(file_type)
    if parser is None:
        raise ValueError(f"No parser for file type: {file_type!r}")
    return parser(path)
