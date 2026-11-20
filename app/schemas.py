"""Pydantic schemas shared across the pipeline.

The Invoice shape is what both readers return (Phase 5, Phase 6) and what the
parsers produce from structured files (Phase 4). The ValidationContext and
ValidationResult shapes are what `app/validation/rules.py` accepts and returns.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator


class InvoiceField(StrEnum):
    """The seven fixed fields. Line items are validated separately (R13, R15)."""

    vendor = "vendor"
    invoice_number = "invoice_number"
    invoice_date = "invoice_date"
    currency = "currency"
    subtotal = "subtotal"
    tax = "tax"
    total = "total"


class LineItem(BaseModel):
    """One line on the invoice. Optional per document."""

    model_config = ConfigDict(extra="forbid")

    description: str = Field(min_length=1, max_length=512)
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    amount: Decimal | None = None


class Invoice(BaseModel):
    """What both readers return. Nullable fields mean 'missing' — R1 catches them."""

    model_config = ConfigDict(extra="forbid")

    vendor: str | None = Field(default=None, max_length=256)
    invoice_number: str | None = Field(default=None, max_length=128)
    invoice_date: date | None = None
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    subtotal: Decimal | None = None
    tax: Decimal | None = None
    total: Decimal | None = None
    line_items: list[LineItem] = Field(default_factory=list)

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, v: str | None) -> str | None:
        return v.upper() if v else v


class EvidenceQuote(BaseModel):
    """One quote from Reader 2. Must be found in the document text (checked in code)."""

    model_config = ConfigDict(extra="forbid")

    value: Any
    quote: str = Field(min_length=1, max_length=500)
    page_number: int | None = None


class FlagSeverity(StrEnum):
    hard = "hard"
    soft = "soft"


class Flag(BaseModel):
    """One finding from validate(). `rule_id` is 'R1'..'R15' (see README)."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(pattern=r"^R(1[0-5]|[1-9])$")
    field: str | None = None
    severity: FlagSeverity
    message: str = Field(min_length=1)
    reader1_value: Any = None
    reader2_value: Any = None
    quote: str | None = None
    quote_verified: bool | None = None
    page_number: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class RecordStatus(StrEnum):
    pending = "pending"
    processing = "processing"
    needs_review = "needs_review"
    needs_review_note = "needs_review_note"
    auto_approved = "auto_approved"
    approved = "approved"
    blocked = "blocked"
    rejected = "rejected"
    failed = "failed"


class VendorHistoryEntry(BaseModel):
    """A past invoice for this vendor. Feeds R10 (unusual amount)."""

    model_config = ConfigDict(extra="forbid")

    invoice_number: str
    invoice_date: date
    total: Decimal
    currency: str


class ExistingRecordSummary(BaseModel):
    """A record already in the DB. Feeds R7 (duplicate) and R8 (near-duplicate)."""

    model_config = ConfigDict(extra="forbid")

    record_id: str
    vendor: str | None
    invoice_number: str | None
    invoice_date: date | None
    total: Decimal | None
    currency: str | None


class ValidationConfig(BaseModel):
    """Tunable thresholds. Defaults are conservative. Change only with evidence."""

    model_config = ConfigDict(extra="forbid")

    money_tolerance: Decimal = Field(default=Decimal("0.01"))
    line_item_tolerance: Decimal = Field(default=Decimal("0.01"))
    date_not_future_days: int = 1
    date_not_older_days: int = 365 * 5
    tax_rate_min: Decimal = Field(default=Decimal("0"))
    tax_rate_max: Decimal = Field(default=Decimal("0.40"))
    unusual_amount_sigma: Decimal = Field(default=Decimal("3"))
    unusual_amount_min_history: int = 5
    near_duplicate_window_days: int = 7


class ValidationContext(BaseModel):
    """Everything validate() needs. Pure data — no file I/O, no AI, no DB calls."""

    model_config = ConfigDict(extra="forbid")

    document_text: str = ""
    page_count: int = 1
    file_readable: bool = True
    reader1: Invoice
    reader2: Invoice | None = None
    reader1_quotes: dict[str, EvidenceQuote] | None = None
    reader2_quotes: dict[str, EvidenceQuote] | None = None
    vendor_history: list[VendorHistoryEntry] = Field(default_factory=list)
    existing_records: list[ExistingRecordSummary] = Field(default_factory=list)
    country: str | None = None
    config: ValidationConfig = Field(default_factory=ValidationConfig)


class ValidationResult(BaseModel):
    """Return shape from validate(). Route logic lives elsewhere (Phase 7 route node)."""

    model_config = ConfigDict(extra="forbid")

    flags: list[Flag] = Field(default_factory=list)
    has_hard_failure: bool = False
    has_soft_note: bool = False

    def add(self, flag: Flag) -> None:
        self.flags.append(flag)
        if flag.severity == FlagSeverity.hard:
            self.has_hard_failure = True
        else:
            self.has_soft_note = True
