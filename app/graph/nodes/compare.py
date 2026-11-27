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
    """Check that every quote exists in the document text.

    Field with a value but no quote is *unverifiable* and gets R14.
    A field with no value is skipped (R14 fires via compare_fields if R1 had a value).
    """
    flags: list[Flag] = []
    for field, quote_obj in quotes.items():
        # No value from Reader 2 — nothing to verify here. compare_fields handles mismatch.
        if quote_obj.value is None:
            continue
        # Value present but no quote — unverifiable per README.
        if not quote_obj.quote:
            flags.append(Flag(
                rule_id="R14",
                field=field,
                severity=FlagSeverity.hard,
                message=f"Reader 2 provided '{field}' without an evidence quote",
                reader2_value=str(quote_obj.value),
                quote=None,
                quote_verified=False,
            ))
            continue
        # Quote present — verify it appears in the document text.
        if quote_obj.quote not in document_text:
            flags.append(Flag(
                rule_id="R14",
                field=field,
                severity=FlagSeverity.hard,
                message=f"Reader 2's quote for '{field}' not found in document",
                reader2_value=str(quote_obj.value),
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
    r2: Invoice | None,
    quotes: dict[str, EvidenceQuote],
    document_text: str,
) -> list[Flag]:
    """Run all comparisons and return a combined list of R14 flags.

    Safe default: if Reader 2 is unavailable, this is
    NOT 'no disagreement' — it is missing evidence. Fire one hard R14 so the
    document goes to a human. Never let a failed second read auto-approve.

    Two shapes of 'Reader 2 unavailable':
    - r2 is None       (second_read returned None, {})
    - r2 is an Invoice with all seven fields None (caller did inv2 = Invoice())
    Both are treated the same way.
    """
    flags = []

    # Case 1: Reader 2 completely failed
    if r2 is None:
        flags.append(Flag(
            rule_id="R14",
            field=None,
            severity=FlagSeverity.hard,
            message="Reader 2 unavailable — second blind read did not complete; cannot verify independent agreement",
        ))
        return flags

    # Case 2: Reader 2 returned an empty Invoice (all fields None)
    r2_fields = ("vendor", "invoice_number", "invoice_date", "currency",
                 "subtotal", "tax", "total")
    if all(getattr(r2, f, None) is None for f in r2_fields):
        flags.append(Flag(
            rule_id="R14",
            field=None,
            severity=FlagSeverity.hard,
            message="Reader 2 returned an empty extraction — no independent verification possible",
        ))
        return flags

    # Case 3: Normal comparison
    flags.extend(verify_quotes(quotes, document_text))
    flags.extend(compare_fields(r1, r2))
    return flags
