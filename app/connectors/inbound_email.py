"""Resend Inbound Email connector (Gmail, Yahoo & Zoho forwarding without OAuth).

Security rules:
  - Controlled 100% inside AuditFlow UI (Connect / Disconnect / Regenerate Address).
  - Verifies Svix webhook HMAC-SHA256 signatures with replay protection (5 min window).
  - Email subjects, senders, and body text are treated strictly as untrusted data.
  - Never sends outbound emails or auto-replies.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import time
import uuid
from email.utils import parseaddr
from pathlib import Path
from typing import Any

import httpx
from fastapi import BackgroundTasks
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.connectors.base import (
    PermanentConnectorError,
    get_company_connector,
    raise_for_http_status,
)
from app.connectors.intake_bridge import ingest_connector_file
from app.db.models import AuditEvent, Company, CompanyConnector
from app.graph.runner import run_pipeline

RESEND_API_BASE = "https://api.resend.com"
_SUPPORTED_EXTENSIONS = frozenset(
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


def _slugify_company(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "workspace").lower()).strip("-")
    return slug[:28] or "workspace"


def generate_inbound_address(
    company_name: str,
    company_id: uuid.UUID,
    *,
    random_suffix: str | None = None,
) -> str:
    """Build a dedicated `<company>-<tag>@<domain>` forwarding address."""
    domain = (settings.resend_inbound_domain or "auditflow.resend.app").strip()
    slug = _slugify_company(company_name)
    tag = (random_suffix or str(company_id).replace("-", "")[:6]).lower()
    return f"{slug}-{tag}@{domain}"


def activate_inbound_email(
    db: Session,
    *,
    company_id: uuid.UUID,
    actor: str,
    regenerate: bool = False,
) -> dict[str, Any]:
    """Enable (or regenerate) a company's dedicated inbound email address."""
    company = db.get(Company, company_id)
    company_name = company.name if company else "workspace"

    row = db.scalar(
        select(CompanyConnector).where(
            CompanyConnector.company_id == company_id,
            CompanyConnector.connector_type == "inbound_email",
        )
    )
    existing_addr = str((row.config or {}).get("inbound_address") or "").strip() if row else ""

    if regenerate or not existing_addr:
        suffix = uuid.uuid4().hex[:6] if regenerate else None
        address = generate_inbound_address(
            company_name, company_id, random_suffix=suffix
        )
    else:
        address = existing_addr

    cfg = {
        "inbound_address": address,
        "provider": "resend",
    }
    if row is None:
        row = CompanyConnector(
            company_id=company_id,
            connector_type="inbound_email",
            enabled=True,
            config=cfg,
        )
        db.add(row)
    else:
        row.enabled = True
        row.config = cfg

    db.add(
        AuditEvent(
            company_id=company_id,
            event_type=(
                "inbound_email.regenerated"
                if regenerate
                else "inbound_email.connected"
            ),
            actor=actor,
            payload={"inbound_address": address},
        )
    )
    db.commit()
    db.refresh(row)
    return {
        "connector_type": "inbound_email",
        "enabled": row.enabled,
        "configured": True,
        "config": dict(row.config or {}),
        "updated_at": row.updated_at.isoformat(),
    }


def verify_svix_signature(
    *,
    raw_body: bytes,
    svix_id: str,
    svix_timestamp: str,
    svix_signature: str,
    webhook_secret: str,
    tolerance_seconds: int = 300,
) -> None:
    """Verify Resend's Svix webhook signature using Python stdlib HMAC-SHA256."""
    secret = (webhook_secret or "").strip()
    if not secret:
        raise PermanentConnectorError("RESEND_WEBHOOK_SECRET is not configured.")
    if not svix_id or not svix_timestamp or not svix_signature:
        raise PermanentConnectorError("Missing Svix signature headers.")

    try:
        ts_int = int(svix_timestamp)
    except ValueError as exc:
        raise PermanentConnectorError("Invalid Svix timestamp.") from exc

    if abs(int(time.time()) - ts_int) > tolerance_seconds:
        raise PermanentConnectorError("Svix webhook timestamp outside replay window.")

    raw_secret = secret[6:] if secret.startswith("whsec_") else secret
    try:
        secret_bytes = base64.b64decode(raw_secret)
    except Exception as exc:
        raise PermanentConnectorError("Malformed RESEND_WEBHOOK_SECRET.") from exc

    signed_content = f"{svix_id}.{svix_timestamp}.{raw_body.decode('utf-8')}".encode()
    expected_b64 = base64.b64encode(
        hmac.new(secret_bytes, signed_content, hashlib.sha256).digest()
    ).decode("ascii")

    for part in svix_signature.split():
        if "," not in part:
            continue
        version, sig_b64 = part.split(",", 1)
        if version == "v1" and hmac.compare_digest(sig_b64, expected_b64):
            return

    raise PermanentConnectorError("Invalid Svix webhook signature.")


def find_company_by_inbound_address(
    db: Session,
    recipients: list[str],
) -> uuid.UUID | None:
    """Match an incoming `to` address to an enabled company's inbound address."""
    normalized = {
        parseaddr(r)[1].strip().lower() for r in recipients if (r or "").strip()
    }
    normalized.discard("")
    if not normalized:
        return None

    rows = db.scalars(
        select(CompanyConnector).where(
            CompanyConnector.connector_type == "inbound_email",
            CompanyConnector.enabled.is_(True),
        )
    ).all()
    for row in rows:
        addr = str((row.config or {}).get("inbound_address") or "").strip().lower()
        if addr and addr in normalized:
            return row.company_id
    return None


