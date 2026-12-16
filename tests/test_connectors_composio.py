from __future__ import annotations

import uuid
from types import SimpleNamespace

import httpx
import pytest

from app.config import settings
from app.connectors.base import PermanentConnectorError
from app.connectors.composio_client import (
    COMPOSIO_PROVIDERS,
    create_composio_proxy_transport,
    is_composio_ready,
    verify_composio_connection,
)


def test_composio_provider_configs_are_mapped_and_ready(monkeypatch):
    monkeypatch.setattr(settings, "composio_api_key", "test-key")
    for config_attribute, _label, _toolkit in COMPOSIO_PROVIDERS.values():
        monkeypatch.setattr(settings, config_attribute, "ac_test")

    assert len(COMPOSIO_PROVIDERS) == 16
    assert all(is_composio_ready(provider) for provider in COMPOSIO_PROVIDERS)


def test_composio_readiness_rejects_connected_account_id_as_auth_config(monkeypatch):
    monkeypatch.setattr(settings, "composio_api_key", "test-key")
    monkeypatch.setattr(settings, "composio_auth_config_xero", "ca_not-an-auth-config")

    assert not is_composio_ready("xero")


def test_composio_proxy_uses_workspace_connection_and_does_not_forward_bearer(
    monkeypatch,
):
    company_id = uuid.uuid4()
    calls: list[dict[str, object]] = []
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda value: "ac_test-xero",
    )

    def proxy(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            status=200,
            data={"Connections": []},
            headers={"content-type": "application/json"},
            binary_data=None,
        )

    monkeypatch.setattr(
        "app.connectors.composio_client.get_composio_client",
        lambda: SimpleNamespace(tools=SimpleNamespace(proxy=proxy)),
    )
    transport = create_composio_proxy_transport(
        company_id=company_id,
        provider="xero",
        connector_config={
            "auth_method": "composio",
            "composio_provider": "xero",
            "auth_config_id": "ac_test-xero",
            "connected_account_id": "ca_account",
            "composio_user_id": f"company:{company_id}",
            "composio_status": "ACTIVE",
        },
    )

    with httpx.Client(transport=transport) as client:
        response = client.get(
            "https://api.xero.com/connections",
            headers={
                "Authorization": "Bearer must-not-leave-ledgewise",
                "Xero-tenant-id": "tenant-123",
            },
        )

    assert response.status_code == 200
    assert response.json() == {"Connections": []}
    assert len(calls) == 1
    assert calls[0]["connected_account_id"] == "ca_account"
    assert calls[0]["user_id"] == f"company:{company_id}"
    assert calls[0]["endpoint"] == "https://api.xero.com/connections"
    headers = {
        parameter["name"]: parameter["value"]
        for parameter in calls[0]["parameters"]
    }
    assert headers["xero-tenant-id"] == "tenant-123"
    assert "authorization" not in headers


def test_composio_proxy_blocks_unapproved_provider_hosts(monkeypatch):
    company_id = uuid.uuid4()
    proxy_calls = []
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda value: "ac_test-gmail",
    )
    monkeypatch.setattr(
        "app.connectors.composio_client.get_composio_client",
        lambda: SimpleNamespace(
            tools=SimpleNamespace(proxy=lambda **kwargs: proxy_calls.append(kwargs))
        ),
    )
    transport = create_composio_proxy_transport(
        company_id=company_id,
        provider="gmail",
        connector_config={
            "auth_method": "composio",
            "composio_provider": "gmail",
            "auth_config_id": "ac_test-gmail",
            "connected_account_id": "ca_account",
            "composio_user_id": f"company:{company_id}",
            "composio_status": "ACTIVE",
        },
    )

    with (
        httpx.Client(transport=transport) as client,
        pytest.raises(PermanentConnectorError, match="unapproved"),
    ):
        client.get("https://attacker.example/api")
    assert proxy_calls == []


def test_composio_proxy_allows_box_download_redirect_host(monkeypatch):
    company_id = uuid.uuid4()
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda value: "ac_test-box",
    )
    proxy_calls = []
    monkeypatch.setattr(
        "app.connectors.composio_client.get_composio_client",
        lambda: SimpleNamespace(
            tools=SimpleNamespace(
                proxy=lambda **kwargs: (
                    proxy_calls.append(kwargs)
                    or SimpleNamespace(
                        status=200,
                        data={"downloaded": True},
                        headers={"content-type": "application/json"},
                        binary_data=None,
                    )
                )
            )
        ),
    )
    transport = create_composio_proxy_transport(
        company_id=company_id,
        provider="box",
        connector_config={
            "auth_method": "composio",
            "composio_provider": "box",
            "auth_config_id": "ac_test-box",
            "connected_account_id": "ca_account",
            "composio_user_id": f"company:{company_id}",
            "composio_status": "ACTIVE",
        },
    )

    with httpx.Client(transport=transport) as client:
        response = client.get("https://dl.boxcloud.com/d/signed-download")

    assert response.status_code == 200
    assert proxy_calls[0]["endpoint"] == "https://dl.boxcloud.com/d/signed-download"


