"""Reader 1 (Gemini extractor): read a document, fill the Invoice form.

Returns an Invoice on success, or None on any failure (timeout, rate limit,
malformed JSON, missing key). The pipeline treats None as "route to human" —
never as "auto-approve". This satisfies the README rule:
'any model failure routes the document to a human, never to auto-approval'.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from app.config import settings
from app.schemas import Invoice

logger = logging.getLogger("app.extract")

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "v1" / "extract.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"
MODEL_ID = settings.gemini_model


def _client() -> genai.Client | None:
    if not settings.gemini_api_key:
        logger.warning("GEMINI_API_KEY not set; extractor will return None")
        return None
    return genai.Client(api_key=settings.gemini_api_key)


def _parse_response(text: str) -> Invoice | None:
    """Parse the model's JSON output into an Invoice. Return None on failure."""
    text = (text or "").strip()
    if text.startswith("```"):
        # Strip accidental markdown fences if the model added them anyway.
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()
    try:
        data: Any = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("model returned non-JSON output")
        return None
    try:
        return Invoice(**data)
    except Exception as exc:  # noqa: BLE001 — any schema mismatch means bad output
        logger.warning("model returned JSON that does not match Invoice schema: %s", exc)
        return None


def extract(
    document_text: str,
    image_bytes: bytes | None = None,
    image_mime: str = "image/png",
) -> Invoice | None:
    """Call Gemini once. Return Invoice or None.

    `document_text` is used for PDFs, DOCX, XLSX, TXT.
    `image_bytes` is used for photos and scanned pages; if provided, the
    text is still passed as context but the image is the primary input.
    """
    client = _client()
    if client is None:
        return None

    contents: list[Any] = [_PROMPT]
    if image_bytes is not None:
        contents.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime))
    if document_text:
        contents.append(f"Extracted text:\n\n{document_text}")

    try:
        response = client.models.generate_content(
            model=MODEL_ID,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
    except Exception as exc:  # noqa: BLE001 — any model-call failure routes to human
        logger.warning("Gemini call failed: %s", exc)
        return None

    return _parse_response(response.text or "")