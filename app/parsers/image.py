"""Image parser: extract text from photos and scanned documents using OCR.

Tesseract reads pixels and outputs the characters it recognises. It is
deterministic (same image -> same output) and does not use AI. OCR errors
are expected; rule R12 (unreadable) and Reader 2 (Phase 6) catch them.

"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytesseract
from PIL import Image, ImageOps, UnidentifiedImageError

from app.parsers.router import ParsedDocument

# Default install location on Windows (UB-Mannheim installer).
_WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def _configure_tesseract() -> None:
    """Point pytesseract at the Tesseract binary if it is not on PATH.

    Priority: env var TESSERACT_CMD > PATH > default Windows location.
    Runs once per process; repeated calls are cheap.
    """
    if os.environ.get("TESSERACT_CMD"):
        pytesseract.pytesseract.tesseract_cmd = os.environ["TESSERACT_CMD"]
        return
    if shutil.which("tesseract"):
        return
    if _WINDOWS_DEFAULT.exists():
        pytesseract.pytesseract.tesseract_cmd = str(_WINDOWS_DEFAULT)


def parse(path: Path) -> ParsedDocument:
    """Run OCR on an image file and return the extracted text."""
    _configure_tesseract()

    try:
        with Image.open(path) as img:
            # Convert to grayscale and apply autocontrast to enhance faint text
            gray = img.convert("L")
            enhanced = ImageOps.autocontrast(gray)
            
            # Use PSM 6 (uniform block) to capture headers that default PSM drops
            text = pytesseract.image_to_string(enhanced, config="--psm 6", lang="eng")
            if not text.strip():
                text = pytesseract.image_to_string(enhanced, lang="eng")
    except UnidentifiedImageError as exc:
        raise ValueError(f"Not a readable image: {path.name}") from exc

    text = (text or "").strip()
    return ParsedDocument(
        text=text,
        page_count=1,
        file_type="image",
        metadata={
            "ocr_engine": "tesseract",
            "char_count": len(text),
        },
    )
