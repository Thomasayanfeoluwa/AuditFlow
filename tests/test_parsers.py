"""Phase 4 done-when: each parser produces text from a real file.

One test per parser + one CSV header-synonym test + one router dispatch test.
Tests skip cleanly when their external tool is missing.
On CI, Tesseract is installed via apt-get in ci.yml.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.parsers import docx as docx_parser
from app.parsers import image as image_parser
from app.parsers import pdf as pdf_parser
from app.parsers import router
from app.parsers import text as text_parser
from app.parsers import xlsx as xlsx_parser

# ----- fixtures -----

@pytest.fixture
def txt_file(tmp_path: Path) -> Path:
    p = tmp_path / "invoice.txt"
    p.write_text(
        "Vendor: Acme Corp\nInvoice Number: INV-1\nTotal: 100.00\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def csv_file(tmp_path: Path) -> Path:
    p = tmp_path / "invoice.csv"
    p.write_text(
        "Inv No,Vendor,Invoice Date,Currency,Subtotal,VAT,Grand Total\n"
        "INV-42,Acme Corp,2026-01-15,USD,100.00,15.00,115.00\n",
        encoding="utf-8",
    )
    return p


@pytest.fixture
def docx_file(tmp_path: Path) -> Path:
    from docx import Document

    d = Document()
    d.add_paragraph("Acme Corp")
    d.add_paragraph("INVOICE")
    t = d.add_table(rows=2, cols=3)
    t.rows[0].cells[0].text = "Invoice Number"
    t.rows[0].cells[1].text = "Invoice Date"
    t.rows[0].cells[2].text = "Total"
    t.rows[1].cells[0].text = "INV-9"
    t.rows[1].cells[1].text = "2026-02-01"
    t.rows[1].cells[2].text = "1000.00"
    p = tmp_path / "invoice.docx"
    d.save(str(p))
    return p


@pytest.fixture
def xlsx_file(tmp_path: Path) -> Path:
    import pandas as pd

    df = pd.DataFrame(
        {
            "Invoice Number": ["INV-7"],
            "Vendor": ["Beta Ltd"],
            "Total": [200.00],
        }
    )
    p = tmp_path / "invoice.xlsx"
    df.to_excel(p, index=False)
    return p


@pytest.fixture
def pdf_file() -> Path:
    """A real invoice PDF from the committed eval docs."""
    p = Path(__file__).resolve().parent.parent / "eval" / "docs" / "clean_01.pdf"
    if not p.exists():
        pytest.skip("clean_01.pdf not available")
    return p


# ----- per-parser tests -----

def test_text_parser_returns_text(txt_file: Path) -> None:
    r = text_parser.parse(txt_file)
    assert r.file_type == "text"
    assert r.page_count == 1
    assert "Acme Corp" in r.text
    assert "INV-1" in r.text


def test_csv_parser_maps_headers(csv_file: Path) -> None:
    """The specific requirement: header-synonym mapping."""
    r = xlsx_parser.parse_csv(csv_file)
    assert r.file_type == "csv"
    mapped = r.metadata["mapped"]
    # Every one of the 7 canonical fields should be mapped from the CSV.
    assert mapped["Inv No"] == "invoice_number"
    assert mapped["Vendor"] == "vendor"
    assert mapped["Invoice Date"] == "invoice_date"
    assert mapped["Currency"] == "currency"
    assert mapped["Subtotal"] == "subtotal"
    assert mapped["VAT"] == "tax"
    assert mapped["Grand Total"] == "total"


def test_xlsx_parser_returns_text(xlsx_file: Path) -> None:
    r = xlsx_parser.parse(xlsx_file)
    assert r.file_type == "xlsx"
    assert "Beta Ltd" in r.text
    assert "INV-7" in r.text
    assert r.metadata["mapped"]["Vendor"] == "vendor"


def test_docx_parser_reads_table(docx_file: Path) -> None:
    r = docx_parser.parse(docx_file)
    assert r.file_type == "docx"
    assert "Acme Corp" in r.text
    # Table rendered as pipe-delimited lines.
    assert "Invoice Number | Invoice Date | Total" in r.text
    assert "INV-9 | 2026-02-01 | 1000.00" in r.text


def test_pdf_parser_returns_text(pdf_file: Path) -> None:
    r = pdf_parser.parse(pdf_file)
    assert r.file_type == "pdf"
    assert r.page_count >= 1
    assert "Acme Corp" in r.text
    assert "INV-2026-0001" in r.text


def test_image_parser_returns_text(tmp_path: Path) -> None:
    """Render a PDF page to PNG, then OCR it. Skips if Tesseract missing."""
    from app.parsers.image import _WINDOWS_DEFAULT as TESSERACT_WINDOWS_DEFAULT

    if not shutil.which("tesseract") and not TESSERACT_WINDOWS_DEFAULT.exists():
        pytest.skip("Tesseract not installed")

    import pypdfium2 as pdfium

    src_pdf = Path(__file__).resolve().parent.parent / "eval" / "docs" / "photo_03.pdf"
    if not src_pdf.exists():
        pytest.skip("photo_03.pdf not available")

    png = tmp_path / "page.png"
    pdf = pdfium.PdfDocument(str(src_pdf))
    page = pdf[0]
    img = page.render(scale=2).to_pil()
    img.save(png)

    r = image_parser.parse(png)
    assert r.file_type == "image"
    assert r.page_count == 1
    assert len(r.text) > 20
    # OCR text should contain the vendor name (allow small OCR noise by
    # checking the first word is present as a substring).
    assert "Kora" in r.text


# ----- router dispatch test -----

def test_router_sends_correct_parser(txt_file: Path, csv_file: Path) -> None:
    assert router.parse(txt_file, "text").file_type == "text"
    assert router.parse(csv_file, "csv").file_type == "csv"
    # Unknown type raises loudly.
    with pytest.raises(ValueError, match="No parser for file type"):
        router.parse(txt_file, "unknown")