def _fetch_resend_attachment_map(
    email_id: str,
    *,
    api_key: str,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, str]:
    """Fetch attachment download URLs from Resend Receiving API."""
    if not api_key or not email_id:
        return {}
    client_kwargs: dict[str, Any] = {"timeout": 15.0}
    if transport is not None:
        client_kwargs["transport"] = transport
    with httpx.Client(**client_kwargs) as client:
        resp = client.get(
            f"{RESEND_API_BASE}/emails/receiving/{email_id}/attachments",
            headers={"Authorization": f"Bearer {api_key}"},
        )
        raise_for_http_status(resp, "Resend Attachments API")
        items = (resp.json() or {}).get("data") or []
    return {
        str(a.get("id") or ""): str(a.get("download_url") or "")
        for a in items
        if a.get("id") and a.get("download_url")
    }


def process_inbound_email_event(
    db: Session,
    event_payload: dict[str, Any],
    *,
    background_tasks: BackgroundTasks | None = None,
    pipeline_fn: Any = run_pipeline,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Process a verified Resend `email.received` webhook event."""
    if event_payload.get("type") != "email.received":
        return {"status": "ignored", "reason": "unsupported_event_type"}

    data = event_payload.get("data") or {}
    raw_to = data.get("to") or []
    recipients = [raw_to] if isinstance(raw_to, str) else list(raw_to)
    company_id = find_company_by_inbound_address(db, recipients)
    if company_id is None:
        return {"status": "ignored", "reason": "address_disabled_or_unknown"}

    email_id = str(data.get("email_id") or "").strip()
    sender_addr = parseaddr(str(data.get("from") or ""))[1] or "inbound-email"
    # Untrusted metadata: truncate and never execute as instructions
    safe_subject = str(data.get("subject") or "")[:120]
    attachments = list(data.get("attachments") or [])
    if not attachments:
        return {"status": "ignored", "reason": "no_attachments"}

    dl_map: dict[str, str] = {}
    need_lookup = any(
        not a.get("content") and not a.get("download_url") for a in attachments
    )
    if need_lookup and email_id and settings.resend_api_key.strip():
        dl_map = _fetch_resend_attachment_map(
            email_id,
            api_key=settings.resend_api_key.strip(),
            transport=transport,
        )

    queued: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []

    client_kwargs: dict[str, Any] = {"timeout": 20.0, "follow_redirects": True}
    if transport is not None:
        client_kwargs["transport"] = transport

    with httpx.Client(**client_kwargs) as client:
        for att in attachments:
            fname = str(att.get("filename") or "attachment.pdf").strip()
            ext = Path(fname).suffix.lower()
            disposition = str(att.get("content_disposition") or "").lower()
            if disposition == "inline" and ext != ".pdf":
                skipped.append(
                    {"status": "skipped", "filename": fname, "reason": "inline_asset"}
                )
                continue
            if ext not in _SUPPORTED_EXTENSIONS:
                skipped.append(
                    {
                        "status": "skipped",
                        "filename": fname,
                        "reason": f"unsupported_extension:{ext}",
                    }
                )
                continue

            content_bytes: bytes | None = None
            if att.get("content"):
                content_bytes = base64.b64decode(str(att["content"]))
            else:
                url = str(
                    att.get("download_url") or dl_map.get(str(att.get("id") or "")) or ""
                ).strip()
                if url:
                    dl_resp = client.get(url)
                    if dl_resp.status_code == 200:
                        content_bytes = dl_resp.content

            if not content_bytes:
                skipped.append(
                    {
                        "status": "skipped",
                        "filename": fname,
                        "reason": "missing_attachment_bytes",
                    }
                )
                continue

            res = ingest_connector_file(
                db,
                company_id=company_id,
                source_connector="inbound_email",
                filename=fname,
                content=content_bytes,
                actor=f"email:{sender_addr[:80]}",
                source_ref=f"email:{email_id}:{safe_subject[:60]}",
                background_tasks=background_tasks,
                pipeline_fn=pipeline_fn,
            )
            if res["status"] == "queued":
                queued.append(res)
            else:
                skipped.append(res)

    return {
        "status": "ok",
        "company_id": str(company_id),
        "queued_count": len(queued),
        "skipped_count": len(skipped),
        "queued": queued,
        "skipped": skipped,
    }


def verify_inbound_email_status(
    db: Session,
    company_id: uuid.UUID | None,
) -> dict[str, Any]:
    """Verify inbound email forwarding address is active for Settings -> Test."""
    if company_id is None:
        return {"ok": False, "message": "No company workspace attached."}
    enabled, cfg = get_company_connector(db, company_id, "inbound_email")
    addr = str(cfg.get("inbound_address") or "").strip()
    if not enabled or not addr:
        return {"ok": False, "message": "Inbound Email forwarding is not active yet."}
    return {
        "ok": True,
        "message": f"Inbound Email active — forward supplier PDFs to {addr}",
    }
