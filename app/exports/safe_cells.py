"""Spreadsheet formula-injection defense, PDF text escaping, and export stamps."""

from __future__ import annotations

import html
from datetime import UTC, datetime
from typing import Any

from openpyxl.cell.cell import Cell

from app.config import settings

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def neutralize_formula_text(value: Any) -> str:
    """Neutralize untrusted text that starts with spreadsheet formula triggers."""
    if value is None:
        return ""
    text = str(value).strip()
    if not text:
        return ""
    if text.lstrip().startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def write_safe_excel_text(cell: Cell, value: Any) -> None:
    """Write text to an openpyxl Cell strictly as plain text (never a formula)."""
    safe_val = neutralize_formula_text(value)
    cell.value = safe_val
    cell.data_type = "s"
    cell.number_format = "@"


def pdf_escape(value: Any, *, fallback: str = "-") -> str:
    """Escape untrusted text for safe rendering inside ReportLab Paragraphs."""
    if value is None:
        return fallback
    text = str(value).strip()
    if not text:
        return fallback
    return html.escape(text, quote=True)


def build_export_stamp(
    *,
    record_count: int,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build standard provenance stamp required on every Phase 11B export."""
    clean_filters = {
        k: v for k, v in (filters or {}).items() if v not in (None, "", [])
    }
    return {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "app_version": settings.app_version,
        "filters": clean_filters,
        "record_count": record_count,
    }


def format_stamp_line(stamp: dict[str, Any]) -> str:
    """Render an export stamp dict as a single readable footer/header line."""
    filters = stamp.get("filters") or {}
    filter_text = (
        ", ".join(f"{k}={v}" for k, v in filters.items())
        if filters
        else "none"
    )
    return (
        f"Generated: {stamp['generated_at']} | "
        f"App Version: {stamp['app_version']} | "
        f"Records: {stamp['record_count']} | "
        f"Filters: {filter_text}"
    )
