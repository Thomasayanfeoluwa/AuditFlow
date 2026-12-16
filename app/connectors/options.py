"""Fetch friendly destination and source choices from Composio-connected providers."""

from __future__ import annotations

import uuid
from typing import Any
from urllib.parse import quote

import httpx
from sqlalchemy.orm import Session

from app.connectors.base import (
    PermanentConnectorError,
    TransientConnectorError,
    get_company_connector,
    raise_for_http_status,
)
from app.connectors.composio_client import COMPOSIO_PROVIDER_HOSTS, COMPOSIO_PROVIDERS
from app.connectors.provider_common import create_provider_client

_ZOHO_MAIL_DOMAINS: list[dict[str, str]] = [
    {"value": "mail.zoho.com", "label": "Zoho US (mail.zoho.com)"},
    {"value": "mail.zoho.eu", "label": "Zoho Europe (mail.zoho.eu)"},
    {"value": "mail.zoho.in", "label": "Zoho India (mail.zoho.in)"},
    {"value": "mail.zoho.com.au", "label": "Zoho Australia (mail.zoho.com.au)"},
    {"value": "mail.zoho.jp", "label": "Zoho Japan (mail.zoho.jp)"},
    {"value": "mail.zoho.ca", "label": "Zoho Canada (mail.zoho.ca)"},
    {"value": "mail.zoho.sa", "label": "Zoho Saudi Arabia (mail.zoho.sa)"},
]

_ZOHO_BOOKS_DOMAINS: list[dict[str, str]] = [
    {"value": "www.zohoapis.com", "label": "Zoho Books US (www.zohoapis.com)"},
    {"value": "www.zohoapis.eu", "label": "Zoho Books Europe (www.zohoapis.eu)"},
    {"value": "www.zohoapis.in", "label": "Zoho Books India (www.zohoapis.in)"},
    {"value": "www.zohoapis.com.au", "label": "Zoho Books Australia (www.zohoapis.com.au)"},
    {"value": "www.zohoapis.jp", "label": "Zoho Books Japan (www.zohoapis.jp)"},
    {"value": "www.zohoapis.ca", "label": "Zoho Books Canada (www.zohoapis.ca)"},
    {"value": "www.zohoapis.sa", "label": "Zoho Books Saudi Arabia (www.zohoapis.sa)"},
]


def _field(
    key: str,
    label: str,
    options: list[dict[str, str]],
    *,
    required: bool = True,
    blocker: str | None = None,
    hint: str | None = None,
    selected: str | None = None,
) -> dict[str, Any]:
    return {
        "key": key,
        "label": label,
        "required": required,
        "options": options,
        "blocker": blocker,
        "hint": hint,
        "selected": selected,
    }


def _notion_page_title(page: dict[str, Any]) -> str:
    props = page.get("properties") or {}
    if isinstance(props, dict):
        for prop in props.values():
            if isinstance(prop, dict) and prop.get("type") == "title":
                parts = prop.get("title") or []
                text = "".join(
                    str(item.get("plain_text") or "")
                    for item in parts
                    if isinstance(item, dict)
                ).strip()
                if text:
                    return text
    page_id = str(page.get("id") or "")
    return f"Untitled page ({page_id[:8]})" if page_id else "Untitled page"


def _error_result(provider: str, message: str) -> dict[str, Any]:
    return {
        "ok": False,
        "provider": provider,
        "blocker": message,
        "fields": [],
    }


