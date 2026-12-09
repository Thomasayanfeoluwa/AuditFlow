"""Matplotlib chart rendering engine for all 13 catalog charts.

Ensures:
  - Headless rendering via `matplotlib.use('Agg')`
  - Per-currency separation for business spend charts
  - Standard title formatting: Name - Currency (N records, date range)
  - Saves high-res PNGs to output/plots/ and generates base64 previews
  - Memory safety: always closes figures in finally blocks
"""

from __future__ import annotations

import base64
import io
import math
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analytics.catalog import (
    CHART_CATALOG,
    check_chart_eligibility,
    fetch_company_records,
    format_chart_title,
    group_records_by_currency,
)
from app.db.models import Decision, Record, RunEvent

# Professional AuditFlow Color Palette
TEAL = "#0f766e"
LIGHT_TEAL = "#14b8a6"
CYAN = "#0284c7"
AMBER = "#d97706"
EMERALD = "#059669"
ROSE = "#e11d48"
SLATE = "#334155"
MUTED_SLATE = "#64748b"
GRID_COLOR = "#e2e8f0"
PALETTE = [TEAL, CYAN, AMBER, EMERALD, ROSE, "#8b5cf6", "#ec4899", SLATE]


def _ensure_plots_dir(output_dir: str | Path | None = None) -> Path:
    out = Path(output_dir or "output/plots")
    out.mkdir(parents=True, exist_ok=True)
    return out


def _fig_to_payload(
    fig: plt.Figure,
    *,
    chart_key: str,
    title: str,
    currency: str | None,
    output_dir: Path,
    record_count: int,
) -> dict[str, Any]:
    """Save figure to PNG file, encode to base64, and close figure cleanly."""
    try:
        ts = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
        safe_ccy = (currency or "all").lower()
        filename = f"{chart_key}_{safe_ccy}_{ts}_{uuid.uuid4().hex[:6]}.png"
        filepath = output_dir / filename

        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
        fig.savefig(filepath, format="png", dpi=150, bbox_inches="tight")
        buf.seek(0)
        b64 = "data:image/png;base64," + base64.b64encode(buf.read()).decode("ascii")

        defn = CHART_CATALOG.get(chart_key)
        return {
            "chart_key": chart_key,
            "name": defn.name if defn else chart_key,
            "group": defn.group if defn else "Business",
            "title": title,
            "currency": currency,
            "file_path": str(filepath),
            "filename": filename,
            "base64_image": b64,
            "record_count": record_count,
            "created_at": datetime.now(UTC).isoformat(),
        }
    finally:
        plt.close(fig)


# ── Business Group Charts ────────────────────────────────────────────────────


