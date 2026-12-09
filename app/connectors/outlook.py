"""Microsoft Outlook attachment intake through Composio Managed Auth."""

from __future__ import annotations

import base64
import binascii
import uuid
from typing import Any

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
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


def _decode_content(encoded: str, filename: str) -> bytes:
    try:
        return base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise PermanentConnectorError(
            f"Outlook returned invalid attachment data for '{filename}'."
        ) from exc


def sync_outlook_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Ingest supported attachments from recent Outlook messages."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        _, client = create_provider_client(
            db, company_id, "outlook", transport=transport
        )
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    with client:
        response = client.get(
            f"{GRAPH_API}/me/messages",
            params={
                "$filter": "hasAttachments eq true",
                "$top": min(max(max_items, 1), 100),
                "$select": "id,subject,receivedDateTime",
                "$orderby": "receivedDateTime desc",
            },
        )
        try:
            check_response(response, "Outlook message list")
        except (
            PermanentConnectorError,
            TransientConnectorError,
            httpx.HTTPError,
            ValueError,
        ) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        for message in (response.json() or {}).get("value") or []:
            message_id = str(message.get("id") or "")
            if not message_id:
                continue
            attachments_response = client.get(
                f"{GRAPH_API}/me/messages/{message_id}/attachments",
                params={"$top": 100},
            )
            try:
                check_response(attachments_response, "Outlook attachment list")
            except (
                PermanentConnectorError,
                TransientConnectorError,
                httpx.HTTPError,
                ValueError,
            ) as exc:
                errors.append(f"Outlook message '{message_id}': {exc}")
                continue

            for attachment in (attachments_response.json() or {}).get("value") or []:
                if attachment.get("isInline"):
                    continue
                filename = supported_filename(str(attachment.get("name") or ""))
                if not filename:
                    continue
                size = int(attachment.get("size") or 0)
                if size > MAX_ATTACHMENT_BYTES:
                    errors.append(f"Outlook attachment '{filename}' exceeds 25 MB.")
                    continue
                encoded = str(attachment.get("contentBytes") or "")
                if encoded:
                    content = _decode_content(encoded, filename)
                else:
                    attachment_id = str(attachment.get("id") or "")
                    if not attachment_id:
                        errors.append(f"Outlook attachment '{filename}' has no ID.")
                        continue
                    download = client.get(
                        f"{GRAPH_API}/me/messages/{message_id}/attachments/"
                        f"{attachment_id}/$value"
                    )
                    try:
                        check_response(download, "Outlook attachment download")
                    except (
                        PermanentConnectorError,
                        TransientConnectorError,
                        httpx.HTTPError,
                        ValueError,
                    ) as exc:
                        errors.append(f"Outlook attachment '{filename}': {exc}")
                        continue
                    content = download.content
                if size and len(content) != size:
                    errors.append(f"Outlook attachment '{filename}' was incomplete.")
                    continue
                result = ingest_provider_file(
                    db,
                    company_id=company_id,
                    provider="outlook",
                    filename=filename,
                    content=content,
                    actor=actor,
                    source_ref=f"outlook:{message_id}:{attachment.get('id', '')}",
                    background_tasks=background_tasks,
                    pipeline_fn=pipeline_fn,
                )
                add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
