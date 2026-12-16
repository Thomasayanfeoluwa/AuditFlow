"""Reader 2 (Second Read): independent blind read with evidence quotes.

Uses Groq's openai/gpt-oss-120b (primary) and Cloudflare Workers AI
@cf/meta/llama-3.3-70b-instruct-fp8-fast (fallback) — a different model family
from Reader 1 (Gemini) to ensure true independence.
"""

from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any

import httpx
from groq import Groq

from app.config import settings
from app.observability.tracing import finalize_generation, record_generation
from app.schemas import EvidenceQuote, Invoice

logger = logging.getLogger("app.second_read")
_groq_cooldown_until: float = 0.0

_PROMPT_PATH = Path(__file__).resolve().parents[2] / "prompts" / "v1" / "second_read.md"
_PROMPT = _PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_VERSION = "v1"
MODEL_ID = settings.second_reader_model

_CURRENCY_SYMBOL_MAP = {
    "$": "USD",
    "us$": "USD",
    "₦": "NGN",
    "ngn": "NGN",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "rs": "INR",
    "rs.": "INR",
    "n$": "NAD",
}


def _safe_int(val: Any) -> int | None:
    if isinstance(val, int) and not isinstance(val, bool):
        return val
    return None


def _normalize_currency(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    mapped = _CURRENCY_SYMBOL_MAP.get(s.lower())
    if mapped:
        return mapped
    if len(s) == 3 and s.isalpha():
        return s.upper()
    return s


def _client() -> Groq | None:
    if not settings.groq_api_key:
        logger.warning("GROQ_API_KEY not set; Groq provider skipped")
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
                val = item.get("value")
                if field == "currency":
                    val = _normalize_currency(val)
                normalized_item = {**item, "value": val}
                quotes[field] = EvidenceQuote(**normalized_item)
                flat_data[field] = val
            except Exception as exc:
                logger.warning("invalid quote format for %s: %s", field, exc)
                flat_data[field] = None
        else:
            flat_data[field] = None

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
    global _groq_cooldown_until
    if time.monotonic() < _groq_cooldown_until:
        return None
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
            msg = str(exc)
            if "tokens per day" in msg.lower() or "rate_limit_exceeded" in msg.lower():
                _groq_cooldown_until = time.monotonic() + 3600.0
                logger.warning("Groq (%s) daily quota reached; pausing Groq for 1h.", model)
            else:
                logger.warning("Groq (%s) failed: %s", model, exc)
            return None


def _call_cloudflare(document_text: str) -> str | None:
    if not settings.cf_account_id or not settings.cf_api_token:
        return None
    with record_generation(
        name="reader2.cloudflare",
        model=settings.cf_model,
        input_data={"text_preview": (document_text or "")[:1500]},
        model_parameters={"temperature": 0.0, "max_tokens": 2048},
        metadata={"provider": "cloudflare", "prompt_version": PROMPT_VERSION},
    ) as gen:
        try:
            url = (
                f"https://api.cloudflare.com/client/v4/accounts/"
                f"{settings.cf_account_id}/ai/v1/chat/completions"
            )
            headers = {
                "Authorization": f"Bearer {settings.cf_api_token}",
                "Content-Type": "application/json",
            }
            payload = {
                "model": settings.cf_model,
                "messages": [
                    {"role": "system", "content": _PROMPT},
                    {"role": "user", "content": f"Document text:\n\n{document_text}"},
                ],
                "temperature": 0.0,
                "max_tokens": 2048,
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
            logger.warning("Cloudflare fallback failed: %s", exc)
            return None


def second_read(document_text: str) -> tuple[Invoice | None, dict[str, EvidenceQuote], str]:
    """Run Reader 2 with Groq primary and Cloudflare Workers AI fallback:
    1. Groq primary (openai/gpt-oss-120b)
    2. Cloudflare Workers AI fallback (@cf/meta/llama-3.3-70b-instruct-fp8-fast)
    """
    primary = (settings.second_reader_provider or "groq").strip().lower()
    groq_attempt = ("groq:120b", lambda: _call_groq(document_text, model=settings.second_reader_model))
    cf_attempt = ("cloudflare:70b", lambda: _call_cloudflare(document_text))
    attempts = [cf_attempt, groq_attempt] if primary == "cloudflare" else [groq_attempt, cf_attempt]

    for model_label, call in attempts:
        raw_json = call()
        if not raw_json:
            continue
        invoice, quotes = _parse_response(raw_json)
        if invoice is not None:
            return invoice, quotes, model_label

    logger.error("All Reader 2 providers failed. Routing document to human.")
    return None, {}, "all_failed"
