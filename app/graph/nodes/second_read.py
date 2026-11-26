"""Reader 2 (Second Read): independent blind read with evidence quotes.

Returns both the extracted Invoice and a dictionary of EvidenceQuotes.
The pipeline checks that every quote actually exists in the document text.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from app.config import settings
from app.schemas import EvidenceQuote, Invoice

logger = logging.getLogger("app.second_read")

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "v1" / "second_read.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"
MODEL_ID = settings.gemini_model


def _client() -> genai.Client | None:
    if not settings.gemini_api_key:
        return None
    return genai.Client(api_key=settings.gemini_api_key)


def _parse_response(text: str) -> tuple[Invoice | None, dict[str, EvidenceQuote]]:
    """Parse the model's JSON into an Invoice and a dict of quotes."""
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:].strip()

    try:
        data: dict[str, Any] = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("second_read returned non-JSON output")
        return None, {}

    quotes: dict[str, EvidenceQuote] = {}
    flat_data: dict[str, Any] = {}

    # The 7 main fields
    for field in ("vendor", "invoice_number", "invoice_date", "currency",
                  "subtotal", "tax", "total"):
        item = data.get(field)
        if isinstance(item, dict):
            try:
                quotes[field] = EvidenceQuote(**item)
                flat_data[field] = item.get("value")
            except Exception as exc:
                logger.warning("invalid quote format for %s: %s", field, exc)
                flat_data[field] = None
        else:
            flat_data[field] = None

    # Line items (optional). Handle three possible shapes from the model:
    #   1. Plain values:        {"description": "...", "quantity": 50, ...}
    #   2. Wrapped whole item:  {"value": {...}, "quote": "...", "page_number": 1}
    #   3. Wrapped each field:  {"description": {"value": "...", ...}, ...}
    # We accept all three and normalise to shape 1.
    def _unwrap(v: Any) -> Any:
        """If v is {value: X, quote: ..., page_number: ...}, return X. Else return v."""
        if isinstance(v, dict) and "value" in v:
            return v["value"]
        return v

    line_items_clean: list[dict[str, Any]] = []
    raw_items = data.get("line_items")
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            # Shape 2: unwrap the whole item first.
            if isinstance(item.get("value"), dict):
                item = item["value"]
            line_items_clean.append({
                k: _unwrap(item.get(k))
                for k in ("description", "quantity", "unit_price", "amount")
            })
    flat_data["line_items"] = line_items_clean

    try:
        invoice = Invoice(**flat_data)
    except Exception as exc:
        logger.warning("second_read values did not fit Invoice schema: %s", exc)
        invoice = None

    return invoice, quotes


def second_read(document_text: str) -> tuple[Invoice | None, dict[str, EvidenceQuote]]:
    """Run Reader 2 on the extracted text. Returns (Invoice, quotes).

    Reader 2 NEVER sees Reader 1's output. It only sees the raw document text.
    """
    client = _client()
    if client is None:
        return None, {}

    contents: list[Any] = [_PROMPT, f"Document text:\n\n{document_text}"]

    try:
        response = client.models.generate_content(
            model=MODEL_ID,
            contents=contents,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
    except Exception as exc:
        logger.warning("second_read gemini call failed: %s", exc)
        return None, {}

    return _parse_response(response.text or "")
