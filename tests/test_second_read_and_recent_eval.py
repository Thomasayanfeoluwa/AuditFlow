"""Unit tests for second_read currency/failover, R14 quote whitespace, and recent 3P scorer."""

from __future__ import annotations

import json
from datetime import date
from decimal import Decimal
from pathlib import Path

from app.graph.nodes import second_read as sr
from app.schemas import EvidenceQuote, Invoice, ValidationContext
from app.validation import rules
from eval.recent_third_party.run_benchmark import _eq


def test_normalize_currency_handles_namibian_dollar():
    assert sr._normalize_currency("N$") == "NAD"
    assert sr._normalize_currency("$") == "USD"
    assert sr._normalize_currency("nad") == "NAD"


def test_parse_response_accepts_namibian_dollar_symbol():
    payload = json.dumps({
        "vendor": {"value": "Skeleton Bay", "quote": "Skeleton Bay", "page_number": 1},
        "invoice_number": {"value": "016850", "quote": "016850", "page_number": 1},
        "invoice_date": {"value": "2025-04-02", "quote": "2 April 2025", "page_number": 1},
        "currency": {"value": "N$", "quote": "N$ 11,070.82", "page_number": 1},
        "subtotal": {"value": 11070.82, "quote": "11,070.82", "page_number": 1},
        "tax": {"value": 1660.62, "quote": "1,660.62", "page_number": 1},
        "total": {"value": 12731.44, "quote": "12,731.44", "page_number": 1},
        "line_items": [],
    })
    inv, quotes = sr._parse_response(payload)
    assert inv is not None
    assert inv.currency == "NAD"
    assert quotes["currency"].value == "NAD"


def test_r14_quote_verification_normalizes_multicolumn_whitespace():
    inv = Invoice(
        vendor="Acme",
        invoice_number="INV-1",
        invoice_date=date(2025, 1, 10),
        currency="USD",
        subtotal=Decimal("100.00"),
        tax=Decimal("10.00"),
        total=Decimal("110.00"),
    )
    ctx = ValidationContext(
        reader1=inv,
        reader2=inv,
        reader2_quotes={"total": EvidenceQuote(value=110.0, quote="Total: 110.00", page_number=1)},
        document_text="Acme\nTotal:    110.00\n",
    )
    assert rules.check_r14(ctx) == []


def test_second_read_respects_cloudflare_primary_setting(monkeypatch):
    calls: list[str] = []
    valid_json = json.dumps({
        "vendor": {"value": "Acme", "quote": "Acme", "page_number": 1},
        "invoice_number": {"value": "1", "quote": "1", "page_number": 1},
        "invoice_date": {"value": "2025-01-01", "quote": "2025-01-01", "page_number": 1},
        "currency": {"value": "USD", "quote": "$", "page_number": 1},
        "subtotal": {"value": 10, "quote": "10", "page_number": 1},
        "tax": {"value": 0, "quote": "0", "page_number": 1},
        "total": {"value": 10, "quote": "10", "page_number": 1},
        "line_items": [],
    })

    def fake_groq(text: str, model: str):
        calls.append("groq")
        return valid_json

    def fake_cf(text: str):
        calls.append("cf")
        return valid_json

    monkeypatch.setattr(sr.settings, "second_reader_provider", "cloudflare")
    monkeypatch.setattr(sr, "_call_groq", fake_groq)
    monkeypatch.setattr(sr, "_call_cloudflare", fake_cf)

    inv, _, src = sr.second_read("Acme")
    assert inv is not None
    assert src == "cloudflare:70b"
    assert calls == ["cf"]


def test_groq_tpd_cooldown_prevents_repeated_429_calls(monkeypatch):
    groq_calls = 0

    class FakeCompletions:
        def create(self, **kwargs):
            nonlocal groq_calls
            groq_calls += 1
            raise RuntimeError("Error code: 429 - rate_limit_exceeded on tokens per day (TPD)")

    class FakeChat:
        completions = FakeCompletions()

    class FakeClient:
        chat = FakeChat()

    monkeypatch.setattr(sr, "_groq_cooldown_until", 0.0)
    monkeypatch.setattr(sr, "_client", lambda: FakeClient())

    assert sr._call_groq("doc 1", "openai/gpt-oss-120b") is None
    assert sr._call_groq("doc 2", "openai/gpt-oss-120b") is None
    assert groq_calls == 1


def test_recent_benchmark_scoring_tolerance_and_dataset():
    assert _eq(Decimal("100.01"), 100.00, "total") is True
    assert _eq(Decimal("100.02"), 100.00, "total") is False
    assert _eq(None, None, "invoice_number") is True
    assert _eq("PO-123", None, "invoice_number") is False

    gt = json.loads(Path("eval/recent_third_party/ground_truth.json").read_text(encoding="utf-8"))
    docs = gt["documents"]
    assert len(docs) == 50
    assert sum(1 for d in docs if d["expected_route"] == "auto_approve") == 45
    assert sum(1 for d in docs if d["expected_route"] == "needs_review") == 5
    for d in docs:
        assert (Path("eval/recent_third_party/invoices") / d["file"]).exists()


def test_extract_recovers_from_transient_503(monkeypatch):
    from app.graph.nodes import extract as ex

    calls = 0
    valid_inv = json.dumps({
        "vendor": "Acme",
        "invoice_number": "INV-1",
        "invoice_date": "2025-05-01",
        "currency": "USD",
        "subtotal": 100.0,
        "tax": 10.0,
        "total": 110.0,
        "line_items": [],
    })

    class FakeResp:
        text = valid_inv
        usage_metadata = None

    class FakeModels:
        def generate_content(self, **kwargs):
            nonlocal calls
            calls += 1
            if calls < 3:
                raise RuntimeError("503 UNAVAILABLE")
            return FakeResp()

    class FakeClient:
        models = FakeModels()

    monkeypatch.setattr(ex.time, "sleep", lambda _: None)
    monkeypatch.setattr(ex, "_client", lambda: FakeClient())
    inv, src = ex.extract_with_source("Acme INV-1 Total 110.00")
    assert src == "gemini"
    assert inv is not None
    assert inv.total == Decimal("110.0")
    assert calls == 3
