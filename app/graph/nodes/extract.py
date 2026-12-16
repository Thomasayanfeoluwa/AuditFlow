"""Reader 1 (Gemini extractor): read a document, fill the Invoice form.

Returns an Invoice on success, or None on any failure (timeout, rate limit,
malformed JSON, missing key). The pipeline treats None as "route to human" —
never as "auto-approve". This satisfies the rule:
'any model failure routes the document to a human, never to auto-approval'.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types

from app.config import settings
from app.graph.nodes.fallback import fallback_extract
from app.observability.tracing import finalize_generation, record_generation
from app.schemas import Invoice

logger = logging.getLogger("app.extract")

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "v1" / "extract.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"
MODEL_ID = settings.gemini_model

_EST_INPUT_USD_PER_1K = 0.0001
_EST_OUTPUT_USD_PER_1K = 0.0004


def _safe_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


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

        with record_generation(
            name="reader1.gemini",
            model=MODEL_ID,
            input_data={
                "has_image": image_bytes is not None,
                "image_mime": image_mime if image_bytes is not None else None,
                "text_preview": (document_text or "")[:1500],
            },
            model_parameters={"temperature": 0.0, "response_mime_type": "application/json"},
            metadata={"prompt_version": PROMPT_VERSION},
        ) as gen:
            try:
                response = None
                delays = (0.0, 1.0, 2.5, 5.0)
                for attempt, delay in enumerate(delays, start=1):
                    if delay > 0:
                        time.sleep(delay)
                    try:
                        response = client.models.generate_content(
                            model=MODEL_ID,
                            contents=contents,
                            config=types.GenerateContentConfig(
                                response_mime_type="application/json",
                                temperature=0.0,
                            ),
                        )
                        break
                    except Exception as api_exc:
                        err_s = str(api_exc)
                        if attempt < len(delays) and (
                            "503" in err_s or "UNAVAILABLE" in err_s or "429" in err_s
                        ):
                            logger.warning(
                                "gemini transient error (attempt %d/%d): %s",
                                attempt,
                                len(delays),
                                api_exc,
                            )
                            continue
                        raise
                usage = getattr(response, "usage_metadata", None)
                in_tok = _safe_int(getattr(usage, "prompt_token_count", None))
                out_tok = _safe_int(getattr(usage, "candidates_token_count", None))
                tot_tok = _safe_int(getattr(usage, "total_token_count", None))
                cost_usd = None
                if in_tok is not None or out_tok is not None:
                    cost_usd = ((in_tok or 0) / 1000.0) * _EST_INPUT_USD_PER_1K + (
                        (out_tok or 0) / 1000.0
                    ) * _EST_OUTPUT_USD_PER_1K

                raw_text = response.text or ""
                parsed = _parse_response(raw_text)
                if parsed is not None:
                    finalize_generation(
                        gen,
                        output=parsed.model_dump(mode="json"),
                        input_tokens=in_tok,
                        output_tokens=out_tok,
                        total_tokens=tot_tok,
                        cost_usd=cost_usd,
                    )
                    return parsed, "gemini"

                finalize_generation(
                    gen,
                    output=raw_text[:1000],
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    cost_usd=cost_usd,
                    level="WARNING",
                    status_message="Malformed JSON from Gemini; trying fallback",
                )
                logger.warning("gemini returned malformed JSON; trying fallback")
            except Exception as exc:
                finalize_generation(
                    gen,
                    output=None,
                    level="ERROR",
                    status_message=str(exc),
                )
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
