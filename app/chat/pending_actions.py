"""Pending-action lifecycle: propose, expire, cancel, and confirm with RBAC."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import BackgroundTasks, HTTPException, status
from langgraph.types import Command
from sqlalchemy.orm import Session

import app.hitl.decision as decision_mod
from app.auth import Role, User, check_and_increment_usage
from app.config import settings
from app.connectors import deliver_approved_record, notify_record_status
from app.connectors.airtable import push_record_to_airtable
from app.connectors.box import sync_box_invoices
from app.connectors.dropbox import sync_dropbox_invoices
from app.connectors.freshbooks import push_record_to_freshbooks
from app.connectors.gmail import sync_gmail_invoices
from app.connectors.google_drive import sync_google_drive_invoices
from app.connectors.notion import push_record_to_notion
from app.connectors.onedrive import sync_onedrive_invoices
from app.connectors.outlook import sync_outlook_invoices
from app.connectors.quickbooks import push_record_to_quickbooks
from app.connectors.xero import push_record_to_xero
from app.connectors.zoho_books import push_record_to_zoho_books
from app.connectors.zoho_mail import sync_zoho_mail_invoices
from app.db.models import AuditEvent, Document, PendingAction, Record
from app.graph.build import build_graph_persistent
from app.graph.runner import run_pipeline
from app.hitl.decision import REJECT_REASONS, validate_payload, write_audit
from app.hitl.locking import (
    VersionConflictError,
    check_version,
    find_existing_decision,
)

logger = logging.getLogger("app.chat.pending_actions")

_ROLE_LEVEL: dict[Role, int] = {
    Role.uploader: 1,
    Role.reviewer: 2,
    Role.admin: 3,
}

ACTION_MIN_ROLE: dict[str, Role] = {
    "approve_record": Role.reviewer,
    "reject_record": Role.reviewer,
    "modify_record": Role.reviewer,
    "start_processing": Role.uploader,
    "push_to_xero": Role.admin,
    "push_to_quickbooks": Role.admin,
    "push_to_connector": Role.admin,
    "sync_connector_inbox": Role.reviewer,
}

_ACTION_TITLES: dict[str, str] = {
    "approve_record": "Proposed Action: Approve Invoice",
    "reject_record": "Proposed Action: Reject Invoice",
    "modify_record": "Proposed Action: Modify & Re-check Invoice",
    "start_processing": "Proposed Action: Process Attached File",
    "push_to_xero": "Proposed Action: Push Draft Bill to Xero",
    "push_to_quickbooks": "Proposed Action: Push Bill to QuickBooks",
    "push_to_connector": "Proposed Action: Send Approved Invoice to Connector",
    "sync_connector_inbox": "Proposed Action: Sync Invoices from Connected Source",
}


def _get_graph():
    """Indirection so tests can mock the persistent graph cleanly."""
    return build_graph_persistent()


def _require_action_role(user: User, action_type: str) -> None:
    min_role = ACTION_MIN_ROLE.get(action_type)
    if min_role is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported action type: {action_type}",
        )
    if _ROLE_LEVEL[user.role] < _ROLE_LEVEL[min_role]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Action '{action_type}' requires {min_role.value} role or higher.",
        )


def _describe_action(action_type: str, arguments: dict[str, Any]) -> str:
    inv_label = (
        arguments.get("invoice_number")
        or arguments.get("filename")
        or str(arguments.get("record_id") or "")[:8]
    )
    if action_type == "approve_record":
        reason = arguments.get("reason")
        edits = arguments.get("edits")
        parts = [f"Approve invoice {inv_label}."]
        if edits:
            parts.append(f"Edits: {edits}.")
        if reason:
            parts.append(f"Reason: {reason}.")
        return " ".join(parts)
    if action_type == "reject_record":
        reason = arguments.get("reason") or "other"
        return (
            f"Reject invoice {inv_label} (reason: {reason}). "
            "No external deliveries will run."
        )
    if action_type == "modify_record":
        instr = arguments.get("instruction") or ""
        edits = arguments.get("edits") or {}
        return f"Modify invoice {inv_label} (edits={edits}, instruction={instr!r})."
    if action_type == "start_processing":
        fname = arguments.get("filename") or "attached document"
        return f"Start the extraction and validation pipeline for '{fname}'."
    if action_type == "push_to_xero":
        return f"Push approved invoice {inv_label} as a draft bill to Xero."
    if action_type == "push_to_quickbooks":
        return (
            f"Push approved invoice {inv_label} as a bill to QuickBooks Online."
        )
    if action_type == "push_to_connector":
        provider = str(arguments.get("provider") or "connector")
        return f"Send approved invoice {inv_label} to {provider.replace('_', ' ').title()}."
    if action_type == "sync_connector_inbox":
        provider = str(arguments.get("provider") or "connected source")
        return (
            f"Pull new invoice files from {provider} into Ledgewise for "
            "extraction & checks."
        )
    return f"Execute {action_type}."


def format_action_card(row: PendingAction) -> dict[str, Any]:
    """Serialize a PendingAction into the UI ActionCard shape."""
    args = row.arguments or {}
    target = (
        args.get("invoice_number")
        or args.get("record_id")
        or args.get("filename")
        or args.get("provider")
    )
    return {
        "id": str(row.id),
        "action_type": row.action_type,
        "title": _ACTION_TITLES.get(row.action_type, row.action_type),
        "description": _describe_action(row.action_type, args),
        "targetRecord": str(target) if target else None,
        "arguments": args,
        "status": row.status,
        "expires_at": row.expires_at.isoformat(),
        "confirmed_at": row.confirmed_at.isoformat() if row.confirmed_at else None,
    }


def create_pending_action(
    db: Session,
    *,
    user: User,
    thread_id: uuid.UUID | None,
    action_type: str,
    arguments: dict[str, Any],
) -> PendingAction:
    """Validate permissions and target record, then persist a pending confirmation card."""
    _require_action_role(user, action_type)

    clean_args = dict(arguments or {})
    company_uuid = uuid.UUID(user.company_id) if user.company_id else None

    if action_type in (
        "approve_record",
        "reject_record",
        "modify_record",
        "start_processing",
        "push_to_xero",
        "push_to_quickbooks",
        "push_to_connector",
    ):
        raw_rec_id = clean_args.get("record_id")
        try:
            rec_uuid = uuid.UUID(str(raw_rec_id))
        except (ValueError, TypeError) as exc:
            raise HTTPException(
                status_code=400, detail="Valid record_id is required"
            ) from exc

        rec = db.get(Record, rec_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="Record not found")
        if company_uuid is not None and rec.company_id != company_uuid:
            raise HTTPException(status_code=403, detail="Access denied to this record")

        if action_type == "start_processing":
            doc = db.get(Document, rec.document_id)
            if user.role == Role.uploader and (
                doc is None or doc.uploaded_by != user.email
            ):
                raise HTTPException(status_code=403, detail="Access denied to this record")
            if doc is not None and "filename" not in clean_args:
                clean_args["filename"] = doc.filename
        elif action_type in (
            "push_to_xero",
            "push_to_quickbooks",
            "push_to_connector",
        ):
            target_label = (
                str(clean_args.get("provider") or "connector")
                .replace("_", " ")
                .title()
                if action_type == "push_to_connector"
                else "Xero"
                if action_type == "push_to_xero"
                else "QuickBooks"
            )
            if rec.status not in ("approved", "auto_approved"):
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"Only approved invoices can be pushed to {target_label} "
                        f"(current status: {rec.status})."
                    ),
                )
            if rec.invoice_number and "invoice_number" not in clean_args:
                clean_args["invoice_number"] = rec.invoice_number
        else:
            if rec.status in ("approved", "auto_approved", "rejected"):
                raise HTTPException(
                    status_code=409,
                    detail=f"Record is already in terminal status '{rec.status}'.",
                )
            clean_args.setdefault("record_version", rec.version)
            if rec.invoice_number and "invoice_number" not in clean_args:
                clean_args["invoice_number"] = rec.invoice_number

        if action_type == "reject_record":
            reason = str(clean_args.get("reason") or "other").strip().lower()
            if reason not in REJECT_REASONS:
                clean_args["note"] = clean_args.get("reason")
                reason = "other"
            clean_args["reason"] = reason
        if action_type == "push_to_connector":
            provider = str(clean_args.get("provider") or "").strip().lower()
            if provider not in (
                "airtable",
                "freshbooks",
                "notion",
                "quickbooks",
                "xero",
                "zoho_books",
            ):
                raise HTTPException(
                    status_code=400, detail="Unsupported invoice destination."
                )
            clean_args["provider"] = provider
    elif action_type == "sync_connector_inbox":
        provider = str(clean_args.get("provider") or "").strip().lower()
        if provider not in (
            "box",
            "dropbox",
            "gmail",
            "google_drive",
            "onedrive",
            "outlook",
            "zoho_mail",
        ):
            raise HTTPException(
                status_code=400,
                detail="sync_connector_inbox requires a supported Composio source.",
            )
        clean_args["provider"] = provider

    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.pending_action_ttl_minutes)

    row = PendingAction(
        company_id=company_uuid,
        thread_id=thread_id,
        user_id=user.id,
        action_type=action_type,
        arguments=clean_args,
        status="pending",
        expires_at=expires_at,
    )
    db.add(row)
    db.add(
        AuditEvent(
            company_id=company_uuid,
            record_id=(
                uuid.UUID(str(clean_args["record_id"]))
                if clean_args.get("record_id")
                else None
            ),
            event_type="chat.action_proposed",
            actor=user.email,
            payload={
                "action_id": str(row.id) if row.id else None,
                "action_type": action_type,
                "arguments": clean_args,
            },
        )
    )
    db.commit()
    db.refresh(row)
    return row


def _load_owned_pending_action(
    db: Session, action_id: str, user: User
) -> PendingAction:
    try:
        action_uuid = uuid.UUID(action_id)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="invalid action_id") from exc

    row = db.get(PendingAction, action_uuid)
    if row is None:
        raise HTTPException(status_code=404, detail="Pending action not found")

    if user.company_id and row.company_id != uuid.UUID(user.company_id):
        raise HTTPException(status_code=403, detail="Access denied")

    if row.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the user who requested this action can confirm or cancel it.",
        )

    if row.status == "cancelled":
        raise HTTPException(status_code=409, detail="Action was already cancelled.")
    if row.status == "confirmed":
        raise HTTPException(status_code=409, detail="Action was already confirmed.")
    if row.status == "expired":
        raise HTTPException(status_code=410, detail="Confirmation card has expired.")

    now = datetime.now(UTC)
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=UTC)
    if expires_at <= now:
        row.status = "expired"
        db.commit()
        raise HTTPException(
            status_code=410,
            detail="Confirmation card expired. Please ask the assistant again.",
        )
    return row


def cancel_pending_action(
    db: Session, *, action_id: str, user: User
) -> dict[str, Any]:
    """Cancel a pending confirmation card without modifying any record."""
    row = _load_owned_pending_action(db, action_id, user)
    row.status = "cancelled"
    rec_id_str = (row.arguments or {}).get("record_id")
    rec_uuid = uuid.UUID(str(rec_id_str)) if rec_id_str else None
    db.add(
        AuditEvent(
            company_id=row.company_id,
            record_id=rec_uuid,
            event_type="chat.action_cancelled",
            actor=user.email,
            payload={"action_id": str(row.id), "action_type": row.action_type},
        )
    )
    db.commit()
    db.refresh(row)
    return {"status": "cancelled", "action": format_action_card(row)}


def confirm_pending_action(
    db: Session,
    *,
    action_id: str,
    user: User,
    background_tasks: BackgroundTasks | None = None,
) -> dict[str, Any]:
    """Re-check role, workspace, expiry, and version, then execute the confirmed action."""
    row = _load_owned_pending_action(db, action_id, user)
    _require_action_role(user, row.action_type)

    args = row.arguments or {}

    if row.action_type == "push_to_xero":
        rec_uuid = uuid.UUID(str(args["record_id"]))
        rec = db.get(Record, rec_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="Record not found")
        if user.company_id and rec.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if rec.status not in ("approved", "auto_approved"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Record must be approved before pushing to Xero "
                    f"(status: {rec.status})."
                ),
            )

        res = push_record_to_xero(db, rec, actor=user.email)
        if not res.ok:
            raise HTTPException(
                status_code=400,
                detail=res.error_message or "Failed to push bill to Xero.",
            )

        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                company_id=row.company_id,
                record_id=rec.id,
                event_type="chat.action_confirmed",
                actor=user.email,
                payload={
                    "action_id": str(row.id),
                    "action_type": row.action_type,
                    "xero_invoice_id": res.external_id,
                },
            )
        )
        db.commit()
        db.refresh(row)
        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "record_id": str(rec.id),
            "xero": res.response_payload,
        }

    if row.action_type == "push_to_quickbooks":
        rec_uuid = uuid.UUID(str(args["record_id"]))
        rec = db.get(Record, rec_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="Record not found")
        if user.company_id and rec.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if rec.status not in ("approved", "auto_approved"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Record must be approved before pushing to QuickBooks "
                    f"(status: {rec.status})."
                ),
            )

        res = push_record_to_quickbooks(db, rec, actor=user.email)
        if not res.ok:
            raise HTTPException(
                status_code=400,
                detail=res.error_message or "Failed to push bill to QuickBooks.",
            )

        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                company_id=row.company_id,
                record_id=rec.id,
                event_type="chat.action_confirmed",
                actor=user.email,
                payload={
                    "action_id": str(row.id),
                    "action_type": row.action_type,
                    "quickbooks_bill_id": res.external_id,
                },
            )
        )
        db.commit()
        db.refresh(row)
        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "record_id": str(rec.id),
            "quickbooks": res.response_payload,
        }

    if row.action_type == "push_to_connector":
        rec_uuid = uuid.UUID(str(args["record_id"]))
        rec = db.get(Record, rec_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="Record not found")
        if user.company_id and rec.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if rec.status not in ("approved", "auto_approved"):
            raise HTTPException(
                status_code=409,
                detail=(
                    "Record must be approved before pushing to a connected destination "
                    f"(status: {rec.status})."
                ),
            )
        provider = str(args.get("provider") or "").strip().lower()
        pushers = {
            "airtable": push_record_to_airtable,
            "freshbooks": push_record_to_freshbooks,
            "notion": push_record_to_notion,
            "quickbooks": push_record_to_quickbooks,
            "xero": push_record_to_xero,
            "zoho_books": push_record_to_zoho_books,
        }
        push_fn = pushers.get(provider)
        if push_fn is None:
            raise HTTPException(
                status_code=400, detail=f"Unsupported invoice destination: {provider}"
            )
        result = push_fn(db, rec, actor=user.email)
        if not result.ok:
            raise HTTPException(
                status_code=400,
                detail=result.error_message
                or f"Failed to push invoice to {provider}.",
            )

        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                company_id=row.company_id,
                record_id=rec.id,
                event_type="chat.action_confirmed",
                actor=user.email,
                payload={
                    "action_id": str(row.id),
                    "action_type": row.action_type,
                    "provider": provider,
                    "external_id": result.external_id,
                },
            )
        )
        db.commit()
        db.refresh(row)
        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "record_id": str(rec.id),
            "provider": provider,
            "result": result.response_payload,
        }

    if row.action_type == "sync_connector_inbox":
        provider = str(args.get("provider") or "").strip().lower()
        comp_uuid = uuid.UUID(user.company_id) if user.company_id else row.company_id
        syncers = {
            "box": sync_box_invoices,
            "dropbox": sync_dropbox_invoices,
            "gmail": sync_gmail_invoices,
            "google_drive": sync_google_drive_invoices,
            "onedrive": sync_onedrive_invoices,
            "outlook": sync_outlook_invoices,
            "zoho_mail": sync_zoho_mail_invoices,
        }
        syncer = syncers.get(provider)
        if syncer is None:
            raise HTTPException(status_code=400, detail=f"Unsupported provider: {provider}")
        sync_res = syncer(
            db, comp_uuid, actor=user.email, background_tasks=background_tasks
        )

        if not sync_res.get("ok"):
            raise HTTPException(
                status_code=400,
                detail=sync_res.get("message") or f"Failed to sync {provider}.",
            )

        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                company_id=row.company_id,
                event_type="chat.action_confirmed",
                actor=user.email,
                payload={
                    "action_id": str(row.id),
                    "action_type": row.action_type,
                    "provider": provider,
                    "queued_count": sync_res.get("queued_count", 0),
                },
            )
        )
        db.commit()
        db.refresh(row)
        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "sync": sync_res,
        }

    if row.action_type == "start_processing":
        rec_uuid = uuid.UUID(str(args["record_id"]))
        rec = db.get(Record, rec_uuid)
        if rec is None:
            raise HTTPException(status_code=404, detail="Record not found")
        if user.company_id and rec.company_id != uuid.UUID(user.company_id):
            raise HTTPException(status_code=403, detail="Access denied")
        if rec.status != "pending":
            raise HTTPException(
                status_code=409,
                detail=f"Record is already '{rec.status}', not pending.",
            )

        if user.company_id:
            check_and_increment_usage(db, user.company_id)

        row.status = "confirmed"
        row.confirmed_at = datetime.now(UTC)
        db.add(
            AuditEvent(
                company_id=row.company_id,
                record_id=rec.id,
                event_type="chat.action_confirmed",
                actor=user.email,
                payload={"action_id": str(row.id), "action_type": row.action_type},
            )
        )
        db.commit()
        db.refresh(row)

        if background_tasks is not None:
            background_tasks.add_task(run_pipeline, str(rec.id))
        else:
            run_pipeline(str(rec.id))

        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "record_id": str(rec.id),
            "record_status": "processing",
        }

    # Decision actions: approve_record | reject_record | modify_record
    action_map = {
        "approve_record": "approve",
        "reject_record": "reject",
        "modify_record": "modify",
    }
    decision_action = action_map[row.action_type]
    record_id_str = str(args["record_id"])
    record_uuid = uuid.UUID(record_id_str)

    rec = db.get(Record, record_uuid)
    if rec is None:
        raise HTTPException(status_code=404, detail="Record not found")
    if user.company_id and rec.company_id != uuid.UUID(user.company_id):
        raise HTTPException(status_code=403, detail="Access denied")

    expected_version = int(args.get("record_version", rec.version))
    try:
        check_version(rec, expected_version)
    except VersionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc

    decision_key = f"chat-{row.id}"
    if find_existing_decision(db, decision_key) is not None:
        row.status = "confirmed"
        db.commit()
        return {
            "status": "confirmed",
            "action": format_action_card(row),
            "record_id": record_id_str,
        }

    try:
        payload = validate_payload(
            {
                "action": decision_action,
                "decision_key": decision_key,
                "record_version": expected_version,
                "reason": args.get("reason"),
                "edits": args.get("edits"),
                "instruction": args.get("instruction"),
                "user_id": user.email,
                "user_role": user.role.value,
            }
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    payload["role"] = user.role.value

    graph = _get_graph()
    config = {"configurable": {"thread_id": record_id_str}}
    snapshot = graph.get_state(config)
    if not snapshot.interrupts or str(snapshot.values.get("record_id")) != record_id_str:
        raise HTTPException(status_code=409, detail="Record is not awaiting review.")

    try:
        graph.invoke(Command(resume=payload), config=config)
    except Exception as exc:
        logger.exception("Chat-confirmed decision resume failed: %s", exc)
        raise HTTPException(
            status_code=500, detail=f"Decision resume failed: {exc}"
        ) from exc

    db.refresh(rec)
    if decision_action == "approve" and rec.status != "approved":
        remaining = [
            f"{f.get('rule_id')}: {f.get('message')}"
            for f in (rec.flags or [])
            if isinstance(f, dict)
        ]
        detail_msg = (
            "Approval blocked by remaining validation flags: "
            + (
                "; ".join(remaining)
                if remaining
                else "hard or unreasoned soft flag remains."
            )
        )
        raise HTTPException(status_code=422, detail=detail_msg)

    decision_mod.insert_decision(db, rec, payload)
    write_audit(
        db,
        rec,
        payload["action"],
        user.email,
        {
            "decision_key": decision_key,
            "source": "chat_confirmation",
            "action_id": str(row.id),
            "reason": payload.get("reason"),
            "instruction": payload.get("instruction"),
            "edits": payload.get("edits"),
        },
    )

    row.status = "confirmed"
    row.confirmed_at = datetime.now(UTC)
    db.add(
        AuditEvent(
            company_id=row.company_id,
            record_id=rec.id,
            event_type="chat.action_confirmed",
            actor=user.email,
            payload={"action_id": str(row.id), "action_type": row.action_type},
        )
    )
    db.commit()
    db.refresh(row)

    if decision_action == "approve" and rec.status == "approved":
        deliver_approved_record(db, rec, actor=user.email)
    elif decision_action == "reject" and rec.status == "rejected":
        notify_record_status(
            db,
            rec,
            event_kind="rejected",
            detail=payload.get("reason"),
            actor=user.email,
        )

    return {
        "status": "confirmed",
        "action": format_action_card(row),
        "record_id": record_id_str,
        "record_status": rec.status,
    }
