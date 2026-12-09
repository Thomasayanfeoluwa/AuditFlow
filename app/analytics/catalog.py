"""Analytics chart catalog, minimum data requirements, and metric extractors.

Implements the 13 required charts across Business, Quality, and System groups:
  - Business: spend_by_vendor, spend_over_time, subtotal_vs_tax, total_distribution,
              totals_per_vendor, vendor_by_month
  - Quality: tax_vs_subtotal, status_mix, flags_by_rule, corrections_by_field
  - System: reader_disagreement, time_to_approval, stage_latency

Golden Rules:
  1. Business/financial charts plot APPROVED records only.
  2. Never mix currencies: draw one chart per currency.
  3. Minimum data guards: if not met, explain with a plain reason.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Decision, Record, RunEvent


@dataclass(frozen=True)
class ChartDefinition:
    """Catalog metadata for one chart type."""

    key: str
    name: str
    group: str  # "Business" | "Quality" | "System"
    chart_type: str  # "bar" | "line" | "stacked_bar" | "histogram" | "box_plot" | "heatmap" | "scatter" | "donut"
    description: str
    min_data_desc: str
    is_currency_specific: bool = True


CHART_CATALOG: dict[str, ChartDefinition] = {
    # -- Business Group --------------------------------------------------------
    "spend_by_vendor": ChartDefinition(
        key="spend_by_vendor",
        name="Spend by Vendor",
        group="Business",
        chart_type="bar",
        description="Total spend per supplier in horizontal bar format.",
        min_data_desc="Requires at least 3 unique vendors.",
        is_currency_specific=True,
    ),
    "spend_over_time": ChartDefinition(
        key="spend_over_time",
        name="Spend Over Time",
        group="Business",
        chart_type="line",
        description="Monthly spend trajectory across time.",
        min_data_desc="Requires data spanning at least 3 different months.",
        is_currency_specific=True,
    ),
    "subtotal_vs_tax": ChartDefinition(
        key="subtotal_vs_tax",
        name="Subtotal vs Tax by Month",
        group="Business",
        chart_type="stacked_bar",
        description="Monthly subtotal and tax amounts stacked.",
        min_data_desc="Requires data spanning at least 3 different months.",
        is_currency_specific=True,
    ),
    "total_distribution": ChartDefinition(
        key="total_distribution",
        name="Invoice Total Distribution",
        group="Business",
        chart_type="histogram",
        description="Frequency distribution of invoice totals.",
        min_data_desc="Requires at least 20 approved invoices.",
        is_currency_specific=True,
    ),
    "totals_per_vendor": ChartDefinition(
        key="totals_per_vendor",
        name="Totals per Vendor (Box Plot)",
        group="Business",
        chart_type="box_plot",
        description="Spend variance and outlier payments for frequent vendors.",
        min_data_desc="Requires at least one vendor with 5+ approved invoices.",
        is_currency_specific=True,
    ),
    "vendor_by_month": ChartDefinition(
        key="vendor_by_month",
        name="Vendor Spend by Month",
        group="Business",
        chart_type="heatmap",
        description="Seasonal spend intensity per vendor over months.",
        min_data_desc="Requires at least 3 vendors across at least 3 months.",
        is_currency_specific=True,
    ),
    # -- Quality Group ---------------------------------------------------------
    "tax_vs_subtotal": ChartDefinition(
        key="tax_vs_subtotal",
        name="Tax vs Subtotal",
        group="Quality",
        chart_type="scatter",
        description="Scatter plot with fitted trend line to identify suspect tax ratios.",
        min_data_desc="Requires at least 20 approved invoices.",
        is_currency_specific=True,
    ),
    "status_mix": ChartDefinition(
        key="status_mix",
        name="Status Mix",
        group="Quality",
        chart_type="donut",
        description="Mix of auto-approved, human-approved, flagged, and rejected records.",
        min_data_desc="Requires at least 10 total invoices.",
        is_currency_specific=False,
    ),
    "flags_by_rule": ChartDefinition(
        key="flags_by_rule",
        name="Flags by Rule",
        group="Quality",
        chart_type="bar",
        description="Count of validation checks (R1-R15) that fired across records.",
        min_data_desc="Requires at least 1 flagged rule.",
        is_currency_specific=False,
    ),
    "corrections_by_field": ChartDefinition(
        key="corrections_by_field",
        name="Corrections by Field",
        group="Quality",
        chart_type="bar",
        description="Fields human reviewers modified most frequently.",
        min_data_desc="Requires at least 1 human correction.",
        is_currency_specific=False,
    ),
    # -- System Group ----------------------------------------------------------
    "reader_disagreement": ChartDefinition(
        key="reader_disagreement",
        name="Reader Disagreement by Field",
        group="System",
        chart_type="bar",
        description="Disagreements between Gemini (Reader 1) and Reader 2 by field.",
        min_data_desc="Requires at least 1 reader disagreement.",
        is_currency_specific=False,
    ),
    "time_to_approval": ChartDefinition(
        key="time_to_approval",
        name="Time to Approval",
        group="System",
        chart_type="histogram",
        description="Elapsed minutes from document upload to final human approval.",
        min_data_desc="Requires at least 10 human-reviewed records.",
        is_currency_specific=False,
    ),
    "stage_latency": ChartDefinition(
        key="stage_latency",
        name="Stage Latency",
        group="System",
        chart_type="box_plot",
        description="Latency distribution in seconds across individual pipeline steps.",
        min_data_desc="Requires at least 20 pipeline run steps.",
        is_currency_specific=False,
    ),
}


# -- Data Query Helpers -------------------------------------------------------


def fetch_company_records(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    approved_only: bool = True,
) -> list[Record]:
    """Fetch company records respecting multi-tenant workspace isolation."""
    stmt = select(Record)
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)
    if approved_only:
        stmt = stmt.where(Record.status.in_(["approved", "auto_approved"]))
    return list(db.scalars(stmt.order_by(Record.created_at.asc())).all())


def group_records_by_currency(
    records: list[Record],
) -> dict[str, list[Record]]:
    """Strict currency isolation: group records by currency (never add them together)."""
    groups: dict[str, list[Record]] = {}
    for r in records:
        ccy = (r.currency or "UNKNOWN").strip().upper()
        groups.setdefault(ccy, []).append(r)
    return groups


# -- Eligibility Checks -------------------------------------------------------


def check_chart_eligibility(
    chart_key: str,
    records: list[Record],
    *,
    db: Session | None = None,
    company_id: uuid.UUID | None = None,
) -> tuple[bool, str]:
    """Return `(is_eligible, reason_if_not_eligible)` for a given chart and dataset."""
    if chart_key not in CHART_CATALOG:
        return False, f"Unknown chart key '{chart_key}'."

    count = len(records)

    if chart_key == "spend_by_vendor":
        vendors = {r.vendor.strip() for r in records if r.vendor and r.vendor.strip()}
        if len(vendors) < 3:
            return False, f"Needs at least 3 unique vendors (found {len(vendors)})."
        return True, ""

    if chart_key in ("spend_over_time", "subtotal_vs_tax"):
        months = {
            (r.invoice_date.year, r.invoice_date.month)
            for r in records
            if r.invoice_date is not None
        }
        if len(months) < 3:
            return False, f"Needs at least 3 distinct months of invoices (found {len(months)})."
        return True, ""

    if chart_key == "total_distribution":
        if count < 20:
            return False, f"Needs at least 20 approved invoices (found {count})."
        return True, ""

    if chart_key == "totals_per_vendor":
        vendor_counts: dict[str, int] = {}
        for r in records:
            if r.vendor:
                v = r.vendor.strip()
                vendor_counts[v] = vendor_counts.get(v, 0) + 1
        qualified = [v for v, c in vendor_counts.items() if c >= 5]
        if not qualified:
            return False, "Needs at least one vendor with 5+ approved invoices."
        return True, ""

    if chart_key == "vendor_by_month":
        vendors = {r.vendor.strip() for r in records if r.vendor and r.vendor.strip()}
        months = {
            (r.invoice_date.year, r.invoice_date.month)
            for r in records
            if r.invoice_date is not None
        }
        if len(vendors) < 3 or len(months) < 3:
            return (
                False,
                f"Needs at least 3 vendors and 3 months (found {len(vendors)} vendors, {len(months)} months).",
            )
        return True, ""

    if chart_key == "tax_vs_subtotal":
        valid = [
            r
            for r in records
            if r.subtotal is not None
            and r.tax is not None
            and r.subtotal > Decimal("0.00")
        ]
        if len(valid) < 20:
            return False, f"Needs at least 20 records with subtotal and tax (found {len(valid)})."
        return True, ""

    if chart_key == "status_mix":
        if count < 10:
            return False, f"Needs at least 10 total invoices (found {count})."
        return True, ""

    if chart_key == "flags_by_rule":
        total_flags = 0
        for r in records:
            flags = r.flags or []
            total_flags += len(flags)
        if total_flags < 1:
            return False, "Needs at least 1 flagged rule in the workspace."
        return True, ""

    if chart_key == "corrections_by_field":
        if db is None:
            return True, ""
        stmt = (
            select(func.count(Decision.id))
            .join(Record, Decision.record_id == Record.id)
            .where(Decision.action == "modify")
        )
        if company_id is not None:
            stmt = stmt.where(Record.company_id == company_id)
        mod_count = db.scalar(stmt) or 0
        if mod_count < 1:
            return False, "Needs at least 1 human correction (modify decision)."
        return True, ""

    if chart_key == "reader_disagreement":
        if db is None:
            return True, ""
        total_disagreements = 0
        for r in records:
            for f in r.flags or []:
                if isinstance(f, dict) and (
                    f.get("rule_id") == "R14" or "disagree" in str(f.get("message", "")).lower()
                ):
                    total_disagreements += 1
        if total_disagreements < 1:
            return False, "Needs at least 1 reader disagreement."
        return True, ""

    if chart_key == "time_to_approval":
        if db is None:
            return True, ""
        stmt = (
            select(func.count(Decision.id))
            .join(Record, Decision.record_id == Record.id)
            .where(Decision.action.in_(["approve", "reject"]))
        )
        if company_id is not None:
            stmt = stmt.where(Record.company_id == company_id)
        decision_count = db.scalar(stmt) or 0
        if decision_count < 10:
            return (
                False,
                f"Needs at least 10 human-reviewed decisions (found {decision_count}).",
            )
        return True, ""

    if chart_key == "stage_latency":
        if db is None:
            return True, ""
        stmt = (
            select(func.count(RunEvent.id))
            .join(Record, RunEvent.record_id == Record.id)
            .where(RunEvent.finished_at.is_not(None))
        )
        if company_id is not None:
            stmt = stmt.where(Record.company_id == company_id)
        runs_count = db.scalar(stmt) or 0
        if runs_count < 20:
            return False, f"Needs at least 20 pipeline run steps (found {runs_count})."
        return True, ""

    return True, ""


def format_chart_title(
    name: str,
    currency: str | None,
    records: list[Record],
) -> str:
    """Format required title: Name - Currency (N records, YYYY-MM-DD to YYYY-MM-DD)."""
    count = len(records)
    dates = [r.invoice_date for r in records if r.invoice_date is not None]
    if dates:
        min_d = min(dates).isoformat()
        max_d = max(dates).isoformat()
        date_str = f"{min_d} to {max_d}" if min_d != max_d else min_d
    else:
        date_str = date.today().isoformat()

    if currency and currency != "ALL":
        return f"{name} - {currency} ({count} records, {date_str})"
    return f"{name} ({count} records, {date_str})"
