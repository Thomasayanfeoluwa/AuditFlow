"""Gmail attachment intake through Composio Managed Auth."""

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

GMAIL_API = "https://gmail.googleapis.com/gmail/v1/users/me"
MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


def _message_parts(payload: dict[str, Any]) -> list[dict[str, Any]]:
    parts: list[dict[str, Any]] = []
    pending = list(payload.get("parts") or [])
    while pending:
        part = pending.pop()
        if not isinstance(part, dict):
            continue
        parts.append(part)
        pending.extend(part.get("parts") or [])
    return parts


def _decode_attachment(encoded: str) -> bytes:
    try:
        padded = encoded + ("=" * (-len(encoded) % 4))
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except (ValueError, UnicodeEncodeError, binascii.Error) as exc:
        raise PermanentConnectorError(
            "Gmail returned an attachment with invalid base64 data."
        ) from exc


def sync_gmail_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Ingest recent Gmail attachments with supported invoice-file extensions."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        _, client = create_provider_client(
            db, company_id, "gmail", transport=transport
        )
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    with client:
        response = client.get(
            f"{GMAIL_API}/messages",
            params={
                "q": "has:attachment newer_than:90d",
                "maxResults": min(max(max_items, 1), 100),
            },
        )
        try:
            check_response(response, "Gmail message list")
        except (
            PermanentConnectorError,
            TransientConnectorError,
            httpx.HTTPError,
            ValueError,
        ) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        messages = (response.json() or {}).get("messages") or []
        for message in messages:
            message_id = str(message.get("id") or "")
            if not message_id:
                continue
            message_response = client.get(
                f"{GMAIL_API}/messages/{message_id}",
                params={"format": "full"},
            )
            try:
                check_response(message_response, "Gmail message")
            except (
                PermanentConnectorError,
                TransientConnectorError,
                httpx.HTTPError,
                ValueError,
            ) as exc:
                errors.append(f"Gmail message '{message_id}': {exc}")
                continue

            payload = (message_response.json() or {}).get("payload") or {}
            for part in _message_parts(payload):
                filename = supported_filename(str(part.get("filename") or ""))
                if not filename:
                    continue
                body = part.get("body") or {}
                size = int(body.get("size") or 0)
                if size > MAX_ATTACHMENT_BYTES:
                    errors.append(f"Gmail attachment '{filename}' exceeds 25 MB.")
                    continue
                attachment_id = str(body.get("attachmentId") or "")
                if attachment_id:
                    attachment_response = client.get(
                        f"{GMAIL_API}/messages/{message_id}/attachments/{attachment_id}"
                    )
                    try:
                        check_response(attachment_response, "Gmail attachment")
                    except (
                        PermanentConnectorError,
                        TransientConnectorError,
                        httpx.HTTPError,
                        ValueError,
                    ) as exc:
                        errors.append(f"Gmail attachment '{filename}': {exc}")
                        continue
                    encoded = str(
                        (attachment_response.json() or {}).get("data") or ""
                    )
                else:
                    encoded = str(body.get("data") or "")
                content = _decode_attachment(encoded) if encoded else b""
                if size and len(content) != size:
                    errors.append(f"Gmail attachment '{filename}' was incomplete.")
                    continue
                result = ingest_provider_file(
                    db,
                    company_id=company_id,
                    provider="gmail",
                    filename=filename,
                    content=content,
                    actor=actor,
                    source_ref=f"gmail:{message_id}:{attachment_id or filename}",
                    background_tasks=background_tasks,
                    pipeline_fn=pipeline_fn,
                )
                add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
