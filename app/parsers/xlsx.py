"""Spreadsheet parser: XLSX and CSV to text, with header-synonym mapping.

The header-synonym table maps the 7 canonical invoice fields
to the many ways humans write column headers. This lets code
do the mapping deterministically (deterministic first, AI last),
so the AI never has to guess. This is cheap, exact, testable.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from app.parsers.router import ParsedDocument

# Canonical field -> list of accepted header spellings (all lowercased).
HEADER_SYNONYMS: dict[str, list[str]] = {
    "vendor": ["vendor", "supplier", "from", "seller", "company"],
    "invoice_number": ["invoice_number", "invoice number", "invoice #",
                       "inv no", "inv #", "invoice no", "inv num", "invoice"],
    "invoice_date": ["invoice_date", "invoice date", "date issued",
                     "issued", "date"],
    "currency": ["currency", "ccy", "cur"],
    "subtotal": ["subtotal", "sub total", "net", "amount before tax"],
    "tax": ["tax", "vat", "tax amount", "vat amount"],
    "total": ["total", "grand total", "amount due", "total due"],
}


def _canonicalise(headers: list[str]) -> dict[str, str]:
    """Map each source header to a canonical field name when matched."""
    lookup = {}
    for canonical, aliases in HEADER_SYNONYMS.items():
        for alias in aliases:
            lookup[alias] = canonical
    mapped: dict[str, str] = {}
    for h in headers:
        key = str(h).strip().lower()
        if key in lookup:
            mapped[h] = lookup[key]
    return mapped


def _df_to_text(df: pd.DataFrame, mapped: dict[str, str]) -> str:
    """Render a DataFrame as readable text. Include a header-mapping note."""
    lines: list[str] = []
    if mapped:
        lines.append(
            "Detected columns: "
            + ", ".join(f"{src}->{dst}" for src, dst in mapped.items())
        )
    # Render rows as "col: value" per record; join records with blank lines.
    for _, row in df.iterrows():
        record = []
        for col in df.columns:
            val = row[col]
            if pd.isna(val):
                continue
            record.append(f"{col}: {val}")
        if record:
            lines.append("\n".join(record))
            lines.append("")  # blank separator between rows
    return "\n".join(lines).strip()


def parse(path: Path) -> ParsedDocument:
    """Parse an .xlsx file (first sheet only)."""
    df = pd.read_excel(path)
    headers = list(df.columns.astype(str))
    mapped = _canonicalise(headers)
    text = _df_to_text(df, mapped)
    return ParsedDocument(
        text=text,
        page_count=1,
        file_type="xlsx",
        metadata={"rows": len(df), "columns": headers, "mapped": mapped},
    )


def parse_csv(path: Path) -> ParsedDocument:
    """Parse a .csv file."""
    df = pd.read_csv(path)
    headers = list(df.columns.astype(str))
    mapped = _canonicalise(headers)
    text = _df_to_text(df, mapped)
    return ParsedDocument(
        text=text,
        page_count=1,
        file_type="csv",
        metadata={"rows": len(df), "columns": headers, "mapped": mapped},
    )
