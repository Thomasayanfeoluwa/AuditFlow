"""Phase 3 done-when: every rule R1-R15 has a passing test AND a failing test.

Passing = the rule does NOT fire on a clean invoice.
Failing = the rule DOES fire when its specific condition is met.
"""

from datetime import date, timedelta
from decimal import Decimal

from app.schemas import (
    ExistingRecordSummary,
    FlagSeverity,
    Invoice,
    LineItem,
    ValidationContext,
    VendorHistoryEntry,
)
from app.validation import rules


def clean_invoice() -> Invoice:
    return Invoice(
        vendor="Acme Corp",
        invoice_number="INV-1",
        invoice_date=date.today() - timedelta(days=10),
        currency="USD",
        subtotal=Decimal("100.00"),
        tax=Decimal("15.00"),
        total=Decimal("115.00"),
    )


def clean_context(**overrides) -> ValidationContext:
    base = {
        "reader1": clean_invoice(),
        "document_text": "Invoice Date: 2026-01-01. Total 115.00 USD. Vendor Acme Corp.",
        "reader2": None,
        "vendor_history": [
            VendorHistoryEntry(
                invoice_number=f"OLD-{i}",
                invoice_date=date.today() - timedelta(days=30 * i),
                total=Decimal(str(100 + 5 * (i - 1))),
                currency="USD",
            )
            for i in range(1, 6)
        ],
        "existing_records": [],
    }
    base.update(overrides)
    return ValidationContext(**base)


def has_rule(flags, rule_id):
    return any(f.rule_id == rule_id for f in flags)


# ----- R1: required fields -----

def test_r1_passes_when_all_fields_present():
    assert not has_rule(rules.check_r1(clean_context()), "R1")


def test_r1_fails_when_vendor_missing():
    inv = clean_invoice()
    inv.vendor = None
    flags = rules.check_r1(clean_context(reader1=inv))
    assert has_rule(flags, "R1")
    assert flags[0].severity == FlagSeverity.hard


# ----- R2: date valid -----

def test_r2_passes_when_date_recent():
    assert not has_rule(rules.check_r2(clean_context()), "R2")


def test_r2_fails_when_date_far_future():
    inv = clean_invoice()
    inv.invoice_date = date.today() + timedelta(days=30)
    assert has_rule(rules.check_r2(clean_context(reader1=inv)), "R2")


# ----- R3: negative total -----

def test_r3_passes_when_total_positive():
    assert not has_rule(rules.check_r3(clean_context()), "R3")


def test_r3_fails_when_total_negative():
    inv = clean_invoice()
    inv.subtotal = Decimal("-90.00")
    inv.tax = Decimal("-10.00")
    inv.total = Decimal("-100.00")
    flags = rules.check_r3(clean_context(reader1=inv))
    assert has_rule(flags, "R3")
    assert flags[0].severity == FlagSeverity.soft


# ----- R4: arithmetic -----

def test_r4_passes_when_arithmetic_correct():
    assert not has_rule(rules.check_r4(clean_context()), "R4")


def test_r4_fails_when_arithmetic_broken():
    inv = clean_invoice()
    inv.total = Decimal("999.00")
    assert has_rule(rules.check_r4(clean_context(reader1=inv)), "R4")


# ----- R5: currency -----

def test_r5_passes_when_currency_valid():
    assert not has_rule(rules.check_r5(clean_context()), "R5")


def test_r5_fails_when_currency_fake():
    inv = clean_invoice()
    inv.currency = "XYZ"
    assert has_rule(rules.check_r5(clean_context(reader1=inv)), "R5")


# ----- R6: tax rate range -----

def test_r6_passes_when_tax_rate_normal():
    assert not has_rule(rules.check_r6(clean_context()), "R6")


def test_r6_fails_when_tax_rate_absurd():
    inv = clean_invoice()
    inv.tax = Decimal("80.00")
    inv.total = Decimal("180.00")
    assert has_rule(rules.check_r6(clean_context(reader1=inv)), "R6")


# ----- R7: duplicate -----

def test_r7_passes_when_no_duplicate():
    assert not has_rule(rules.check_r7(clean_context()), "R7")