def fetch_connector_options(
    db: Session,
    company_id: uuid.UUID | None,
    provider: str,
    *,
    selection: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> dict[str, Any]:
    """Return dropdown choices for a Composio-connected provider, or an exact blocker."""
    clean_provider = (provider or "").strip().lower()
    if clean_provider not in COMPOSIO_PROVIDERS:
        return _error_result(
            clean_provider,
            f"Friendly choice loading is not supported for '{clean_provider}'.",
        )

    if clean_provider in {"gmail", "outlook", "sheets"}:
        return {
            "ok": True,
            "provider": clean_provider,
            "blocker": None,
            "fields": [],
        }

    enabled, stored_cfg = get_company_connector(db, company_id, clean_provider)
    if not enabled or str(stored_cfg.get("auth_method") or "").lower() != "composio":
        label = COMPOSIO_PROVIDERS[clean_provider][1]
        return _error_result(
            clean_provider,
            f"Connect {label} through Composio first before loading available choices.",
        )

    sel = {
        k: str(v).strip()
        for k, v in (selection or {}).items()
        if v is not None and str(v).strip()
    }
    effective = {**{k: str(v).strip() for k, v in stored_cfg.items() if v is not None}, **sel}

    try:
        _, client = create_provider_client(
            db, company_id, clean_provider, transport=transport, timeout=10.0
        )
    except PermanentConnectorError as exc:
        return _error_result(clean_provider, str(exc))

    try:
        with client:
            if clean_provider == "slack":
                resp = client.get(
                    "https://slack.com/api/conversations.list",
                    params={
                        "types": "public_channel,private_channel",
                        "exclude_archived": "true",
                        "limit": 200,
                    },
                )
                raise_for_http_status(resp, "Slack channels list")
                data = resp.json() or {}
                if not data.get("ok"):
                    err = str(data.get("error") or "unknown_error")
                    return _error_result(
                        clean_provider,
                        f"Slack could not list channels ({err}). Ensure channel read scopes are approved and reconnect.",
                    )
                channels = [
                    {
                        "value": str(ch["id"]),
                        "label": f"#{ch.get('name', ch['id'])}"
                        + (" (private)" if ch.get("is_private") else ""),
                    }
                    for ch in data.get("channels") or []
                    if ch.get("id")
                ]
                blocker = (
                    None
                    if channels
                    else "Slack returned no accessible channels. Invite the app or create a channel first."
                )
                return {
                    "ok": blocker is None,
                    "provider": clean_provider,
                    "blocker": blocker,
                    "fields": [
                        _field(
                            "channel_id",
                            "Slack Channel",
                            channels,
                            required=True,
                            blocker=blocker,
                        )
                    ],
                }

            if clean_provider == "teams":
                teams_resp = client.get(
                    "https://graph.microsoft.com/v1.0/me/joinedTeams"
                )
                body_lower = teams_resp.text.lower()
                if "no valid license" in body_lower or "valid license" in body_lower:
                    return _error_result(
                        clean_provider,
                        "Microsoft Teams requires a work or school account with an active Microsoft 365 Teams license. Personal accounts (@outlook/@hotmail/@live) cannot access Teams APIs.",
                    )
                if teams_resp.status_code in (401, 403):
                    return _error_result(
                        clean_provider,
                        f"Microsoft Teams authorization failed (HTTP {teams_resp.status_code}). Disconnect and reconnect with a work or school Microsoft 365 account that has Teams permissions.",
                    )
                raise_for_http_status(teams_resp, "Microsoft Teams list")
                team_opts = [
                    {
                        "value": str(t["id"]),
                        "label": str(t.get("displayName") or t["id"]),
                    }
                    for t in (teams_resp.json() or {}).get("value") or []
                    if t.get("id")
                ]
                team_blocker = (
                    None
                    if team_opts
                    else "No joined Microsoft Teams were found for this account."
                )
                selected_team = effective.get("team_id") or (
                    team_opts[0]["value"] if len(team_opts) == 1 else ""
                )
                channel_opts: list[dict[str, str]] = []
                chan_blocker: str | None = None
                if not selected_team:
                    chan_blocker = "Select a Microsoft Team first to load its channels."
                else:
                    chan_resp = client.get(
                        f"https://graph.microsoft.com/v1.0/teams/{quote(selected_team, safe='')}/channels"
                    )
                    raise_for_http_status(chan_resp, "Microsoft Teams channels")
                    channel_opts = [
                        {
                            "value": str(c["id"]),
                            "label": str(c.get("displayName") or c["id"]),
                        }
                        for c in (chan_resp.json() or {}).get("value") or []
                        if c.get("id")
                    ]
                    if not channel_opts:
                        chan_blocker = "The selected Microsoft Team has no accessible channels."
                return {
                    "ok": team_blocker is None and chan_blocker is None,
                    "provider": clean_provider,
                    "blocker": team_blocker,
                    "fields": [
                        _field(
                            "team_id",
                            "Microsoft Team",
                            team_opts,
                            required=True,
                            blocker=team_blocker,
                            selected=selected_team or None,
                        ),
                        _field(
                            "channel_id",
                            "Teams Channel",
                            channel_opts,
                            required=True,
                            blocker=chan_blocker,
                        ),
                    ],
                }

            if clean_provider == "notion":
                resp = client.post(
                    "https://api.notion.com/v1/search",
                    headers={"Notion-Version": "2022-06-28"},
                    json={
                        "filter": {"property": "object", "value": "page"},
                        "page_size": 50,
                    },
                )
                raise_for_http_status(resp, "Notion pages search")
                pages = [
                    {
                        "value": str(p["id"]),
                        "label": _notion_page_title(p),
                    }
                    for p in (resp.json() or {}).get("results") or []
                    if p.get("id")
                ]
                blocker = (
                    None
                    if pages
                    else "No Notion pages are shared with this integration. Reconnect Notion and select at least one parent page."
                )
                return {
                    "ok": blocker is None,
                    "provider": clean_provider,
                    "blocker": blocker,
                    "fields": [
                        _field(
                            "parent_page_id",
                            "Notion Parent Page",
                            pages,
                            required=True,
                            blocker=blocker,
                        )
                    ],
                }

            if clean_provider == "airtable":
                bases_resp = client.get("https://api.airtable.com/v0/meta/bases")
                raise_for_http_status(bases_resp, "Airtable bases list")
                base_opts = [
                    {"value": str(b["id"]), "label": str(b.get("name") or b["id"])}
                    for b in (bases_resp.json() or {}).get("bases") or []
                    if b.get("id")
                ]
                if not base_opts:
                    return _error_result(
                        clean_provider,
                        "No Airtable bases found. Create a base in Airtable, or click Disconnect and Reconnect while granting access to your workspace/bases.",
                    )
                base_blocker = None
                selected_base = effective.get("base_id") or (
                    base_opts[0]["value"] if len(base_opts) == 1 else ""
                )
                table_opts: list[dict[str, str]] = []
                table_blocker: str | None = None
                table_hint: str | None = None
                if not selected_base:
                    table_blocker = "Select an Airtable base first to load its tables."
                else:
                    tables_resp = client.get(
                        f"https://api.airtable.com/v0/meta/bases/{quote(selected_base, safe='')}/tables"
                    )
                    raise_for_http_status(tables_resp, "Airtable tables list")
                    raw_tables = (tables_resp.json() or {}).get("tables") or []
                    for tbl in raw_tables:
                        if not tbl.get("id"):
                            continue
                        field_names = {
                            str(f.get("name") or "")
                            for f in tbl.get("fields") or []
                            if isinstance(f, dict)
                        }
                        has_id_field = "Ledgewise Record ID" in field_names
                        suffix = "" if has_id_field else " (add 'Ledgewise Record ID' field)"
                        table_opts.append(
                            {
                                "value": str(tbl["id"]),
                                "label": f"{tbl.get('name') or tbl['id']}{suffix}",
                            }
                        )
                    if not table_opts:
                        table_blocker = "The selected Airtable base contains no tables."
                    else:
                        table_hint = "Selected table must include an 'Ledgewise Record ID' field for duplicate checks."
                return {
                    "ok": base_blocker is None and table_blocker is None,
                    "provider": clean_provider,
                    "blocker": base_blocker,
                    "fields": [
                        _field(
                            "base_id",
                            "Airtable Base",
                            base_opts,
                            required=True,
                            blocker=base_blocker,
                            selected=selected_base or None,
                        ),
                        _field(
                            "table_id",
                            "Airtable Table",
                            table_opts,
                            required=True,
                            blocker=table_blocker,
                            hint=table_hint,
                        ),
                    ],
                }

            if clean_provider == "google_drive":
                resp = client.get(
                    "https://www.googleapis.com/drive/v3/files",
                    params={
                        "q": "mimeType = 'application/vnd.google-apps.folder' and trashed = false",
                        "pageSize": 100,
                        "fields": "files(id,name)",
                        "orderBy": "name",
                    },
                )
                raise_for_http_status(resp, "Google Drive folders")
                folders = [{"value": "", "label": "All accessible Drive files"}]
                folders.extend(
                    {
                        "value": str(f["id"]),
                        "label": str(f.get("name") or f["id"]),
                    }
                    for f in (resp.json() or {}).get("files") or []
                    if f.get("id")
                )
                return {
                    "ok": True,
                    "provider": clean_provider,
                    "blocker": None,
                    "fields": [
                        _field(
                            "folder_id",
                            "Drive Source Folder",
                            folders,
                            required=False,
                        )
                    ],
                }

            if clean_provider == "box":
                resp = client.get(
                    "https://api.box.com/2.0/folders/0/items",
                    params={"limit": 100, "fields": "id,name,type"},
                )
                raise_for_http_status(resp, "Box root folders")
                folders = [{"value": "0", "label": "Box Root Folder (All Files)"}]
                folders.extend(
                    {
                        "value": str(item["id"]),
                        "label": str(item.get("name") or item["id"]),
                    }
                    for item in (resp.json() or {}).get("entries") or []
                    if item.get("type") == "folder" and item.get("id")
                )
                return {
                    "ok": True,
                    "provider": clean_provider,
                    "blocker": None,
                    "fields": [
                        _field(
                            "folder_id",
                            "Box Source Folder",
                            folders,
                            required=False,
                        )
                    ],
                }

            if clean_provider == "onedrive":
                resp = client.get(
                    "https://graph.microsoft.com/v1.0/me/drive/root/children",
                    params={"$top": 100},
                )
                raise_for_http_status(resp, "OneDrive root folders")
                folders = [{"value": "", "label": "OneDrive Root"}]
                folders.extend(
                    {
                        "value": str(item["name"]),
                        "label": str(item["name"]),
                    }
                    for item in (resp.json() or {}).get("value") or []
                    if "folder" in item and item.get("name")
                )
                return {
                    "ok": True,
                    "provider": clean_provider,
                    "blocker": None,
                    "fields": [
                        _field(
                            "folder_path",
                            "OneDrive Source Folder",
                            folders,
                            required=False,
                        )
                    ],
                }

            if clean_provider == "dropbox":
                resp = client.post(
                    "https://api.dropboxapi.com/2/files/list_folder",
                    json={"path": "", "recursive": False, "limit": 100},
                )
                raise_for_http_status(resp, "Dropbox root folders")
                folders = [{"value": "", "label": "Dropbox Root (/)"}]
                folders.extend(
                    {
                        "value": str(
                            item.get("path_display") or item.get("path_lower") or ""
                        ),
                        "label": str(
                            item.get("path_display") or item.get("name") or ""
                        ),
                    }
                    for item in (resp.json() or {}).get("entries") or []
                    if item.get(".tag") == "folder"
                    and (item.get("path_display") or item.get("path_lower"))
                )
                return {
                    "ok": True,
                    "provider": clean_provider,
                    "blocker": None,
                    "fields": [
                        _field(
                            "folder_path",
                            "Dropbox Source Folder",
                            folders,
                            required=False,
                        )
                    ],
                }

            if clean_provider == "zoho_mail":
                explicit_domain = (sel.get("api_domain") or "").lower()
                configured_domain = (effective.get("api_domain") or "").lower()
                all_mail_domains = [d["value"] for d in _ZOHO_MAIL_DOMAINS]
                if explicit_domain in COMPOSIO_PROVIDER_HOSTS["zoho_mail"]:
                    domains_to_try = [explicit_domain]
                else:
                    domains_to_try = []
                    if configured_domain in COMPOSIO_PROVIDER_HOSTS["zoho_mail"]:
                        domains_to_try.append(configured_domain)
                    for d in all_mail_domains:
                        if d not in domains_to_try:
                            domains_to_try.append(d)

                accounts: list[dict[str, Any]] = []
                active_domain = domains_to_try[0]
                last_status: int | None = None
                saw_500 = False
                for d in domains_to_try:
                    base = f"https://{d}/api"
                    try:
                        acc_resp = client.get(f"{base}/accounts")
                        last_status = acc_resp.status_code
                        if acc_resp.status_code >= 500:
                            saw_500 = True
                            continue
                        if acc_resp.status_code == 200:
                            body = acc_resp.json() or {}
                            zoho_status = int(((body.get("status") or {}).get("code")) or 200)
                            if zoho_status >= 500:
                                saw_500 = True
                                continue
                            data = body.get("data") or []
                            if data:
                                accounts = data
                                active_domain = d
                                break
                    except Exception:
                        continue

                acc_opts = [
                    {
                        "value": str(a["accountId"]),
                        "label": str(
                            a.get("primaryEmailAddress")
                            or a.get("accountDisplayName")
                            or a["accountId"]
                        ),
                    }
                    for a in accounts
                    if a.get("accountId")
                ]
                if acc_opts:
                    acc_blocker = None
                elif saw_500:
                    acc_blocker = (
                        "Zoho Mail returned HTTP 500 (Internal Error). Ensure your Zoho account "
                        "has an active Zoho Mail mailbox initialized and check your Zoho region."
                    )
                elif last_status in (401, 403):
                    acc_blocker = f"Zoho Mail authorization failed (HTTP {last_status}). Disconnect and reconnect Zoho Mail."
                else:
                    acc_blocker = "No Zoho Mail accounts were found. Verify that your Zoho account has an active Zoho Mail mailbox configured."

                selected_acc = effective.get("account_id") or (
                    acc_opts[0]["value"] if len(acc_opts) == 1 else ""
                )
                folder_opts: list[dict[str, str]] = []
                if selected_acc and acc_opts:
                    base = f"https://{active_domain}/api"
                    try:
                        fld_resp = client.get(
                            f"{base}/accounts/{quote(selected_acc, safe='')}/folders"
                        )
                        if fld_resp.status_code == 200:
                            folder_opts = [
                                {
                                    "value": str(f["folderId"]),
                                    "label": str(f.get("folderName") or f.get("folderType") or f["folderId"]),
                                }
                                for f in (fld_resp.json() or {}).get("data") or []
                                if f.get("folderId")
                            ]
                    except Exception:
                        pass
                selected_domain = (
                    active_domain
                    if acc_opts
                    else (explicit_domain or configured_domain or None)
                )
                return {
                    "ok": acc_blocker is None,
                    "provider": clean_provider,
                    "blocker": acc_blocker,
                    "fields": [
                        _field(
                            "api_domain",
                            "Zoho Mail Region",
                            _ZOHO_MAIL_DOMAINS,
                            required=False,
                            selected=selected_domain,
                        ),
                        _field(
                            "account_id",
                            "Mailbox Account",
                            acc_opts,
                            required=len(acc_opts) > 1,
                            blocker=acc_blocker,
                            selected=selected_acc or None,
                        ),
                        _field(
                            "folder_id",
                            "Mail Folder",
                            folder_opts,
                            required=False,
                        ),
                    ],
                }

            if clean_provider == "zoho_books":
                explicit_domain = (sel.get("api_domain") or "").lower()
                configured_domain = (effective.get("api_domain") or "").lower()
                all_books_domains = [d["value"] for d in _ZOHO_BOOKS_DOMAINS]
                if explicit_domain in COMPOSIO_PROVIDER_HOSTS["zoho_books"]:
                    domains_to_try = [explicit_domain]
                else:
                    domains_to_try = []
                    if configured_domain in COMPOSIO_PROVIDER_HOSTS["zoho_books"]:
                        domains_to_try.append(configured_domain)
                    for d in all_books_domains:
                        if d not in domains_to_try:
                            domains_to_try.append(d)

                org_opts: list[dict[str, str]] = []
                active_domain = domains_to_try[0]
                last_status: int | None = None
                last_msg: str | None = None
                for d in domains_to_try:
                    base = f"https://{d}/books/v3"
                    try:
                        org_resp = client.get(f"{base}/organizations")
                        last_status = org_resp.status_code
                        if org_resp.status_code == 200:
                            body = org_resp.json() or {}
                            if int(body.get("code") or 0) != 0:
                                last_msg = str(body.get("message") or "")
                                continue
                            orgs = body.get("organizations") or []
                            if orgs:
                                org_opts = [
                                    {
                                        "value": str(o["organization_id"]),
                                        "label": str(o.get("name") or o["organization_id"]),
                                    }
                                    for o in orgs
                                    if o.get("organization_id")
                                ]
                                active_domain = d
                                break
                    except Exception:
                        continue

                if org_opts:
                    org_blocker = None
                elif last_status in (401, 403):
                    org_blocker = f"Zoho Books authorization failed (HTTP {last_status}). Disconnect and reconnect Zoho Books."
                elif last_msg:
                    org_blocker = f"Zoho Books could not load organizations ({last_msg}). Select your Zoho region or verify your Zoho Books organization."
                else:
                    org_blocker = "No Zoho Books organizations found. Ensure you have created an organization in Zoho Books, or select your country region."

                selected_org = effective.get("organization_id") or (
                    org_opts[0]["value"] if len(org_opts) == 1 else ""
                )
                acct_opts: list[dict[str, str]] = []
                acct_blocker: str | None = None
                if selected_org and org_opts:
                    base = f"https://{active_domain}/books/v3"
                    try:
                        acct_resp = client.get(
                            f"{base}/chartofaccounts",
                            params={"organization_id": selected_org, "filter_by": "AccountType.Expense"},
                        )
                        if acct_resp.status_code == 200:
                            acct_opts = [
                                {
                                    "value": str(a["account_id"]),
                                    "label": str(a.get("account_name") or a["account_id"]),
                                }
                                for a in (acct_resp.json() or {}).get("chartofaccounts") or []
                                if a.get("account_id")
                            ]
                            if not acct_opts:
                                acct_blocker = "No expense accounts found in this Zoho Books organization."
                        else:
                            acct_blocker = f"Zoho Books expense accounts returned HTTP {acct_resp.status_code}."
                    except Exception:
                        acct_blocker = "Could not load Zoho Books expense accounts."
                elif not org_opts:
                    acct_blocker = "Select or create a Zoho Books organization first."

                selected_domain = (
                    active_domain
                    if org_opts
                    else (explicit_domain or configured_domain or None)
                )
                return {
                    "ok": org_blocker is None and acct_blocker is None,
                    "provider": clean_provider,
                    "blocker": org_blocker,
                    "fields": [
                        _field(
                            "api_domain",
                            "Zoho Books Region",
                            _ZOHO_BOOKS_DOMAINS,
                            required=False,
                            selected=selected_domain,
                        ),
                        _field(
                            "organization_id",
                            "Zoho Books Organization",
                            org_opts,
                            required=True,
                            blocker=org_blocker,
                            selected=selected_org or None,
                        ),
                        _field(
                            "account_id",
                            "Expense Account",
                            acct_opts,
                            required=True,
                            blocker=acct_blocker,
                        ),
                    ],
                }

            if clean_provider == "freshbooks":
                me_resp = client.get("https://api.freshbooks.com/auth/api/v1/users/me")
                raise_for_http_status(me_resp, "FreshBooks profile")
                me_body = (me_resp.json() or {}).get("response") or {}
                memberships = me_body.get("business_memberships") or []
                biz_opts: list[dict[str, str]] = []
                seen_acc: set[str] = set()
                for m in memberships:
                    biz = (m or {}).get("business") or {}
                    acc_id = str(biz.get("account_id") or "").strip()
                    if not acc_id or acc_id in seen_acc:
                        continue
                    seen_acc.add(acc_id)
                    biz_opts.append({"value": acc_id, "label": str(biz.get("name") or acc_id)})

                biz_blocker = None if biz_opts else "No FreshBooks business accounts found."
                selected_acc = effective.get("account_id") or (biz_opts[0]["value"] if len(biz_opts) == 1 else "")
                cat_opts: list[dict[str, str]] = []
                cat_blocker: str | None = None
                cat_hint: str | None = None

                if selected_acc:
                    try:
                        cat_resp = client.get(
                            f"https://api.freshbooks.com/accounting/account/{quote(selected_acc, safe='')}/expenses/categories",
                            params={"per_page": 100},
                        )
                        if cat_resp.status_code == 200:
                            cat_res = ((cat_resp.json() or {}).get("response") or {}).get("result") or {}
                            cat_opts = [
                                {
                                    "value": str(c.get("categoryid") or c.get("id")),
                                    "label": str(c.get("category") or c.get("categoryid")),
                                }
                                for c in cat_res.get("categories") or []
                                if (c.get("categoryid") or c.get("id"))
                            ]
                        elif cat_resp.status_code == 403 or "insufficient_scope" in cat_resp.text.lower():
                            cat_blocker = (
                                "Expense categories could not be loaded (missing 'user:expenses:read' scope). "
                                "Add 'user:expenses:read' and bill/expense write scopes in your Composio FreshBooks Auth Config, then Disconnect and Reconnect."
                            )
                            cat_hint = "FreshBooks requires an expense category when pushing bills or expenses."
                        else:
                            cat_blocker = f"FreshBooks categories returned HTTP {cat_resp.status_code}."
                    except Exception:
                        cat_hint = "Could not load expense categories from FreshBooks."

                doc_types = [
                    {"value": "bill", "label": "Unpaid Bill (Recommended)"},
                    {"value": "expense", "label": "Expense"},
                ]
                return {
                    "ok": biz_blocker is None,
                    "provider": clean_provider,
                    "blocker": biz_blocker,
                    "fields": [
                        _field(
                            "account_id",
                            "FreshBooks Business Account",
                            biz_opts,
                            required=True,
                            blocker=biz_blocker,
                            selected=selected_acc or None,
                        ),
                        _field(
                            "category_id",
                            "Expense Category",
                            cat_opts,
                            required=False,
                            blocker=cat_blocker,
                            hint=cat_hint,
                        ),
                        _field(
                            "document_type",
                            "Document Type",
                            doc_types,
                            required=False,
                            selected=effective.get("document_type") or "bill",
                        ),
                    ],
                }

            if clean_provider == "quickbooks":
                realm_id = str(effective.get("realm_id") or "").strip()
                if not realm_id:
                    return _error_result(
                        clean_provider,
                        "QuickBooks company realm ID is missing. Reconnect QuickBooks.",
                    )
                explicit_env = (sel.get("environment") or "").lower()
                configured_env = str(effective.get("environment") or "sandbox").lower()
                if explicit_env in {"sandbox", "production"}:
                    candidate_envs = [explicit_env]
                else:
                    candidate_envs = (
                        ["production", "sandbox"]
                        if configured_env == "production"
                        else ["sandbox", "production"]
                    )
                accounts: list[dict[str, Any]] = []
                matched_env: str | None = None
                last_error_resp: httpx.Response | None = None
                last_exc: Exception | None = None
                for cand_env in candidate_envs:
                    base = (
                        "https://quickbooks.api.intuit.com/v3/company"
                        if cand_env == "production"
                        else "https://sandbox-quickbooks.api.intuit.com/v3/company"
                    )
                    try:
                        resp = client.get(
                            f"{base}/{quote(realm_id, safe='')}/query",
                            headers={"Accept": "application/json"},
                            params={
                                "query": "SELECT * FROM Account WHERE AccountType IN ('Expense', 'Cost of Goods Sold', 'Other Expense')",
                                "minorversion": "70",
                            },
                        )
                        if resp.status_code == 200:
                            accounts = ((resp.json() or {}).get("QueryResponse") or {}).get("Account") or []
                            matched_env = cand_env
                            break
                        last_error_resp = resp
                    except Exception as exc:
                        last_exc = exc
                        continue

                if matched_env is None:
                    if last_error_resp is not None:
                        body_lower = last_error_resp.text.lower()
                        if (
                            last_error_resp.status_code in (401, 403)
                            or "authorizationfault" in body_lower
                            or '"code": "120"' in body_lower
                            or '"code":"120"' in body_lower
                        ):
                            return _error_result(
                                clean_provider,
                                "QuickBooks authorization failed (HTTP 401 / code 120). Verify that your QuickBooks Environment (Sandbox vs. Production) matches the company you authorized, or disconnect and reconnect QuickBooks.",
                            )
                        raise_for_http_status(last_error_resp, "QuickBooks accounts")
                    if last_exc is not None:
                        return _error_result(
                            clean_provider,
                            f"QuickBooks connection check failed: {last_exc}",
                        )
                    return _error_result(
                        clean_provider,
                        "Could not connect to QuickBooks Online.",
                    )

                opts = [
                    {"value": str(a["Id"]), "label": str(a.get("Name") or a["Id"])}
                    for a in accounts
                    if a.get("Id")
                ]
                env_opts = [
                    {"value": "sandbox", "label": "Sandbox (Developer Test Company)"},
                    {"value": "production", "label": "Production (Live Company)"},
                ]
                return {
                    "ok": True,
                    "provider": clean_provider,
                    "blocker": None,
                    "fields": [
                        _field(
                            "account_ref",
                            "Default Expense Account",
                            opts,
                            required=False,
                            hint=None if opts else "No expense accounts returned; default account 1 will be used unless overridden.",
                        ),
                        _field(
                            "environment",
                            "QuickBooks Environment",
                            env_opts,
                            required=True,
                            selected=matched_env,
                        ),
                    ],
                }

            if clean_provider == "xero":
                conn_resp = client.get("https://api.xero.com/connections")
                raise_for_http_status(conn_resp, "Xero connections")
                conns = conn_resp.json() or []
                org_opts = [
                    {
                        "value": str(c["tenantId"]),
                        "label": str(c.get("tenantName") or c["tenantId"]),
                    }
                    for c in conns
                    if isinstance(c, dict) and c.get("tenantId")
                ]
                selected_tenant = effective.get("tenant_id") or (
                    org_opts[0]["value"] if org_opts else ""
                )
                acct_opts: list[dict[str, str]] = []
                tax_opts: list[dict[str, str]] = []
                xero_blocker: str | None = None
                if not selected_tenant:
                    xero_blocker = "Xero did not return an active organization. Reconnect Xero."
                else:
                    hdrs = {
                        "Xero-tenant-id": selected_tenant,
                        "Accept": "application/json",
                    }
                    try:
                        accts_resp = client.get(
                            "https://api.xero.com/api.xro/2.0/Accounts",
                            headers=hdrs,
                            params={"where": 'Class=="EXPENSE"'},
                        )
                        if accts_resp.status_code == 200:
                            acct_opts = [
                                {
                                    "value": str(a["Code"]),
                                    "label": f"{a['Code']} — {a.get('Name') or a['Code']}",
                                }
                                for a in (accts_resp.json() or {}).get("Accounts") or []
                                if a.get("Code")
                            ]
                        tax_resp = client.get(
                            "https://api.xero.com/api.xro/2.0/TaxRates",
                            headers=hdrs,
                        )
                        if tax_resp.status_code == 200:
                            tax_opts = [
                                {
                                    "value": str(t["TaxType"]),
                                    "label": str(t.get("Name") or t["TaxType"]),
                                }
                                for t in (tax_resp.json() or {}).get("TaxRates") or []
                                if t.get("TaxType")
                            ]
                    except Exception:
                        pass
                return {
                    "ok": xero_blocker is None,
                    "provider": clean_provider,
                    "blocker": xero_blocker,
                    "fields": [
                        _field(
                            "tenant_id",
                            "Xero Organisation",
                            org_opts,
                            required=True,
                            blocker=xero_blocker,
                        ),
                        _field(
                            "account_code",
                            "Default Expense Account",
                            acct_opts,
                            required=False,
                        ),
                        _field(
                            "tax_type",
                            "Default Tax Rate",
                            tax_opts,
                            required=False,
                        ),
                    ],
                }
    except (
        PermanentConnectorError,
        TransientConnectorError,
        httpx.HTTPError,
        ValueError,
    ) as exc:
        msg = str(exc)
        if "requires a valid license" in msg:
            msg = "Microsoft Teams requires a work or school account with an active Microsoft 365 Teams license (personal @outlook/@hotmail accounts cannot access Teams APIs)."
        elif "insufficient_scope" in msg and "user:expenses:read" in msg:
            msg = "FreshBooks connection is missing the 'user:expenses:read' scope. Update your FreshBooks Auth Config in Composio to include expense scopes and reconnect."
        elif "AuthorizationFailure" in msg or "code\": \"120\"" in msg:
            msg = "QuickBooks authorization failed. Verify that your connected company matches your environment (sandbox vs. production)."
        elif "Zoho Mail accounts returned HTTP 500" in msg:
            msg = "Zoho Mail returned an internal error. Verify your Zoho data center region (US, EU, IN, AU, etc.) or ensure your mailbox is initialized in Zoho."
        return _error_result(clean_provider, msg)

    return _error_result(
        clean_provider,
        f"Friendly choice loading is not supported for '{clean_provider}'.",
    )
