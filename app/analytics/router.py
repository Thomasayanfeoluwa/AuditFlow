"""FastAPI router for analytics charts and reports."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException

from app.analytics.catalog import CHART_CATALOG
from app.analytics.charts import generate_all_eligible_charts
from app.auth import Role, User, require_role
from app.db.session import SessionLocal

router = APIRouter(tags=["analytics"])


def _require_company_uuid(user: User) -> uuid.UUID | None:
    if not user.company_id:
        return None
    try:
        return uuid.UUID(user.company_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid company_id on user") from exc


@router.post("/plots")
def generate_plots_route(
    user: Annotated[User, Depends(require_role(Role.reviewer))],
) -> dict[str, Any]:
    """Generate all eligible charts across currencies, respecting minimum data guards."""
    company_uuid = _require_company_uuid(user)
    with SessionLocal() as db:
        res = generate_all_eligible_charts(db, company_uuid)
        return res


@router.get("/plots/catalog")
def list_plot_catalog(
    user: Annotated[User, Depends(require_role(Role.uploader))],
) -> list[dict[str, Any]]:
    """Return the complete metadata catalog of all 13 supported analytics charts."""
    return [
        {
            "key": defn.key,
            "name": defn.name,
            "group": defn.group,
            "chart_type": defn.chart_type,
            "description": defn.description,
            "min_data_desc": defn.min_data_desc,
            "is_currency_specific": defn.is_currency_specific,
        }
        for defn in CHART_CATALOG.values()
    ]
