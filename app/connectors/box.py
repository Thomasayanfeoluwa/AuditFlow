"""Box file intake through Composio Managed Auth."""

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

BOX_API = "https://api.box.com/2.0"


def sync_box_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Download supported files from the configured Box folder (root by default)."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        config, client = create_provider_client(
            db, company_id, "box", transport=transport
        )
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    folder_id = str(config.get("folder_id") or "0").strip()
    with client:
        response = client.get(
            f"{BOX_API}/folders/{quote(folder_id, safe='')}/items",
            params={"limit": min(max(max_items, 1), 100), "fields": "id,name,type"},
        )
        try:
            check_response(response, "Box folder list")
        except (
            PermanentConnectorError,
            TransientConnectorError,
            httpx.HTTPError,
            ValueError,
        ) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        for item in (response.json() or {}).get("entries") or []:
            if item.get("type") != "file":
                continue
            filename = supported_filename(str(item.get("name") or ""))
            file_id = str(item.get("id") or "")
            if not filename or not file_id:
                continue
            download = client.get(
                f"{BOX_API}/files/{quote(file_id, safe='')}/content"
            )
            try:
                check_response(download, "Box file download")
            except (
                PermanentConnectorError,
                TransientConnectorError,
                httpx.HTTPError,
                ValueError,
            ) as exc:
                errors.append(f"Box file '{filename}': {exc}")
                continue
            result = ingest_provider_file(
                db,
                company_id=company_id,
                provider="box",
                filename=filename,
                content=download.content,
                actor=actor,
                source_ref=f"box:{file_id}",
                background_tasks=background_tasks,
                pipeline_fn=pipeline_fn,
            )
            add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
