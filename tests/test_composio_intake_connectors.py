from __future__ import annotations

import base64
import uuid

import httpx
import pytest

from app.connectors import (
    box,
    gmail,
    google_drive,
    onedrive,
    outlook,
    provider_common,
    zoho_mail,
)


@pytest.fixture
def intake_setup(monkeypatch):
    ingested: list[dict[str, object]] = []

    def fake_ingest(_db, **kwargs):
        ingested.append(kwargs)
        return {
            "status": "queued",
            "filename": kwargs["filename"],
            "record_id": str(len(ingested)),
        }

    for module in (box, gmail, google_drive, onedrive, outlook, zoho_mail):
        monkeypatch.setattr(module, "ingest_provider_file", fake_ingest)
    monkeypatch.setattr(
        provider_common,
        "get_company_connector",
        lambda _db, _company_id, _provider: (
            True,
            {"auth_method": "composio"},
        ),
    )
    return ingested


def _client(handler):
    return httpx.MockTransport(handler)


def test_supported_filename_strips_paths_and_rejects_unknown_extensions():
    assert provider_common.supported_filename(r"C:\inbox\invoice.PDF") == "invoice.PDF"
    assert provider_common.supported_filename("invoice.exe") is None


def test_gmail_sync_fetches_and_ingests_supported_attachment(intake_setup):
    encoded = base64.urlsafe_b64encode(b"invoice bytes").decode().rstrip("=")

    def handler(request):
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "message-1"}]})
        if request.url.path.endswith("/messages/message-1"):
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "parts": [
                            {
                                "filename": "invoice.pdf",
                                "body": {"attachmentId": "attachment-1", "size": 13},
                            }
                        ]
                    }
                },
            )
        return httpx.Response(200, json={"data": encoded})

    result = gmail.sync_gmail_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["ok"] is True
    assert result["queued_count"] == 1
    assert intake_setup[0]["source_ref"] == "gmail:message-1:attachment-1"


def test_outlook_sync_downloads_non_inline_attachment(intake_setup):
    encoded = base64.b64encode(b"invoice bytes").decode()

    def handler(request):
        if request.url.path.endswith("/me/messages"):
            return httpx.Response(200, json={"value": [{"id": "message-1"}]})
        return httpx.Response(
            200,
            json={
                "value": [
                    {
                        "id": "attachment-1",
                        "name": "invoice.pdf",
                        "size": 13,
                        "contentBytes": encoded,
                    }
                ]
            },
        )

    result = outlook.sync_outlook_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["ok"] is True
    assert result["queued_count"] == 1
    assert intake_setup[0]["source_ref"] == "outlook:message-1:attachment-1"


def test_onedrive_sync_uses_configured_folder_and_downloads_file(
    intake_setup, monkeypatch
):
    requests: list[httpx.Request] = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/children"):
            return httpx.Response(
                200, json={"value": [{"id": "file-1", "name": "invoice.pdf", "file": {}}]}
            )
        return httpx.Response(200, content=b"invoice bytes")

    monkeypatch_config = {"folder_path": "Ledgewise/Invoices"}
    monkeypatch.setattr(
        provider_common,
        "get_company_connector",
        lambda *_args: (True, {"auth_method": "composio", **monkeypatch_config}),
    )
    result = onedrive.sync_onedrive_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["queued_count"] == 1
    assert "/root:/Ledgewise/Invoices:/children" in str(requests[0].url)


def test_google_drive_sync_uses_configured_folder_and_downloads_file(
    intake_setup, monkeypatch
):
    requests: list[httpx.Request] = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/files"):
            return httpx.Response(
                200, json={"files": [{"id": "file-1", "name": "invoice.pdf"}]}
            )
        return httpx.Response(200, content=b"invoice bytes")

    monkeypatch.setattr(
        provider_common,
        "get_company_connector",
        lambda *_args: (
            True,
            {"auth_method": "composio", "folder_id": "folder-1"},
        ),
    )
    result = google_drive.sync_google_drive_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["queued_count"] == 1
    assert requests[0].url.params["q"].endswith("'folder-1' in parents")
    assert requests[1].url.params["alt"] == "media"


def test_box_sync_downloads_file_from_root(intake_setup):
    requests: list[httpx.Request] = []

    def handler(request):
        requests.append(request)
        if request.url.path.endswith("/items"):
            return httpx.Response(
                200, json={"entries": [{"id": "file-1", "name": "invoice.pdf", "type": "file"}]}
            )
        return httpx.Response(200, content=b"invoice bytes")

    result = box.sync_box_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["queued_count"] == 1
    assert "/folders/0/items" in str(requests[0].url)
    assert intake_setup[0]["source_ref"] == "box:file-1"


def test_zoho_mail_sync_uses_inbox_and_downloads_attachments(intake_setup):
    def handler(request):
        path = request.url.path
        if path.endswith("/api/accounts"):
            return httpx.Response(200, json={"status": {"code": 200}, "data": [{"accountId": "account-1"}]})
        if path.endswith("/folders"):
            return httpx.Response(200, json={"status": {"code": 200}, "data": [{"folderId": "inbox-1", "folderType": "Inbox"}]})
        if path.endswith("/messages/view"):
            return httpx.Response(
                200,
                json={
                    "status": {"code": 200},
                    "data": [{"messageId": "message-1", "folderId": "inbox-1"}],
                },
            )
        if path.endswith("/attachmentinfo"):
            return httpx.Response(
                200,
                json={
                    "status": {"code": 200},
                    "data": {
                        "attachments": [
                            {
                                "attachmentName": "invoice.pdf",
                                "attachmentId": "attachment-1",
                                "attachmentSize": 13,
                            }
                        ]
                    },
                },
            )
        return httpx.Response(200, content=b"invoice bytes")

    result = zoho_mail.sync_zoho_mail_invoices(
        object(), uuid.uuid4(), transport=_client(handler)
    )

    assert result["ok"] is True
    assert result["queued_count"] == 1
    assert intake_setup[0]["source_ref"] == "zoho_mail:message-1:attachment-1"
