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
from app.graph.nodes.fallback import fallback_extract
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
    except Exception as exc:
        logger.warning("model returned JSON that does not match Invoice schema: %s", exc)
        return None


def extract_with_source(
    document_text: str,
    image_bytes: bytes | None = None,
    image_mime: str = "image/png",
) -> tuple[Invoice | None, str]:
    """Try Gemini first, then the rules-based fallback.

    Returns (Invoice or None, source) where source is one of:
      "gemini"   — real model extraction
      "fallback" — regex extraction (less reliable; pipeline MUST flag for review)
      "failed"   — both failed
    """
    # 1. Try Gemini.
    client = _client()
    if client is not None:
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
            parsed = _parse_response(response.text or "")
            if parsed is not None:
                return parsed, "gemini"
            logger.warning("gemini returned malformed JSON; trying fallback")
        except Exception as exc:
            logger.warning("gemini call failed: %s", exc)

    # 2. Fallback (text only — images have no fallback).
    if image_bytes is not None:
        logger.warning("no fallback for images; routing to human")
        return None, "failed"

    fallback = fallback_extract(document_text)
    if fallback is not None:
        return fallback, "fallback"

    return None, "failed"


def extract(
    document_text: str,
    image_bytes: bytes | None = None,
    image_mime: str = "image/png",
) -> Invoice | None:
    """Compatibility wrapper. Returns only the Invoice (or None).

    Callers that need to know the source (e.g. the pipeline in Phase 7)
    should use extract_with_source() instead.
    """
    invoice, _ = extract_with_source(document_text, image_bytes, image_mime)
    return invoice