def test_r7_fails_when_duplicate_exists():
    inv = clean_invoice()
    dup = ExistingRecordSummary(
        record_id="abc",
        vendor=inv.vendor,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        total=inv.total,
        currency=inv.currency,
    )
    ctx = clean_context(reader1=inv, existing_records=[dup])
    assert has_rule(rules.check_r7(ctx), "R7")


# ----- R8: near duplicate -----

def test_r8_passes_when_no_near_duplicate():
    assert not has_rule(rules.check_r8(clean_context()), "R8")


def test_r8_fails_when_near_duplicate_exists():
    inv = clean_invoice()
    near = ExistingRecordSummary(
        record_id="abc",
        vendor=inv.vendor,
        invoice_number="INV-999",
        invoice_date=inv.invoice_date - timedelta(days=2),
        total=Decimal("115.00"),
        currency="USD",
    )
    ctx = clean_context(reader1=inv, existing_records=[near])
    assert has_rule(rules.check_r8(ctx), "R8")


# ----- R9: new vendor -----

def test_r9_passes_when_vendor_has_history():
    assert not has_rule(rules.check_r9(clean_context()), "R9")


def test_r9_fails_when_vendor_is_new():
    assert has_rule(rules.check_r9(clean_context(vendor_history=[])), "R9")


# ----- R10: unusual amount -----

def test_r10_passes_when_amount_normal():
    assert not has_rule(rules.check_r10(clean_context()), "R10")


def test_r10_fails_when_amount_way_off():
    inv = clean_invoice()
    inv.subtotal = Decimal("8694.78")
    inv.tax = Decimal("1304.22")
    inv.total = Decimal("9999.00")
    assert has_rule(rules.check_r10(clean_context(reader1=inv)), "R10")


# ----- R11: ambiguous date -----

def test_r11_passes_when_date_unambiguous():
    assert not has_rule(rules.check_r11(clean_context()), "R11")


def test_r11_fails_when_ambiguous_date_present():
    ctx = clean_context(document_text="Invoice Date: 03/04/2026. Total 115.00 USD.")
    assert has_rule(rules.check_r11(ctx), "R11")


# ----- R12: unreadable -----

def test_r12_passes_when_text_long_enough():
    assert not has_rule(rules.check_r12(clean_context()), "R12")


def test_r12_fails_when_text_too_short():
    assert has_rule(rules.check_r12(clean_context(document_text="hi")), "R12")


# ----- R13: line items sum to subtotal -----

def test_r13_passes_when_line_items_sum():
    inv = clean_invoice()
    inv.line_items = [
        LineItem(description="A", quantity=Decimal("1"),
                 unit_price=Decimal("60.00"), amount=Decimal("60.00")),
        LineItem(description="B", quantity=Decimal("1"),
                 unit_price=Decimal("40.00"), amount=Decimal("40.00")),
    ]
    assert not has_rule(rules.check_r13(clean_context(reader1=inv)), "R13")


def test_r13_fails_when_line_items_dont_sum():
    inv = clean_invoice()
    inv.line_items = [
        LineItem(description="A", quantity=Decimal("1"),
                 unit_price=Decimal("30.00"), amount=Decimal("30.00")),
    ]
    assert has_rule(rules.check_r13(clean_context(reader1=inv)), "R13")


# ----- R14: readers disagree -----

def test_r14_passes_when_no_reader2():
    assert not has_rule(rules.check_r14(clean_context(reader2=None)), "R14")


def test_r14_fails_when_readers_disagree():
    inv2 = clean_invoice()
    inv2.total = Decimal("999.00")
    assert has_rule(rules.check_r14(clean_context(reader2=inv2)), "R14")


# ----- R15: line arithmetic -----

def test_r15_passes_when_line_arithmetic_correct():
    inv = clean_invoice()
    inv.line_items = [
        LineItem(description="A", quantity=Decimal("2"),
                 unit_price=Decimal("50.00"), amount=Decimal("100.00")),
    ]
    assert not has_rule(rules.check_r15(clean_context(reader1=inv)), "R15")


def test_r15_fails_when_line_arithmetic_wrong():
    inv = clean_invoice()
    inv.line_items = [
        LineItem(description="A", quantity=Decimal("2"),
                 unit_price=Decimal("50.00"), amount=Decimal("120.00")),
    ]
    assert has_rule(rules.check_r15(clean_context(reader1=inv)), "R15")