@pytest.mark.parametrize(
    "connector_config",
    [
        {},
        {
            "auth_method": "composio",
            "composio_provider": "gmail",
            "auth_config_id": "ac_test-gmail",
            "connected_account_id": "ca_account",
            "composio_user_id": "company:another-workspace",
            "composio_status": "ACTIVE",
        },
        {
            "auth_method": "composio",
            "composio_provider": "gmail",
            "auth_config_id": "ac_test-gmail",
            "connected_account_id": "ca_account",
            "composio_user_id": "company:{company_id}",
            "composio_status": "FAILED",
        },
    ],
)
def test_composio_proxy_rejects_missing_or_untrusted_connections(
    connector_config, monkeypatch
):
    company_id = uuid.uuid4()
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda value: "ac_test-gmail",
    )
    connector_config["composio_user_id"] = connector_config.get(
        "composio_user_id", f"company:{company_id}"
    ).replace("{company_id}", str(company_id))

    with pytest.raises(PermanentConnectorError):
        create_composio_proxy_transport(
            company_id=company_id,
            provider="gmail",
            connector_config=connector_config,
        )


def test_composio_connection_check_verifies_account_provider_and_workspace(
    monkeypatch,
):
    company_id = uuid.uuid4()
    provider = "gmail"
    auth_config_id = "ac_gmail"
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda value: auth_config_id,
    )
    monkeypatch.setattr(
        "app.connectors.composio_client.get_composio_client",
        lambda: SimpleNamespace(
            connected_accounts=SimpleNamespace(
                get=lambda **kwargs: SimpleNamespace(
                    status="ACTIVE",
                    user_id=f"company:{company_id}",
                    auth_config=SimpleNamespace(id=auth_config_id),
                    toolkit=SimpleNamespace(slug="gmail"),
                )
            )
        ),
    )

    result = verify_composio_connection(
        company_id=company_id,
        provider=provider,
        connector_config={
            "auth_method": "composio",
            "composio_provider": provider,
            "auth_config_id": auth_config_id,
            "connected_account_id": "ca_account",
            "composio_user_id": f"company:{company_id}",
        },
    )

    assert result["ok"] is True
    assert "Composio" in result["message"]


def test_get_composio_client_uses_bounded_timeout_and_caches(monkeypatch):
    from app.connectors import composio_client as cc

    cc.reset_composio_client_cache()
    created: list[dict] = []

    class _DummyComposio:
        def __init__(self, **kwargs):
            created.append(kwargs)

    monkeypatch.setattr(settings, "composio_api_key", "cmp_test_timeout_key")
    monkeypatch.setattr(cc, "Composio", _DummyComposio)

    c1 = cc.get_composio_client()
    c2 = cc.get_composio_client()
    assert c1 is c2
    assert len(created) == 1
    assert created[0]["timeout"] == cc.COMPOSIO_DEFAULT_TIMEOUT_SECONDS
    assert created[0]["max_retries"] == cc.COMPOSIO_DEFAULT_MAX_RETRIES
    cc.reset_composio_client_cache()


def test_verify_composio_connection_cached_skips_remote_until_live(monkeypatch):
    import time as _time

    from app.connectors.composio_client import verify_composio_connection_cached

    company_id = uuid.uuid4()
    provider = "slack"
    auth_config_id = "ac_slack_cache"
    monkeypatch.setattr(
        "app.connectors.composio_client.get_auth_config_id",
        lambda _p: auth_config_id,
    )

    remote_calls = 0

    def _remote_get(**_kwargs):
        nonlocal remote_calls
        remote_calls += 1
        return SimpleNamespace(
            status="ACTIVE",
            user_id=f"company:{company_id}",
            auth_config=SimpleNamespace(id=auth_config_id),
            toolkit=SimpleNamespace(slug="slack"),
        )

    monkeypatch.setattr(
        "app.connectors.composio_client.get_composio_client",
        lambda: SimpleNamespace(connected_accounts=SimpleNamespace(get=_remote_get)),
    )

    cfg = {
        "auth_method": "composio",
        "composio_provider": provider,
        "auth_config_id": auth_config_id,
        "connected_account_id": "ca_slack_cache",
        "composio_user_id": f"company:{company_id}",
        "composio_status": "ACTIVE",
        "composio_last_verified_at": int(_time.time()),
    }

    cached_res = verify_composio_connection_cached(
        company_id=company_id,
        provider=provider,
        connector_config=cfg,
        live=False,
    )
    assert cached_res["ok"] is True
    assert cached_res["cached"] is True
    assert remote_calls == 0

    live_res = verify_composio_connection_cached(
        company_id=company_id,
        provider=provider,
        connector_config=cfg,
        live=True,
    )
    assert live_res["ok"] is True
    assert live_res.get("cached") is not True
    assert remote_calls == 1
