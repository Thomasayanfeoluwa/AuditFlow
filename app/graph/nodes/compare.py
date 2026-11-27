"""Compare Reader 1 and Reader 2. Plain code, no AI.

1. Verify every quote Reader 2 provided exists in the document text.
2. Compare both readers' values field by field.
3. Emit R14 flags for any mismatch or unverifiable quote.
"""

from __future__ import annotations

from decimal import Decimal

from app.schemas import (
    EvidenceQuote,
    Flag,
    FlagSeverity,
    Invoice,
)

MONEY_TOLERANCE = Decimal("0.01")


def _norm_str(s: str | None) -> str:
    """Normalise a string for comparison: lowercase, no leading/trailing space."""
    return (s or "").strip().lower()


def _money_eq(a: Decimal | None, b: Decimal | None) -> bool:
    """Two amounts are equal if both are None, or both are within tolerance."""
    if a is None or b is None:
        return a == b
    return abs(a - b) <= MONEY_TOLERANCE


def verify_quotes(
    quotes: dict[str, EvidenceQuote],
    document_text: str,
) -> list[Flag]:
    """Check that every quote exists in the document text."""
    flags: list[Flag] = []
    for field, quote_obj in quotes.items():
        if not quote_obj.quote:
            continue
        if quote_obj.quote not in document_text:
            flags.append(Flag(
                rule_id="R14",
                field=field,
                severity=FlagSeverity.hard,
                message=f"Reader 2's quote for '{field}' not found in document",
                quote=quote_obj.quote,
                quote_verified=False,
            ))
    return flags


def compare_fields(r1: Invoice, r2: Invoice) -> list[Flag]:
    """Compare the two readers' values field by field. Emit R14 per mismatch."""
    flags: list[Flag] = []

    # 1. Strings (vendor, invoice_number, currency)
    for field in ("vendor", "invoice_number", "currency"):
        v1 = getattr(r1, field)
        v2 = getattr(r2, field)
        if _norm_str(v1) != _norm_str(v2):
            flags.append(Flag(
                rule_id="R14",
                field=field,
                severity=FlagSeverity.hard,
                message=f"Readers disagree on {field}: '{v1}' vs '{v2}'",
                reader1_value=str(v1),
                reader2_value=str(v2),
            ))

    # 2. Dates (invoice_date)
    if r1.invoice_date != r2.invoice_date:
        flags.append(Flag(
            rule_id="R14",
            field="invoice_date",
            severity=FlagSeverity.hard,
            message=f"Readers disagree on invoice_date: '{r1.invoice_date}' vs '{r2.invoice_date}'",
            reader1_value=str(r1.invoice_date),
            reader2_value=str(r2.invoice_date),
        ))

    # 3. Money (subtotal, tax, total)
    for field in ("subtotal", "tax", "total"):
        v1 = getattr(r1, field)
        v2 = getattr(r2, field)
        if not _money_eq(v1, v2):
            flags.append(Flag(
                rule_id="R14",
                field=field,
                severity=FlagSeverity.hard,
                message=f"Readers disagree on {field}: '{v1}' vs '{v2}'",
                reader1_value=str(v1),
                reader2_value=str(v2),
            ))

    return flags


def compare_readers(
    r1: Invoice,
    r2: Invoice,
    quotes: dict[str, EvidenceQuote],
    document_text: str,
) -> list[Flag]:
    """Run all comparisons and return a combined list of R14 flags."""
    flags = []
    flags.extend(verify_quotes(quotes, document_text))
    flags.extend(compare_fields(r1, r2))
    return flags
