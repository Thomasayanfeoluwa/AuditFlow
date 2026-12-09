"""Central connector dispatcher, status notifier, and retry router."""

from __future__ import annotations

import logging

import httpx
from sqlalchemy.orm import Session

from app.connectors.airtable import push_record_to_airtable
from app.connectors.base import (
    APPROVED_RECORD_STATUSES,
    ConnectorResult,
    get_company_connector,
)
from app.connectors.excel import send_to_excel
from app.connectors.freshbooks import push_record_to_freshbooks
from app.connectors.notion import push_record_to_notion
from app.connectors.quickbooks import (
    push_record_to_quickbooks,
    resolve_quickbooks_config,
)
from app.connectors.sheets import send_to_sheets
from app.connectors.slack import send_slack_notification
from app.connectors.teams import send_teams_notification
from app.connectors.xero import push_record_to_xero, resolve_xero_config
from app.connectors.zoho_books import push_record_to_zoho_books
from app.db.models import ConnectorLog, Record

logger = logging.getLogger("app.connectors.dispatch")


def notify_record_status(
    db: Session,
    record: Record,
    *,
    event_kind: str,
    detail: str | None = None,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
    include_teams: bool = True,
) -> ConnectorResult | None:
    """Safely send Slack and Teams status alerts without breaking the caller."""
    slack_result: ConnectorResult | None = None
    try:
        slack_result = send_slack_notification(
            db,
            record,
            event_kind=event_kind,
            detail=detail,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    except Exception as exc:
        logger.warning(
            "notify_record_status(%s) failed unexpectedly for %s: %s",
            event_kind,
            record.id,
            exc,
        )
    if include_teams:
        try:
            send_teams_notification(
                db,
                record,
                event_kind=event_kind,
                detail=detail,
                actor=actor,
                fast_retry_for_tests=fast_retry_for_tests,
                transport=transport,
            )
        except Exception as exc:
            logger.warning(
                "Teams notification (%s) failed unexpectedly for %s: %s",
                event_kind,
                record.id,
                exc,
            )
    return slack_result


def deliver_approved_record(
    db: Session,
    record: Record,
    *,
    actor: str = "system",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, ConnectorResult]:
    """Run all enabled post-approval connectors for an approved Record.

    Never raises out and never mutates the saved Record. If any downstream
    connector fails (or Xero reports a total mismatch), raises a Slack alert.
    """
    if record.status not in APPROVED_RECORD_STATUSES:
        return {}

    results: dict[str, ConnectorResult] = {}

    # 1. Google Sheets
    try:
        results["sheets"] = send_to_sheets(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    except Exception as exc:
        logger.warning("Sheets dispatch error for %s: %s", record.id, exc)
        results["sheets"] = ConnectorResult(
            ok=False, status="failed", connector_name="sheets", error_message=str(exc)
        )

    # 2. Excel workbook
    try:
        results["excel"] = send_to_excel(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
        )
    except Exception as exc:
        logger.warning("Excel dispatch error for %s: %s", record.id, exc)
        results["excel"] = ConnectorResult(
            ok=False, status="failed", connector_name="excel", error_message=str(exc)
        )

    # 3. Xero (ONLY when auto_push is explicitly enabled; OFF by default)
    xero_enabled, xero_cfg = resolve_xero_config(db, record.company_id)
    if xero_enabled and bool(xero_cfg.get("auto_push", False)):
        try:
            results["xero"] = push_record_to_xero(
                db,
                record,
                actor=actor,
                fast_retry_for_tests=fast_retry_for_tests,
                transport=transport,
            )
        except Exception as exc:
            logger.warning("Xero auto-push error for %s: %s", record.id, exc)
            results["xero"] = ConnectorResult(
                ok=False, status="failed", connector_name="xero", error_message=str(exc)
            )

    # 3b. QuickBooks Online (ONLY when auto_push is explicitly enabled; OFF by default)
    qb_enabled, qb_cfg = resolve_quickbooks_config(db, record.company_id)
    if qb_enabled and bool(qb_cfg.get("auto_push", False)):
        try:
            results["quickbooks"] = push_record_to_quickbooks(
                db,
                record,
                actor=actor,
                fast_retry_for_tests=fast_retry_for_tests,
                transport=transport,
            )
        except Exception as exc:
            logger.warning("QuickBooks auto-push error for %s: %s", record.id, exc)
            results["quickbooks"] = ConnectorResult(
                ok=False,
                status="failed",
                connector_name="quickbooks",
                error_message=str(exc),
            )

    # 3c. Optional post-approval destinations; disabled unless auto_push is explicit.
    for provider, push_fn in (
        ("notion", push_record_to_notion),
        ("airtable", push_record_to_airtable),
        ("zoho_books", push_record_to_zoho_books),
        ("freshbooks", push_record_to_freshbooks),
    ):
        connector_enabled, connector_config = get_company_connector(
            db, record.company_id, provider
        )
        if connector_enabled and bool(connector_config.get("auto_push", False)):
            try:
                results[provider] = push_fn(
                    db,
                    record,
                    actor=actor,
                    fast_retry_for_tests=fast_retry_for_tests,
                    transport=transport,
                )
            except Exception as exc:
                logger.warning("%s auto-push error for %s: %s", provider, record.id, exc)
                results[provider] = ConnectorResult(
                    ok=False,
                    status="failed",
                    connector_name=provider,
                    error_message=str(exc),
                )

    # 4. Slack and Teams saved notifications
    results["slack"] = notify_record_status(
        db,
        record,
        event_kind="saved",
        actor=actor,
        fast_retry_for_tests=fast_retry_for_tests,
        transport=transport,
        include_teams=False,
    ) or ConnectorResult(ok=False, status="failed", connector_name="slack")
    try:
        results["teams"] = send_teams_notification(
            db,
            record,
            event_kind="saved",
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    except Exception as exc:
        logger.warning("Teams notification error for %s: %s", record.id, exc)
        results["teams"] = ConnectorResult(
            ok=False, status="failed", connector_name="teams", error_message=str(exc)
        )

    # 5. Alert on any failed connector or Xero total mismatch
    alert_reasons: list[str] = []
    for name, res in results.items():
        if name == "slack":
            continue
        if res.status == "failed":
            alert_reasons.append(f"{name}: {res.error_message or 'failed'}")
        elif name in ("xero", "quickbooks") and res.response_payload.get(
            "needs_attention"
        ):
            other_total = (
                res.response_payload.get("xero_total")
                if name == "xero"
                else res.response_payload.get("quickbooks_total")
            )
            alert_reasons.append(
                f"{name} total mismatch "
                f"(ours={res.response_payload.get('our_total')}, "
                f"{name}={other_total})"
            )

    if alert_reasons:
        notify_record_status(
            db,
            record,
            event_kind="delivery_failed",
            detail="; ".join(alert_reasons),
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )

    return results

def retry_connector_log(
    db: Session,
    log_row: ConnectorLog,
    *,
    actor: str = "admin",
    fast_retry_for_tests: bool = False,
    transport: httpx.BaseTransport | None = None,
) -> ConnectorResult:
    """Retry a previously failed connector delivery from a ConnectorLog row."""
    if log_row.record_id is None:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name=log_row.connector_name,
            error_message="This connector log entry is not tied to an invoice record.",
        )

    record = db.get(Record, log_row.record_id)
    if record is None:
        return ConnectorResult(
            ok=False,
            status="failed",
            connector_name=log_row.connector_name,
            error_message="Target invoice record no longer exists.",
        )

    cname = log_row.connector_name
    if cname == "sheets":
        return send_to_sheets(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "excel":
        return send_to_excel(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
        )
    if cname == "xero":
        return push_record_to_xero(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )

    if cname == "quickbooks":
        return push_record_to_quickbooks(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "notion":
        return push_record_to_notion(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "airtable":
        return push_record_to_airtable(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "zoho_books":
        return push_record_to_zoho_books(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "freshbooks":
        return push_record_to_freshbooks(
            db,
            record,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )
    if cname == "teams" or cname.startswith("teams:"):
        event_kind = "saved" if cname == "teams" else cname.split(":", 1)[1]
        return send_teams_notification(
            db,
            record,
            event_kind=event_kind,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )

    if cname == "slack" or cname.startswith("slack:"):
        event_kind = "saved" if cname == "slack" else cname.split(":", 1)[1]
        return send_slack_notification(
            db,
            record,
            event_kind=event_kind,
            actor=actor,
            fast_retry_for_tests=fast_retry_for_tests,
            transport=transport,
        )

    return ConnectorResult(
        ok=False,
        status="failed",
        connector_name=cname,
        error_message=f"Retry is not supported for connector '{cname}'.",
    )


__all__ = [
    "ConnectorResult",
    "deliver_approved_record",
    "notify_record_status",
    "push_record_to_airtable",
    "push_record_to_freshbooks",
    "push_record_to_notion",
    "push_record_to_zoho_books",
    "retry_connector_log",
]
