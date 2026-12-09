"""Reader 2 (Second Read): independent blind read with evidence quotes.

Uses a DIFFERENT model family (Groq's openai/gpt-oss-120b) from Reader 1 (Gemini)
to ensure true independence, per the README's core requirement.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import httpx
from groq import Groq

from app.config import settings
from app.observability.tracing import finalize_generation, record_generation
from app.schemas import EvidenceQuote, Invoice

logger = logging.getLogger("app.second_read")

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "v1" / "second_read.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"
MODEL_ID = settings.second_reader_model


def _safe_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


def _client() -> Groq | None:
    if not settings.groq_api_key:
        logger.warning("GROQ_API_KEY not set; Reader 2 will return None")
        return None
    return Groq(api_key=settings.groq_api_key)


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

    # Fix 1 made EvidenceQuote accept quote=None, so this try/except no longer
    # drops values when the quote is missing. Value is preserved for comparison.
    for field in (
        "vendor",
        "invoice_number",
        "invoice_date",
        "currency",
        "subtotal",
        "tax",
        "total",
    ):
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

    # Robust line-item unwrapping (handles all shapes)
    def _unwrap(v: Any) -> Any:
        if isinstance(v, dict) and "value" in v:
            return v["value"]
        return v

    line_items_clean: list[dict[str, Any]] = []
    raw_items = data.get("line_items")
    if isinstance(raw_items, list):
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            if isinstance(item.get("value"), dict):
                item = item["value"]
            line_items_clean.append(
                {
                    k: _unwrap(item.get(k))
                    for k in ("description", "quantity", "unit_price", "amount")
                }
            )
    flat_data["line_items"] = line_items_clean

    try:
        invoice = Invoice(**flat_data)
    except Exception as exc:
        logger.warning("second_read values did not fit Invoice schema: %s", exc)
        invoice = None

    return invoice, quotes


def _call_groq(document_text: str, model: str) -> str | None:
    client = _client()
    if not client:
        return None
    with record_generation(
        name="reader2.groq",
        model=model,
        input_data={"text_preview": (document_text or "")[:1500]},
        model_parameters={"temperature": 0.0, "response_format": "json_object"},
        metadata={"provider": "groq", "prompt_version": PROMPT_VERSION},
    ) as gen:
        try:
            resp = client.chat.completions.create(
                model=model,
                messages=[
                    {"role": "system", "content": _PROMPT},
                    {"role": "user", "content": f"Document text:\n\n{document_text}"},
                ],
                temperature=0.0,
                response_format={"type": "json_object"},
            )
            content = resp.choices[0].message.content or ""
            usage = getattr(resp, "usage", None)
            finalize_generation(
                gen,
                output=content[:1500],
                input_tokens=_safe_int(getattr(usage, "prompt_tokens", None)),
                output_tokens=_safe_int(getattr(usage, "completion_tokens", None)),
                total_tokens=_safe_int(getattr(usage, "total_tokens", None)),
            )
            return content
        except Exception as exc:
            finalize_generation(gen, output=None, level="ERROR", status_message=str(exc))
            logger.warning("Groq (%s) failed: %s", model, exc)
            return None


def _call_nvidia(document_text: str) -> str | None:
    if not settings.nvidia_nim_api_key:
        return None
    with record_generation(
        name="reader2.nvidia",
        model=settings.nvidia_nim_model,
        input_data={"text_preview": (document_text or "")[:1500]},
        model_parameters={"temperature": 0.0, "response_format": "json_object"},
        metadata={"provider": "nvidia", "prompt_version": PROMPT_VERSION},
    ) as gen:
        try:
            url = f"{settings.nvidia_nim_base_url.rstrip('/')}/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.nvidia_nim_api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": settings.nvidia_nim_model,
                "messages": [
                    {"role": "system", "content": _PROMPT},
                    {"role": "user", "content": f"Document text:\n\n{document_text}"},
                ],
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
            with httpx.Client(timeout=90.0) as http_client:
                r = http_client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                body = r.json()
                content = body["choices"][0]["message"]["content"]
                usage = body.get("usage") or {}
                finalize_generation(
                    gen,
                    output=(content or "")[:1500],
                    input_tokens=_safe_int(usage.get("prompt_tokens")),
                    output_tokens=_safe_int(usage.get("completion_tokens")),
                    total_tokens=_safe_int(usage.get("total_tokens")),
                )
                return content
        except Exception as exc:
            finalize_generation(gen, output=None, level="ERROR", status_message=str(exc))
            logger.warning("NVIDIA NIM fallback failed: %s", exc)
            return None


def _call_openrouter(document_text: str) -> str | None:
    if not settings.openrouter_api_key:
        return None
    with record_generation(
        name="reader2.openrouter",
        model=settings.openrouter_model,
        input_data={"text_preview": (document_text or "")[:1500]},
        model_parameters={"temperature": 0.0, "response_format": "json_object"},
        metadata={"provider": "openrouter", "prompt_version": PROMPT_VERSION},
    ) as gen:
        try:
            url = f"{settings.openrouter_base_url.rstrip('/')}/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.openrouter_api_key}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": settings.openrouter_model,
                "messages": [
                    {"role": "system", "content": _PROMPT},
                    {"role": "user", "content": f"Document text:\n\n{document_text}"},
                ],
                "temperature": 0.0,
                "response_format": {"type": "json_object"},
            }
            with httpx.Client(timeout=30.0) as http_client:
                r = http_client.post(url, headers=headers, json=payload)
                r.raise_for_status()
                body = r.json()
                content = body["choices"][0]["message"]["content"]
                usage = body.get("usage") or {}
                finalize_generation(
                    gen,
                    output=(content or "")[:1500],
                    input_tokens=_safe_int(usage.get("prompt_tokens")),
                    output_tokens=_safe_int(usage.get("completion_tokens")),
                    total_tokens=_safe_int(usage.get("total_tokens")),
                )
                return content
        except Exception as exc:
            finalize_generation(gen, output=None, level="ERROR", status_message=str(exc))
            logger.warning("OpenRouter fallback failed: %s", exc)
            return None


def second_read(document_text: str) -> tuple[Invoice | None, dict[str, EvidenceQuote], str]:
    """Run Reader 2 with resilient multi-provider fallback cascade:
    1. Groq primary (gpt-oss-120b)
    2. Groq fallback (gpt-oss-20b)
    3. NVIDIA NIM fallback (nemotron-3.5-lightning)
    4. OpenRouter fallback
    """
    attempts = [
        ("groq:120b", lambda: _call_groq(document_text, model=settings.second_reader_model)),
        ("groq:20b", lambda: _call_groq(document_text, model=settings.second_reader_fallback_model)),
        ("nvidia", lambda: _call_nvidia(document_text)),
        ("openrouter", lambda: _call_openrouter(document_text)),
    ]

    for model_label, call in attempts:
        raw_json = call()
        if not raw_json:
            continue
        invoice, quotes = _parse_response(raw_json)
        if invoice is not None:
            return invoice, quotes, model_label

    logger.error("All Reader 2 providers failed. Routing document to human.")
    return None, {}, "all_failed"
