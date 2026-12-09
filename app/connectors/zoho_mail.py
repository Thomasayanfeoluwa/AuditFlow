"""Zoho Mail attachment intake through Composio Managed Auth."""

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
    raise_for_http_status,
)
from app.connectors.composio_client import COMPOSIO_PROVIDER_HOSTS
from app.connectors.provider_common import (
    add_ingestion_result,
    create_provider_client,
    finish_sync,
    ingest_provider_file,
    supported_filename,
)
from app.graph.runner import run_pipeline

MAX_ATTACHMENT_BYTES = 25 * 1024 * 1024


def _api_base(config: dict[str, Any]) -> str:
    domain = str(config.get("api_domain") or "mail.zoho.com").strip().lower()
    if domain not in COMPOSIO_PROVIDER_HOSTS["zoho_mail"]:
        raise PermanentConnectorError(
            "Zoho Mail API domain is not supported. Use your Zoho data-center host."
        )
    return f"https://{domain}/api"


def _response_data(response: httpx.Response, operation: str) -> Any:
    raise_for_http_status(response, operation)
    body = response.json() or {}
    status = body.get("status") or {}
    if int(status.get("code") or 200) >= 400:
        detail = str(status.get("description") or "Zoho Mail API error")
        raise PermanentConnectorError(f"{operation}: {detail}")
    return body.get("data")


def sync_zoho_mail_invoices(
    db: Session,
    company_id: uuid.UUID | None,
    *,
    actor: str = "system",
    max_items: int = 25,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Ingest recent Zoho Mail inbox attachments through the read-only Mail API."""
    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    errors: list[str] = []
    try:
        config, client = create_provider_client(
            db, company_id, "zoho_mail", transport=transport
        )
        base = _api_base(config)
    except PermanentConnectorError as exc:
        return finish_sync(queued, skipped, [str(exc)])

    with client:
        try:
            accounts = _response_data(
                client.get(f"{base}/accounts"), "Zoho Mail account list"
            ) or []
            configured_account_id = str(config.get("account_id") or "").strip()
            if configured_account_id:
                account = next(
                    (
                        item
                        for item in accounts
                        if str(item.get("accountId") or "") == configured_account_id
                    ),
                    None,
                )
                if account is None:
                    raise PermanentConnectorError(
                        "Configured Zoho Mail account ID was not found."
                    )
            elif len(accounts) == 1:
                account = accounts[0]
            elif not accounts:
                raise PermanentConnectorError(
                    "Zoho Mail returned no mailbox accounts for this connection."
                )
            else:
                raise PermanentConnectorError(
                    "More than one Zoho Mail account is connected. Configure "
                    "account_id in this connector's settings before syncing."
                )
            account_id = str(account.get("accountId") or "")
            if not account_id:
                raise PermanentConnectorError(
                    "Zoho Mail did not return an account ID."
                )

            folders = _response_data(
                client.get(f"{base}/accounts/{quote(account_id, safe='')}/folders"),
                "Zoho Mail folder list",
            ) or []
            inboxes = [
                folder
                for folder in folders
                if str(folder.get("folderType") or "").lower() == "inbox"
            ]
            folder_id = str(config.get("folder_id") or "").strip()
            if folder_id:
                inbox = next(
                    (
                        folder
                        for folder in folders
                        if str(folder.get("folderId") or "") == folder_id
                    ),
                    None,
                )
            elif len(inboxes) == 1:
                inbox = inboxes[0]
            else:
                inbox = None
            if inbox is None:
                raise PermanentConnectorError(
                    "Could not identify a unique Zoho Mail Inbox folder."
                )
            folder_id = str(inbox.get("folderId") or "")
            if not folder_id:
                raise PermanentConnectorError(
                    "Zoho Mail Inbox did not return a folder ID."
                )

            messages = _response_data(
                client.get(
                    f"{base}/accounts/{quote(account_id, safe='')}/messages/view",
                    params={
                        "folderId": folder_id,
                        "start": 1,
                        "limit": min(max(max_items, 1), 200),
                        "attachedMails": "true",
                        "sortBy": "date",
                        "sortorder": "false",
                    },
                ),
                "Zoho Mail message list",
            ) or []
        except (httpx.HTTPError, ValueError, PermanentConnectorError) as exc:
            return finish_sync(queued, skipped, [str(exc)])

        for message in messages:
            message_id = str(message.get("messageId") or "")
            message_folder_id = str(message.get("folderId") or folder_id)
            if not message_id:
                continue
            path = (
                f"{base}/accounts/{quote(account_id, safe='')}/folders/"
                f"{quote(message_folder_id, safe='')}/messages/"
                f"{quote(message_id, safe='')}/attachmentinfo"
            )
            try:
                attachments = _response_data(
                    client.get(path), "Zoho Mail attachment info"
                ) or {}
            except (httpx.HTTPError, ValueError, PermanentConnectorError) as exc:
                errors.append(f"Zoho Mail message '{message_id}': {exc}")
                continue
            for attachment in attachments.get("attachments") or []:
                filename = supported_filename(
                    str(attachment.get("attachmentName") or "")
                )
                attachment_id = str(attachment.get("attachmentId") or "")
                if not filename or not attachment_id:
                    continue
                size = int(attachment.get("attachmentSize") or 0)
                if size > MAX_ATTACHMENT_BYTES:
                    errors.append(
                        f"Zoho Mail attachment '{filename}' exceeds 25 MB."
                    )
                    continue
                attachment_path = (
                    f"{base}/accounts/{quote(account_id, safe='')}/folders/"
                    f"{quote(message_folder_id, safe='')}/messages/"
                    f"{quote(message_id, safe='')}/attachments/"
                    f"{quote(attachment_id, safe='')}"
                )
                response = client.get(
                    attachment_path,
                    headers={"Accept": "application/octet-stream"},
                )
                try:
                    raise_for_http_status(response, "Zoho Mail attachment download")
                except (
                    PermanentConnectorError,
                    TransientConnectorError,
                    httpx.HTTPError,
                    ValueError,
                ) as exc:
                    errors.append(f"Zoho Mail attachment '{filename}': {exc}")
                    continue
                content = response.content
                if size and len(content) != size:
                    errors.append(
                        f"Zoho Mail attachment '{filename}' was incomplete."
                    )
                    continue
                result = ingest_provider_file(
                    db,
                    company_id=company_id,
                    provider="zoho_mail",
                    filename=filename,
                    content=content,
                    actor=actor,
                    source_ref=(
                        f"zoho_mail:{message_id}:{attachment_id}"
                    ),
                    background_tasks=background_tasks,
                    pipeline_fn=pipeline_fn,
                )
                add_ingestion_result(result, queued, skipped)

    return finish_sync(queued, skipped, errors)
