"""Shared Composio API and safe file-ingestion helpers for provider connectors."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import httpx
from fastapi import BackgroundTasks
from sqlalchemy.orm import Session

from app.connectors.base import (
    PermanentConnectorError,
    get_company_connector,
    raise_for_http_status,
)
from app.connectors.composio_client import (
    COMPOSIO_PROVIDERS,
    transport_for_composio_connector,
)

SUPPORTED_FILE_EXTENSIONS = frozenset(
    {
        ".pdf",
        ".png",
        ".jpg",
        ".jpeg",
        ".webp",
        ".tiff",
        ".tif",
        ".bmp",
        ".docx",
        ".xlsx",
        ".csv",
        ".txt",
    }
)


def create_provider_client(
    db: Session,
    company_id: uuid.UUID | None,
    provider: str,
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 20.0,
) -> tuple[dict[str, Any], httpx.Client]:
    """Create an HTTP client bound to an enabled workspace Composio connection."""
    if provider not in COMPOSIO_PROVIDERS:
        raise PermanentConnectorError(f"Unknown Composio provider '{provider}'.")
    if company_id is None:
        raise PermanentConnectorError(
            f"{provider} Composio connection has no workspace identity."
        )
    enabled, config = get_company_connector(db, company_id, provider)
    if not enabled:
        raise PermanentConnectorError(
            f"{provider.replace('_', ' ').title()} is not connected for this workspace."
        )
    composio_transport = transport_for_composio_connector(
        company_id=company_id,
        provider=provider,
        connector_config=config,
        transport=transport,
    )
    client_options: dict[str, Any] = {
        "timeout": timeout,
        "follow_redirects": True,
    }
    if composio_transport is not None:
        client_options["transport"] = composio_transport
    return config, httpx.Client(**client_options)


def supported_filename(filename: str) -> str | None:
    """Return a path-free supported filename, or None for unsupported files."""
    clean_name = Path((filename or "").replace("\\", "/")).name.strip()
    if Path(clean_name).suffix.lower() not in SUPPORTED_FILE_EXTENSIONS:
        return None
    return clean_name


def ingest_provider_file(
    db: Session,
    *,
    company_id: uuid.UUID | None,
    provider: str,
    filename: str,
    content: bytes,
    actor: str,
    source_ref: str,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any | None = None,
) -> dict[str, Any]:
    """Queue one supported, provider-fetched file through Ledgewise's intake bridge."""
    from app.connectors.intake_bridge import ingest_connector_file

    clean_name = supported_filename(filename)
    if clean_name is None:
        return {
            "status": "skipped",
            "filename": filename,
            "reason": "Unsupported file type.",
        }
    if pipeline_fn is None:
        from app.graph.runner import run_pipeline

        pipeline_fn = run_pipeline
    return ingest_connector_file(
        db,
        company_id=company_id,
        source_connector=provider,
        filename=clean_name,
        content=content,
        actor=actor,
        source_ref=source_ref,
        background_tasks=background_tasks,
        pipeline_fn=pipeline_fn,
    )


def finish_sync(
    queued: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
    errors: list[str],
) -> dict[str, Any]:
    return {
        "ok": not errors,
        "queued_count": len(queued),
        "skipped_count": len(skipped),
        "queued": queued,
        "skipped": skipped,
        "errors": errors,
    }


def check_response(response: httpx.Response, operation: str) -> None:
    raise_for_http_status(response, operation)


def add_ingestion_result(
    result: dict[str, Any],
    queued: list[dict[str, Any]],
    skipped: list[dict[str, Any]],
) -> None:
    if result["status"] == "queued":
        queued.append(result)
    else:
        skipped.append(result)
