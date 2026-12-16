"""R1-R15: plain-code safety checks. No AI anywhere in this file."""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from decimal import Decimal

import pycountry

from app.schemas import (
    Flag,
    FlagSeverity,
    InvoiceField,
    ValidationContext,
    ValidationResult,
)

R12_MIN_TEXT_CHARS = 30

_DATE_PATTERN = re.compile(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})\b")


# ---------- helpers ----------

def _is_iso_currency(code: str | None) -> bool:
    if not code:
        return False
    try:
        return pycountry.currencies.get(alpha_3=code.upper()) is not None
    except (KeyError, LookupError):
        return False


def _money_eq(a, b, tol) -> bool:
    if a is None or b is None:
        return False
    return abs(a - b) <= tol


def _norm_str(s: str | None) -> str:
    return (s or "").strip().lower()


def _norm_ws(s: str | None) -> str:
    return " ".join((s or "").split())


def _ambiguous_dates(text: str) -> list[str]:
    found = []
    for m in _DATE_PATTERN.finditer(text):
        a, b, _ = m.groups()
        try:
            a_i, b_i = int(a), int(b)
        except ValueError:
            continue
        if 1 <= a_i <= 12 and 1 <= b_i <= 12 and a_i != b_i:
            found.append(m.group(0))
    return found


# ---------- R1: required fields present ----------

