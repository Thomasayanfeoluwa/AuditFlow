"""Google Drive file intake through Composio Managed Auth."""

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

DRIVE_API = "https://www.googleapis.com/drive/v3"


def sync_google_drive_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Download supported, non-trashed files from the connected Drive account."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        config, client = create_provider_client(
            db, company_id, "google_drive", transport=transport
        )
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    with client:
        folder_id = str(config.get("folder_id") or "").strip()
        query = "trashed = false and mimeType != 'application/vnd.google-apps.folder'"
        if folder_id:
            escaped_folder_id = folder_id.replace("\\", "\\\\").replace("'", "\\'")
            query += f" and '{escaped_folder_id}' in parents"
        response = client.get(
            f"{DRIVE_API}/files",
            params={
                "q": query,
                "pageSize": min(max(max_items, 1), 100),
                "orderBy": "modifiedTime desc",
                "fields": "files(id,name,mimeType,size,modifiedTime)",
            },
        )
        try:
            check_response(response, "Google Drive file list")
        except (
            PermanentConnectorError,
            TransientConnectorError,
            httpx.HTTPError,
            ValueError,
        ) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        for item in (response.json() or {}).get("files") or []:
            filename = supported_filename(str(item.get("name") or ""))
            file_id = str(item.get("id") or "")
            if not filename or not file_id:
                continue
            download = client.get(
                f"{DRIVE_API}/files/{quote(file_id, safe='')}?alt=media"
            )
            try:
                check_response(download, "Google Drive file download")
            except (
                PermanentConnectorError,
                TransientConnectorError,
                httpx.HTTPError,
                ValueError,
            ) as exc:
                errors.append(f"Google Drive file '{filename}': {exc}")
                continue
            result = ingest_provider_file(
                db,
                company_id=company_id,
                provider="google_drive",
                filename=filename,
                content=download.content,
                actor=actor,
                source_ref=f"google_drive:{file_id}",
                background_tasks=background_tasks,
                pipeline_fn=pipeline_fn,
            )
            add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
