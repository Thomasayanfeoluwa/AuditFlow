"""Rules-based fallback extractor. Runs only when Gemini is unavailable.

Regex reads a few obvious fields. It is not as capable as Gemini. Its output
is ALWAYS routed to human review by the pipeline (Phase 7) because regex
cannot understand invoice semantics.

Reads text only. Images have no fallback — they go straight to human review.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from decimal import Decimal

from app.schemas import Invoice

logger = logging.getLogger("app.fallback")

# Label patterns. Each tuple is (regex, field name).
# Patterns look for "Label: value" on the same line, case-insensitive.
_INVOICE_NUMBER_RE = re.compile(
    r"(?:invoice\s*(?:number|no\.?|#)|inv\s*(?:number|no\.?|#))\s*[:\-]?\s*([A-Z0-9][A-Z0-9\-/]+)",
    re.IGNORECASE,
)
_INVOICE_DATE_RE = re.compile(
    r"(?:invoice\s*date|date\s*issued|issued)\s*[:\-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
    re.IGNORECASE,
)
_CURRENCY_RE = re.compile(
    r"(?:currency|ccy)\s*[:\-]?\s*([A-Z]{3})\b",
    re.IGNORECASE,
)
_SUBTOTAL_RE = re.compile(
    r"(?:sub\s*total|subtotal|net\s*amount)\s*[:\-]?\s*([-\d.,]+)",
    re.IGNORECASE,
)
_TAX_RE = re.compile(
    r"(?:tax|vat|gst|sales\s*tax)\s*[:\-]?\s*([-\d.,]+)",
    re.IGNORECASE,
)
_TOTAL_RE = re.compile(
    r"\b(?:grand\s*total|total\s*due|total)\b\s*[:\-]?\s*([-\d.,]+)",
    re.IGNORECASE,
)
_VENDOR_RE = re.compile(
    r"(?:vendor|supplier|from|seller|company)\s*[:\-]\s*"
    r"([^\n]+?)(?=\s+(?:invoice|total|date|number|tax|subtotal|grand|amount|currency)\b|\n|$)",
    re.IGNORECASE,
)


def _parse_number(raw: str) -> Decimal | None:
    """Parse a number from text, handling both '1,234.56' and '1.234,56'."""
    if not raw:
        return None
    s = raw.strip()
    # Remove anything that is not a digit, comma, dot, or minus
    s = re.sub(r"[^\d.,\-]", "", s)
    if not s:
        return None
    # European: comma is the decimal, dot is the thousands separator.
    # Heuristic: if there is a comma and it appears AFTER the last dot,
    # it is European.
    if "," in s and (s.rfind(",") > s.rfind(".")):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")
    try:
        return Decimal(s)
    except Exception:
        return None


def _parse_date(raw: str) -> date | None:
    """Parse ISO or slashed dates. Returns None on ambiguity or failure."""
    raw = raw.strip()
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", raw):
            return date.fromisoformat(raw)
        m = re.fullmatch(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", raw)
        if m:
            a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
            if y < 100:
                y += 2000
            # If day and month are both <= 12 and different, it is ambiguous.
            # Return None — R11 will flag it downstream.
            if a <= 12 and b <= 12 and a != b:
                logger.warning("fallback saw ambiguous date %s", raw)
                return None
            # Assume DD/MM/YYYY (common outside the US)
            return date(y, b, a)
    except Exception:
        pass
    return None


def _find_vendor(text: str) -> str | None:
    """Look for a 'Vendor:' style prefix. Else fall back to the first non-heading line."""
    m = _VENDOR_RE.search(text)
    if m:
        v = m.group(1).strip().rstrip(".,;:").strip()
        if v:
            return v[:256]
    # Best effort: first non-empty line that is not obviously a heading.
    skip = {"invoice", "tax invoice", "receipt", "bill to", "ship to", "sold to"}
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line.lower() in skip:
            continue
        if re.match(r"^(page|invoice\s*(number|no|date|#))", line, re.IGNORECASE):
            continue
        return line[:256]
    return None


def fallback_extract(text: str) -> Invoice | None:
    """Rules-based extractor. Returns Invoice with whatever it found, or None."""
    if not text or not text.strip():
        return None

    invoice_number = None
    m = _INVOICE_NUMBER_RE.search(text)
    if m:
        invoice_number = m.group(1).strip()[:128]

    invoice_date = None
    m = _INVOICE_DATE_RE.search(text)
    if m:
        invoice_date = _parse_date(m.group(1))

    currency = None
    m = _CURRENCY_RE.search(text)
    if m:
        currency = m.group(1).upper()

    subtotal = None
    m = _SUBTOTAL_RE.search(text)
    if m:
        subtotal = _parse_number(m.group(1))

    tax = None
    m = _TAX_RE.search(text)
    if m:
        tax = _parse_number(m.group(1))

    total = None
    m = _TOTAL_RE.search(text)
    if m:
        total = _parse_number(m.group(1))

    vendor = _find_vendor(text)

    # If we found nothing meaningful, return None so the pipeline routes to human.
    if all(v is None for v in (vendor, invoice_number, invoice_date, currency, subtotal, tax, total)):
        return None

    logger.warning(
        "fallback extracted partial data: vendor=%s number=%s total=%s",
        vendor, invoice_number, total,
    )

    return Invoice(
        vendor=vendor,
        invoice_number=invoice_number,
        invoice_date=invoice_date,
        currency=currency,
        subtotal=subtotal,
        tax=tax,
        total=total,
        line_items=[],  # regex cannot reliably find line items
    )
