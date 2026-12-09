"""OneDrive file intake through Composio Managed Auth."""

from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import quote

import httpx
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.connectors.base import (
    PermanentConnectorError,
    TransientConnectorError,
)
from app.connectors.provider_common import (
    add_ingestion_result,
    check_response,
    create_provider_client,
    finish_sync,
    ingest_provider_file,
    supported_filename,
)
from app.graph.runner import run_pipeline

GRAPH_API = "https://graph.microsoft.com/v1.0"


def _children_url(folder_path: str) -> str:
    cleaned = folder_path.strip().strip("/")
    if not cleaned:
        return f"{GRAPH_API}/me/drive/root/children"
    return f"{GRAPH_API}/me/drive/root:/{quote(cleaned, safe='/')}:/children"


def sync_onedrive_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Download supported files from the configured OneDrive folder."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        config, client = create_provider_client(
            db, company_id, "onedrive", transport=transport
        )
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    with client:
        response = client.get(
            _children_url(str(config.get("folder_path") or "")),
            params={"$top": min(max(max_items, 1), 100)},
        )
        try:
            check_response(response, "OneDrive file list")
        except (
            PermanentConnectorError,
            TransientConnectorError,
            httpx.HTTPError,
            ValueError,
        ) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        for item in (response.json() or {}).get("value") or []:
            if "file" not in item:
                continue
            filename = supported_filename(str(item.get("name") or ""))
            item_id = str(item.get("id") or "")
            if not filename or not item_id:
                continue
            download = client.get(f"{GRAPH_API}/me/drive/items/{item_id}/content")
            try:
                check_response(download, "OneDrive file download")
            except (
                PermanentConnectorError,
                TransientConnectorError,
                httpx.HTTPError,
                ValueError,
            ) as exc:
                errors.append(f"OneDrive file '{filename}': {exc}")
                continue
            result = ingest_provider_file(
                db,
                company_id=company_id,
                provider="onedrive",
                filename=filename,
                content=download.content,
                actor=actor,
                source_ref=f"onedrive:{item_id}",
                background_tasks=background_tasks,
                pipeline_fn=pipeline_fn,
            )
            add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