def render_spend_by_vendor(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """1. Spend by vendor (horizontal bar)."""
    title = format_chart_title("Spend by Vendor", currency, records)
    spend_by_v: dict[str, Decimal] = defaultdict(Decimal)
    for r in records:
        if r.vendor and r.total is not None:
            spend_by_v[r.vendor.strip()] += r.total

    # Sort descending and take top 10
    sorted_items = sorted(spend_by_v.items(), key=lambda x: x[1], reverse=True)[:10]
    vendors = [item[0][:28] for item in reversed(sorted_items)]
    amounts = [float(item[1]) for item in reversed(sorted_items)]

    fig, ax = plt.subplots(figsize=(8, max(4.5, len(vendors) * 0.45)))
    bars = ax.barh(vendors, amounts, color=TEAL, height=0.6)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel(f"Total Spend ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="x", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)

    # Format numbers on bar ends
    max_amt = max(amounts) if amounts else 1.0
    for bar in bars:
        w = bar.get_width()
        ax.text(
            w + (max_amt * 0.015),
            bar.get_y() + bar.get_height() / 2,
            f"{w:,.2f}",
            va="center",
            fontsize=8,
            color=SLATE,
            fontweight="semibold",
        )
    ax.set_xlim(0, max_amt * 1.18)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="spend_by_vendor",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_spend_over_time(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """2. Spend over time (monthly line)."""
    title = format_chart_title("Spend Over Time", currency, records)
    monthly: dict[str, Decimal] = defaultdict(Decimal)
    for r in records:
        if r.invoice_date and r.total is not None:
            m_key = r.invoice_date.strftime("%Y-%m")
            monthly[m_key] += r.total

    sorted_months = sorted(monthly.keys())
    totals = [float(monthly[m]) for m in sorted_months]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.plot(sorted_months, totals, marker="o", color=TEAL, linewidth=2.5, markersize=6)
    ax.fill_between(sorted_months, totals, alpha=0.12, color=TEAL)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Billing Month", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel(f"Total ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.grid(True, linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    plt.xticks(rotation=45, ha="right", fontsize=8)

    max_val = max(totals) if totals else 1.0
    for x, y in zip(sorted_months, totals, strict=False):
        ax.annotate(
            f"{y:,.0f}",
            (x, y),
            textcoords="offset points",
            xytext=(0, 7),
            ha="center",
            fontsize=8,
            fontweight="semibold",
            color=SLATE,
        )
    ax.set_ylim(0, max_val * 1.15)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="spend_over_time",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_subtotal_vs_tax(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """3. Subtotal vs tax by month (stacked bar)."""
    title = format_chart_title("Subtotal vs Tax by Month", currency, records)
    monthly_sub: dict[str, Decimal] = defaultdict(Decimal)
    monthly_tax: dict[str, Decimal] = defaultdict(Decimal)

    for r in records:
        if r.invoice_date:
            m_key = r.invoice_date.strftime("%Y-%m")
            if r.subtotal is not None:
                monthly_sub[m_key] += r.subtotal
            if r.tax is not None:
                monthly_tax[m_key] += r.tax

    all_months = sorted(set(monthly_sub.keys()) | set(monthly_tax.keys()))
    subs = [float(monthly_sub.get(m, Decimal("0.00"))) for m in all_months]
    taxes = [float(monthly_tax.get(m, Decimal("0.00"))) for m in all_months]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    x_indices = np.arange(len(all_months))
    ax.bar(x_indices, subs, width=0.55, label="Subtotal", color=TEAL)
    ax.bar(x_indices, taxes, width=0.55, bottom=subs, label="Tax", color=AMBER)

    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xticks(x_indices)
    ax.set_xticklabels(all_months, rotation=45, ha="right", fontsize=8)
    ax.set_ylabel(f"Amount ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.legend(frameon=True, fontsize=8)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="subtotal_vs_tax",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_total_distribution(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """4. Invoice total distribution (histogram)."""
    title = format_chart_title("Invoice Total Distribution", currency, records)
    totals = [float(r.total) for r in records if r.total is not None]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bins = min(15, max(5, int(math.sqrt(len(totals)))))
    ax.hist(totals, bins=bins, color=CYAN, edgecolor="white", alpha=0.85)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel(f"Invoice Total Range ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel("Number of Invoices", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="total_distribution",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_totals_per_vendor(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """5. Totals per vendor (box plot for vendors with 5+ invoices)."""
    title = format_chart_title("Totals per Vendor (Variance)", currency, records)
    by_vendor: dict[str, list[float]] = defaultdict(list)
    for r in records:
        if r.vendor and r.total is not None:
            by_vendor[r.vendor.strip()].append(float(r.total))

    qualified = {v: vals for v, vals in by_vendor.items() if len(vals) >= 5}
    vendors = list(qualified.keys())[:8]
    data = [qualified[v] for v in vendors]
    short_names = [v[:20] for v in vendors]

    fig, ax = plt.subplots(figsize=(8, max(4.5, len(vendors) * 0.6)))
    bp = ax.boxplot(
        data,
        vert=False,
        tick_labels=short_names,
        patch_artist=True,
        boxprops={"facecolor": "#ccfbf1", "color": TEAL},
        medianprops={"color": ROSE, "linewidth": 2},
        flierprops={"marker": "d", "markerfacecolor": AMBER, "markersize": 5},
    )
    for patch in bp["boxes"]:
        patch.set_facecolor("#ccfbf1")
        patch.set_edgecolor(TEAL)

    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel(f"Invoice Amount ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="x", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="totals_per_vendor",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_vendor_by_month(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """6. Vendor by month (heatmap of spend intensity)."""
    title = format_chart_title("Vendor Spend by Month", currency, records)
    matrix: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    vendors_set: set[str] = set()
    months_set: set[str] = set()

    for r in records:
        if r.vendor and r.invoice_date and r.total is not None:
            v = r.vendor.strip()[:24]
            m = r.invoice_date.strftime("%Y-%m")
            matrix[v][m] += float(r.total)
            vendors_set.add(v)
            months_set.add(m)

    sorted_vendors = sorted(vendors_set)[:10]
    sorted_months = sorted(months_set)

    grid = np.zeros((len(sorted_vendors), len(sorted_months)))
    for i, v in enumerate(sorted_vendors):
        for j, m in enumerate(sorted_months):
            grid[i, j] = matrix[v][m]

    fig, ax = plt.subplots(
        figsize=(max(7, len(sorted_months) * 1.1), max(4.5, len(sorted_vendors) * 0.45))
    )
    cax = ax.imshow(grid, cmap="YlGnBu", aspect="auto")
    cbar = fig.colorbar(cax, ax=ax)
    cbar.set_label(f"Spend ({currency})", fontsize=8, color=MUTED_SLATE)

    ax.set_xticks(np.arange(len(sorted_months)))
    ax.set_yticks(np.arange(len(sorted_vendors)))
    ax.set_xticklabels(sorted_months, rotation=45, ha="right", fontsize=8)
    ax.set_yticklabels(sorted_vendors, fontsize=8)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="vendor_by_month",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


# ── Quality Group Charts ─────────────────────────────────────────────────────


def render_tax_vs_subtotal(
    records: list[Record],
    currency: str,
    output_dir: Path,
) -> dict[str, Any]:
    """7. Tax vs subtotal (scatter with linear trend line)."""
    title = format_chart_title("Tax vs Subtotal (Rate Verification)", currency, records)
    subs = []
    taxes = []
    for r in records:
        if r.subtotal is not None and r.tax is not None and r.subtotal > Decimal("0.00"):
            subs.append(float(r.subtotal))
            taxes.append(float(r.tax))

    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.scatter(subs, taxes, color=TEAL, alpha=0.7, edgecolors="none", s=36, label="Invoices")

    # Linear trendline
    if len(subs) >= 2:
        x_arr = np.array(subs)
        y_arr = np.array(taxes)
        m, b = np.polyfit(x_arr, y_arr, 1)
        x_line = np.linspace(min(x_arr), max(x_arr), 100)
        ax.plot(
            x_line,
            m * x_line + b,
            color=ROSE,
            linestyle="--",
            label=f"Trend (Slope: {m:.2%})",
        )

    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel(f"Subtotal ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel(f"Tax ({currency})", fontsize=9, color=MUTED_SLATE)
    ax.legend(frameon=True, fontsize=8)
    ax.grid(True, linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="tax_vs_subtotal",
        title=title,
        currency=currency,
        output_dir=output_dir,
        record_count=len(records),
    )


def render_status_mix(
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """8. Status mix (donut chart)."""
    title = format_chart_title("Approval Status Mix", "ALL", records)
    counts: dict[str, int] = defaultdict(int)
    for r in records:
        counts[r.status] += 1

    labels = [k.replace("_", " ").title() for k in counts]
    vals = list(counts.values())
    colors = PALETTE[: len(labels)]

    fig, ax = plt.subplots(figsize=(7, 4.5))
    pie_result = ax.pie(
        vals,
        labels=labels,
        autopct="%1.1f%%",
        startangle=140,
        colors=colors,
        pctdistance=0.78,
        textprops={"fontsize": 8, "color": SLATE},
    )
    if len(pie_result) == 3:
        _, _, autotexts = pie_result
        for autotext in autotexts:
            autotext.set_color("white")
            autotext.set_fontweight("bold")

    # Donut hole
    centre_circle = plt.Circle((0, 0), 0.58, fc="white")
    ax.add_artist(centre_circle)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="status_mix",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=len(records),
    )


def render_flags_by_rule(
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """9. Flags by rule (bar chart)."""
    title = format_chart_title("Validation Flags by Rule", "ALL", records)
    rule_counts: dict[str, int] = defaultdict(int)
    for r in records:
        for f in r.flags or []:
            if isinstance(f, dict):
                rule = str(f.get("rule_id") or "Other")
                rule_counts[rule] += 1

    sorted_rules = sorted(rule_counts.items(), key=lambda x: x[1], reverse=True)[:12]
    rules = [item[0] for item in sorted_rules]
    counts = [item[1] for item in sorted_rules]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = ax.bar(rules, counts, color=AMBER, width=0.55)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Validation Rule (R1-R15)", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel("Flagged Count", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    plt.xticks(rotation=45, ha="right", fontsize=8)

    max_c = max(counts) if counts else 1
    for bar in bars:
        h = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            h + (max_c * 0.02),
            str(h),
            ha="center",
            fontsize=8,
            fontweight="semibold",
            color=SLATE,
        )
    ax.set_ylim(0, max_c * 1.15)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="flags_by_rule",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=len(records),
    )


def render_corrections_by_field(
    db: Session,
    company_id: uuid.UUID | None,
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """10. Corrections by field (bar chart of fields edited in Modify rounds)."""
    title = format_chart_title("Human Corrections by Field", "ALL", records)
    stmt = (
        select(Decision.edits)
        .join(Record, Decision.record_id == Record.id)
        .where(Decision.action == "modify")
    )
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)

    field_counts: dict[str, int] = defaultdict(int)
    for edits in db.scalars(stmt).all():
        if isinstance(edits, dict):
            for f in edits:
                field_counts[f] += 1

    sorted_fields = sorted(field_counts.items(), key=lambda x: x[1], reverse=True)[:8]
    fields = [item[0] for item in sorted_fields] or ["none"]
    counts = [item[1] for item in sorted_fields] or [0]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = ax.bar(fields, counts, color=ROSE, width=0.55)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Field Name", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel("Correction Count", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)

    max_c = max(counts) if counts else 1
    for bar in bars:
        h = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            h + (max_c * 0.02),
            str(h),
            ha="center",
            fontsize=8,
            fontweight="semibold",
            color=SLATE,
        )
    ax.set_ylim(0, max_c * 1.15)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="corrections_by_field",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=len(records),
    )


# ── System Group Charts ──────────────────────────────────────────────────────


def render_reader_disagreement(
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """11. Reader disagreement by field (bar chart)."""
    title = format_chart_title("Reader 1 vs Reader 2 Disagreements", "ALL", records)
    disagree_counts: dict[str, int] = defaultdict(int)

    for r in records:
        for f in r.flags or []:
            if isinstance(f, dict) and f.get("rule_id") == "R14":
                fld = str(f.get("field") or "unknown")
                disagree_counts[fld] += 1

    sorted_fields = sorted(disagree_counts.items(), key=lambda x: x[1], reverse=True)[:8]
    fields = [item[0] for item in sorted_fields] or ["none"]
    counts = [item[1] for item in sorted_fields] or [0]

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bars = ax.bar(fields, counts, color="#8b5cf6", width=0.55)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Disputed Field", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel("Disagreement Count", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)

    max_c = max(counts) if counts else 1
    for bar in bars:
        h = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            h + (max_c * 0.02),
            str(h),
            ha="center",
            fontsize=8,
            fontweight="semibold",
            color=SLATE,
        )
    ax.set_ylim(0, max_c * 1.15)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="reader_disagreement",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=len(records),
    )


def render_time_to_approval(
    db: Session,
    company_id: uuid.UUID | None,
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """12. Time to approval in minutes (histogram)."""
    title = format_chart_title("Time to Approval", "ALL", records)
    stmt = (
        select(Record.created_at, Decision.created_at)
        .join(Decision, Decision.record_id == Record.id)
        .where(Decision.action.in_(["approve", "reject"]))
    )
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)

    durations_min: list[float] = []
    for rec_created, dec_created in db.execute(stmt).all():
        if rec_created and dec_created:
            delta = dec_created - rec_created
            durations_min.append(max(0.1, delta.total_seconds() / 60.0))

    fig, ax = plt.subplots(figsize=(8, 4.5))
    bins = min(12, max(5, int(math.sqrt(len(durations_min) or 1))))
    ax.hist(durations_min or [1.0], bins=bins, color=EMERALD, edgecolor="white", alpha=0.85)
    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Elapsed Minutes to Decision", fontsize=9, color=MUTED_SLATE)
    ax.set_ylabel("Count of Decisions", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="y", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="time_to_approval",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=len(durations_min),
    )


def render_stage_latency(
    db: Session,
    company_id: uuid.UUID | None,
    records: list[Record],
    output_dir: Path,
) -> dict[str, Any]:
    """13. Stage latency (box plot in seconds per pipeline step)."""
    title = format_chart_title("Pipeline Stage Latency", "ALL", records)
    stmt = (
        select(RunEvent.step, RunEvent.started_at, RunEvent.finished_at)
        .join(Record, RunEvent.record_id == Record.id)
        .where(RunEvent.finished_at.is_not(None))
    )
    if company_id is not None:
        stmt = stmt.where(Record.company_id == company_id)

    step_latencies: dict[str, list[float]] = defaultdict(list)
    for step_name, s_at, f_at in db.execute(stmt).all():
        if s_at and f_at:
            dur = max(0.01, (f_at - s_at).total_seconds())
            step_latencies[step_name].append(dur)

    steps = list(step_latencies.keys())[:8]
    data = [step_latencies[s] for s in steps]
    short_steps = [s.replace("_", " ").title() for s in steps]

    fig, ax = plt.subplots(figsize=(8, max(4.5, len(steps) * 0.55)))
    bp = ax.boxplot(
        data or [[0.1]],
        vert=False,
        tick_labels=short_steps or ["Intake"],
        patch_artist=True,
        boxprops={"facecolor": "#dbeafe", "color": CYAN},
        medianprops={"color": ROSE, "linewidth": 2},
    )
    for patch in bp["boxes"]:
        patch.set_facecolor("#dbeafe")
        patch.set_edgecolor(CYAN)

    ax.set_title(title, fontsize=11, fontweight="bold", pad=12, color=SLATE)
    ax.set_xlabel("Duration (Seconds)", fontsize=9, color=MUTED_SLATE)
    ax.grid(axis="x", linestyle="--", alpha=0.6, color=GRID_COLOR)
    ax.set_axisbelow(True)
    fig.tight_layout()
    return _fig_to_payload(
        fig,
        chart_key="stage_latency",
        title=title,
        currency="ALL",
        output_dir=output_dir,
        record_count=sum(len(v) for v in step_latencies.values()),
    )


# ── Central Generator Dispatcher ─────────────────────────────────────────────


def generate_all_eligible_charts(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    output_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Generate all eligible charts across currencies, respecting minimum data guards."""
    out_dir = _ensure_plots_dir(output_dir)

    all_records = fetch_company_records(db, company_id, approved_only=False)
    approved_records = [r for r in all_records if r.status in ("approved", "auto_approved")]
    by_currency = group_records_by_currency(approved_records)

    generated: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    # 1. Currency-specific Business & Quality charts
    for ccy, ccy_records in by_currency.items():
        # spend_by_vendor
        ok, reason = check_chart_eligibility("spend_by_vendor", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_spend_by_vendor(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "spend_by_vendor", "currency": ccy, "reason": reason})

        # spend_over_time
        ok, reason = check_chart_eligibility("spend_over_time", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_spend_over_time(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "spend_over_time", "currency": ccy, "reason": reason})

        # subtotal_vs_tax
        ok, reason = check_chart_eligibility("subtotal_vs_tax", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_subtotal_vs_tax(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "subtotal_vs_tax", "currency": ccy, "reason": reason})

        # total_distribution
        ok, reason = check_chart_eligibility("total_distribution", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_total_distribution(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "total_distribution", "currency": ccy, "reason": reason})

        # totals_per_vendor
        ok, reason = check_chart_eligibility("totals_per_vendor", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_totals_per_vendor(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "totals_per_vendor", "currency": ccy, "reason": reason})

        # vendor_by_month
        ok, reason = check_chart_eligibility("vendor_by_month", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_vendor_by_month(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "vendor_by_month", "currency": ccy, "reason": reason})

        # tax_vs_subtotal
        ok, reason = check_chart_eligibility("tax_vs_subtotal", ccy_records, db=db, company_id=company_id)
        if ok:
            generated.append(render_tax_vs_subtotal(ccy_records, ccy, out_dir))
        else:
            skipped.append({"chart_key": "tax_vs_subtotal", "currency": ccy, "reason": reason})

    # If no approved currency groups exist, register business charts as skipped
    if not by_currency:
        for b_key in [
            "spend_by_vendor",
            "spend_over_time",
            "subtotal_vs_tax",
            "total_distribution",
            "totals_per_vendor",
            "vendor_by_month",
            "tax_vs_subtotal",
        ]:
            skipped.append({
                "chart_key": b_key,
                "currency": "NONE",
                "reason": "Needs at least 3 approved invoices.",
            })

    # 2. Workspace-wide Quality & System charts (currency-independent)
    # status_mix
    ok, reason = check_chart_eligibility("status_mix", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_status_mix(all_records, out_dir))
    else:
        skipped.append({"chart_key": "status_mix", "currency": "ALL", "reason": reason})

    # flags_by_rule
    ok, reason = check_chart_eligibility("flags_by_rule", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_flags_by_rule(all_records, out_dir))
    else:
        skipped.append({"chart_key": "flags_by_rule", "currency": "ALL", "reason": reason})

    # corrections_by_field
    ok, reason = check_chart_eligibility("corrections_by_field", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_corrections_by_field(db, company_id, all_records, out_dir))
    else:
        skipped.append({"chart_key": "corrections_by_field", "currency": "ALL", "reason": reason})

    # reader_disagreement
    ok, reason = check_chart_eligibility("reader_disagreement", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_reader_disagreement(all_records, out_dir))
    else:
        skipped.append({"chart_key": "reader_disagreement", "currency": "ALL", "reason": reason})

    # time_to_approval
    ok, reason = check_chart_eligibility("time_to_approval", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_time_to_approval(db, company_id, all_records, out_dir))
    else:
        skipped.append({"chart_key": "time_to_approval", "currency": "ALL", "reason": reason})

    # stage_latency
    ok, reason = check_chart_eligibility("stage_latency", all_records, db=db, company_id=company_id)
    if ok:
        generated.append(render_stage_latency(db, company_id, all_records, out_dir))
    else:
        skipped.append({"chart_key": "stage_latency", "currency": "ALL", "reason": reason})

    return {
        "ok": True,
        "total_generated": len(generated),
        "total_skipped": len(skipped),
        "generated": generated,
        "skipped": skipped,
        "currencies_detected": sorted(by_currency.keys()),
    }
