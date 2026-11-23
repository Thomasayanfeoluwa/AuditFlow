"""Plain text parser: read a .txt file as-is."""

from __future__ import annotations

from pathlib import Path

from app.parsers.router import ParsedDocument


def parse(path: Path) -> ParsedDocument:
    """Read the entire file as UTF-8. Falls back to latin-1 on encoding errors."""
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        text = path.read_text(encoding="latin-1")
    return ParsedDocument(
        text=text,
        page_count=1,
        file_type="text",
        metadata={"char_count": len(text)},
    )