def check_r1(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    required = [
        ("vendor", r1.vendor),
        ("invoice_number", r1.invoice_number),
        ("invoice_date", r1.invoice_date),
        ("currency", r1.currency),
        ("total", r1.total),
    ]
    missing = [
        name for name, val in required
        if val is None or (isinstance(val, str) and not val.strip())
    ]
    if missing:
        return [Flag(
            rule_id="R1",
            severity=FlagSeverity.hard,
            message=f"Missing required field(s): {', '.join(missing)}",
            extra={"missing": missing},
        )]
    return []


# ---------- R2: date valid, not too future, not too old ----------

def check_r2(ctx: ValidationContext) -> list[Flag]:
    d = ctx.reader1.invoice_date
    if d is None:
        return []
    cfg = ctx.config
    today = date.today()
    if d > today + timedelta(days=cfg.date_not_future_days):
        return [Flag(rule_id="R2", field="invoice_date", severity=FlagSeverity.hard,
                     message=f"Date {d} is too far in the future")]
    if d < today - timedelta(days=cfg.date_not_older_days):
        return [Flag(rule_id="R2", field="invoice_date", severity=FlagSeverity.hard,
                     message=f"Date {d} is older than {cfg.date_not_older_days} days")]
    return []


# ---------- R3: negative total = possible credit note ----------

def check_r3(ctx: ValidationContext) -> list[Flag]:
    t = ctx.reader1.total
    if t is not None and t < 0:
        return [Flag(rule_id="R3", field="total", severity=FlagSeverity.soft,
                     message=f"Negative total {t} — possible credit note")]
    return []


# ---------- R4: subtotal + tax = total ----------

def check_r4(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if r1.subtotal is None or r1.tax is None or r1.total is None:
        return []
    expected = r1.subtotal + r1.tax
    if not _money_eq(expected, r1.total, ctx.config.money_tolerance):
        return [Flag(
            rule_id="R4", field="total", severity=FlagSeverity.hard,
            message=f"subtotal({r1.subtotal}) + tax({r1.tax}) = {expected} != total({r1.total})",
            extra={"expected": str(expected), "actual": str(r1.total)},
        )]
    return []


# ---------- R5: valid ISO 4217 currency ----------

def check_r5(ctx: ValidationContext) -> list[Flag]:
    c = ctx.reader1.currency
    if c is None:
        return []
    if not _is_iso_currency(c):
        return [Flag(rule_id="R5", field="currency", severity=FlagSeverity.hard,
                     message=f"Currency '{c}' is not a valid ISO 4217 code")]
    return []


# ---------- R6: tax rate in plausible range ----------

def check_r6(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if r1.subtotal is None or r1.tax is None or r1.subtotal == 0:
        return []
    rate = r1.tax / r1.subtotal
    cfg = ctx.config
    if rate < cfg.tax_rate_min or rate > cfg.tax_rate_max:
        return [Flag(rule_id="R6", field="tax", severity=FlagSeverity.soft,
                     message=f"Tax rate {rate:.4f} outside [{cfg.tax_rate_min}, {cfg.tax_rate_max}]",
                     extra={"rate": str(rate)})]
    return []


# ---------- R7: duplicate (same vendor + invoice_number) ----------

def check_r7(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if not r1.vendor or not r1.invoice_number:
        return []
    v = _norm_str(r1.vendor)
    n = _norm_str(r1.invoice_number)
    for ex in ctx.existing_records:
        if _norm_str(ex.vendor) == v and _norm_str(ex.invoice_number) == n:
            return [Flag(rule_id="R7", severity=FlagSeverity.hard,
                         message=f"Duplicate of existing record {ex.record_id}",
                         extra={"existing_record_id": ex.record_id})]
    return []


# ---------- R8: near-duplicate (same vendor, same total, nearby date) ----------

def check_r8(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if not r1.vendor or r1.total is None or r1.invoice_date is None:
        return []
    v = _norm_str(r1.vendor)
    window = ctx.config.near_duplicate_window_days
    for ex in ctx.existing_records:
        if _norm_str(ex.vendor) != v:
            continue
        if ex.invoice_date is None or ex.total is None:
            continue
        if not _money_eq(ex.total, r1.total, ctx.config.money_tolerance):
            continue
        delta = abs((ex.invoice_date - r1.invoice_date).days)
        same_number = _norm_str(ex.invoice_number) == _norm_str(r1.invoice_number)
        if delta <= window and not same_number:
            return [Flag(rule_id="R8", severity=FlagSeverity.soft,
                         message=f"Near-duplicate of {ex.record_id}: same vendor, same total, {delta} day(s) apart",
                         extra={"existing_record_id": ex.record_id, "days_apart": delta})]
    return []


# ---------- R9: new vendor (never seen) ----------

def check_r9(ctx: ValidationContext) -> list[Flag]:
    if not ctx.reader1.vendor:
        return []
    if not ctx.vendor_history:
        return [Flag(rule_id="R9", severity=FlagSeverity.soft,
                     message=f"Vendor '{ctx.reader1.vendor}' has never been seen before")]
    return []


# ---------- R10: amount unusual for this vendor ----------

def check_r10(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if r1.total is None or not ctx.vendor_history:
        return []
    if len(ctx.vendor_history) < ctx.config.unusual_amount_min_history:
        return []
    same_currency = [h.total for h in ctx.vendor_history if h.currency == r1.currency]
    if len(same_currency) < ctx.config.unusual_amount_min_history:
        return []
    mean = sum(same_currency) / len(same_currency)
    var = sum((x - mean) ** 2 for x in same_currency) / len(same_currency)
    std = Decimal(str(math.sqrt(float(var))))
    if std == 0:
        return []
    z = abs(r1.total - mean) / std
    if z > ctx.config.unusual_amount_sigma:
        return [Flag(rule_id="R10", field="total", severity=FlagSeverity.soft,
                     message=f"Total {r1.total} is {z:.2f} sigma from vendor mean {mean:.2f}",
                     extra={"z_score": str(z), "mean": str(mean), "std": str(std)})]
    return []


# ---------- R11: ambiguous date in document text ----------

def check_r11(ctx: ValidationContext) -> list[Flag]:
    if not ctx.document_text:
        return []
    hits = _ambiguous_dates(ctx.document_text)
    if not hits:
        return []
    return [Flag(rule_id="R11", field="invoice_date", severity=FlagSeverity.hard,
                 message=f"Ambiguous date(s) in document: {', '.join(hits[:3])}",
                 extra={"ambiguous": hits})]


# ---------- R12: unreadable / too little text ----------

def check_r12(ctx: ValidationContext) -> list[Flag]:
    flags = []
    if not ctx.file_readable:
        flags.append(Flag(rule_id="R12", severity=FlagSeverity.hard,
                          message="File could not be read"))
    text_len = len(ctx.document_text.strip())
    if text_len < R12_MIN_TEXT_CHARS:
        flags.append(Flag(rule_id="R12", severity=FlagSeverity.hard,
                          message=f"Too little text extracted ({text_len} chars, need >= {R12_MIN_TEXT_CHARS})"))
    return flags


# ---------- R13: line item amounts sum to subtotal ----------

def check_r13(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if not r1.line_items or r1.subtotal is None:
        return []
    amounts = [li.amount for li in r1.line_items]
    if any(a is None for a in amounts):
        return []
    total = sum(amounts)
    if not _money_eq(total, r1.subtotal, ctx.config.line_item_tolerance):
        return [Flag(rule_id="R13", field="subtotal", severity=FlagSeverity.hard,
                     message=f"Line item amounts sum to {total} != subtotal {r1.subtotal}",
                     extra={"sum": str(total), "subtotal": str(r1.subtotal)})]
    return []


# ---------- R14: readers disagree, or quote not found ----------

def check_r14(ctx: ValidationContext) -> list[Flag]:
    if ctx.reader2 is None:
        return []
    flags = []
    r1, r2 = ctx.reader1, ctx.reader2
    tol = ctx.config.money_tolerance

    for field in InvoiceField:
        name = field.value
        v1 = getattr(r1, name)
        v2 = getattr(r2, name)
        if v1 is None or v2 is None:
            continue
        if field in (InvoiceField.subtotal, InvoiceField.tax, InvoiceField.total):
            match = _money_eq(v1, v2, tol)
        elif field == InvoiceField.invoice_date:
            match = v1 == v2
        else:
            match = _norm_str(str(v1)) == _norm_str(str(v2))
        if not match:
            flags.append(Flag(
                rule_id="R14", field=name, severity=FlagSeverity.hard,
                message=f"Readers disagree on {name}: {v1} vs {v2}",
                reader1_value=str(v1), reader2_value=str(v2),
            ))

    if ctx.reader2_quotes and ctx.document_text:
        norm_doc = _norm_ws(ctx.document_text)
        for name, q in ctx.reader2_quotes.items():
            if (
                q.quote
                and q.quote not in ctx.document_text
                and _norm_ws(q.quote) not in norm_doc
            ):
                flags.append(Flag(
                    rule_id="R14", field=name, severity=FlagSeverity.hard,
                    message=f"Reader 2 quote for {name} not found in document",
                    quote=q.quote, quote_verified=False,
                ))
    return flags


# ---------- R15: qty * unit_price = amount per line ----------

def check_r15(ctx: ValidationContext) -> list[Flag]:
    r1 = ctx.reader1
    if not r1.line_items:
        return []
    tol = ctx.config.line_item_tolerance
    flags = []
    for idx, li in enumerate(r1.line_items):
        if li.quantity is None or li.unit_price is None or li.amount is None:
            continue
        expected = li.quantity * li.unit_price
        match = _money_eq(expected, li.amount, tol) or (
            li.amount < 0 and _money_eq(expected, -li.amount, tol)
        )
        if not match:
            flags.append(Flag(
                rule_id="R15", field="line_items", severity=FlagSeverity.hard,
                message=f"Line {idx + 1}: qty({li.quantity}) * unit_price({li.unit_price}) = {expected} != amount({li.amount})",
                extra={"line_index": idx},
            ))
    return flags


# ---------- registry + main entry ----------

ALL_RULES = [
    check_r1, check_r2, check_r3, check_r4, check_r5,
    check_r6, check_r7, check_r8, check_r9, check_r10,
    check_r11, check_r12, check_r13, check_r14, check_r15,
]


def validate(ctx: ValidationContext) -> ValidationResult:
    """Run every rule. Aggregate flags. Never raises."""
    result = ValidationResult()
    for rule in ALL_RULES:
        for flag in rule(ctx):
            result.add(flag)
    return result
