"""Persist extracted Invoice, LineItem, and Review records to PostgreSQL."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.db.models import LineItem, Record, Review

_INVOICE_FIELDS = (
    "vendor",
    "invoice_number",
    "invoice_date",
    "currency",
    "subtotal",
    "tax",
    "total",
)


def _to_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if isinstance(obj, dict):
        return dict(obj)
    return None


def _to_json_dict(obj: Any) -> dict[str, Any] | None:
    if obj is None:
        return None
    if hasattr(obj, "model_dump"):
        return obj.model_dump(mode="json")
    if isinstance(obj, dict):
        return dict(obj)
    return None


def _coerce_decimal(val: Any) -> Decimal | None:
    if val is None or val == "":
        return None
    if isinstance(val, Decimal):
        return val
    return Decimal(str(val).replace(",", "").strip())


def _coerce_date(val: Any) -> date | None:
    if val is None or val == "":
        return None
    if isinstance(val, date):
        return val
    return date.fromisoformat(str(val).strip())


def sync_record_from_state(
    db: Session,
    record: Record,
    state: dict[str, Any],
    *,
    r2_prompt_version: str = "v1",
) -> None:
    inv_data = _to_dict(state.get("inv"))
    if inv_data is not None:
        vendor = inv_data.get("vendor")
        record.vendor = str(vendor).strip()[:256] if vendor else None

        inv_no = inv_data.get("invoice_number")
        record.invoice_number = str(inv_no).strip()[:128] if inv_no else None

        record.invoice_date = _coerce_date(inv_data.get("invoice_date"))

        curr = inv_data.get("currency")
        record.currency = str(curr).strip().upper()[:3] if curr else None

        record.subtotal = _coerce_decimal(inv_data.get("subtotal"))
        record.tax = _coerce_decimal(inv_data.get("tax"))
        record.total = _coerce_decimal(inv_data.get("total"))

        raw_items = inv_data.get("line_items")
        if isinstance(raw_items, list):
            db.execute(delete(LineItem).where(LineItem.record_id == record.id))
            for idx, item in enumerate(raw_items):
                item_d = _to_dict(item)
                if not item_d:
                    continue
                desc = str(item_d.get("description") or "").strip()[:512]
                if not desc:
                    continue
                db.add(
                    LineItem(
                        record_id=record.id,
                        position=idx,
                        description=desc,
                        quantity=_coerce_decimal(item_d.get("quantity")),
                        unit_price=_coerce_decimal(item_d.get("unit_price")),
                        amount=_coerce_decimal(item_d.get("amount")),
                    )
                )

    inv2_json = _to_json_dict(state.get("inv2"))
    quotes2 = state.get("quotes2") or {}
    if inv2_json is not None:
        fields_payload: dict[str, Any] = {}
        for fld in _INVOICE_FIELDS:
            q_obj = quotes2.get(fld) if isinstance(quotes2, dict) else None
            if hasattr(q_obj, "quote"):
                q_text = q_obj.quote
            elif isinstance(q_obj, dict):
                q_text = q_obj.get("quote")
            else:
                q_text = None
            fields_payload[fld] = {"value": inv2_json.get(fld), "quote": q_text}

        model_id = (str(state.get("r2_model") or "none"))[:128]
        prompt_ver = (r2_prompt_version or "v1")[:32]
        existing_review = db.scalar(select(Review).where(Review.record_id == record.id))
        if existing_review is not None:
            existing_review.fields = fields_payload
            existing_review.model_id = model_id
            existing_review.prompt_version = prompt_ver
        else:
            db.add(
                Review(
                    record_id=record.id,
                    fields=fields_payload,
                    model_id=model_id,
                    prompt_version=prompt_ver,
                )
            )
