"""Fernet encryption at rest and masking for company connector secrets."""

from __future__ import annotations

import base64
import hashlib
import logging
from typing import Any

from cryptography.fernet import Fernet, InvalidToken

from app.config import settings

logger = logging.getLogger("app.connectors.crypto")

_ENC_PREFIX = "enc:v1:"

SECRET_CONFIG_KEYS: frozenset[str] = frozenset(
    {
        "webhook_url",
        "shared_token",
        "client_secret",
        "api_key",
        "access_token",
        "refresh_token",
        "bot_token",
        "webhook_secret",
        "app_secret",
    }
)


def _get_fernet() -> Fernet:
    """Return a Fernet instance from CONNECTOR_ENCRYPTION_KEY or AUTH_SECRET."""
    explicit = (getattr(settings, "connector_encryption_key", "") or "").strip()
    if explicit:
        try:
            return Fernet(explicit.encode("ascii"))
        except Exception as exc:
            raise ValueError(
                "CONNECTOR_ENCRYPTION_KEY must be a valid 32-byte URL-safe base64 Fernet key."
            ) from exc

    digest = hashlib.sha256(
        b"ledgewise-connector-fernet:" + settings.auth_secret.encode("utf-8")
    ).digest()
    derived_key = base64.urlsafe_b64encode(digest)
    return Fernet(derived_key)


def is_encrypted(value: Any) -> bool:
    """Return True if a stored string already carries the encryption prefix."""
    return isinstance(value, str) and value.startswith(_ENC_PREFIX)


def encrypt_secret(value: str) -> str:
    """Encrypt a plaintext secret unless empty or already encrypted."""
    cleaned = (value or "").strip()
    if not cleaned:
        return ""
    if is_encrypted(cleaned):
        return cleaned
    token = _get_fernet().encrypt(cleaned.encode("utf-8")).decode("ascii")
    return f"{_ENC_PREFIX}{token}"


def decrypt_secret(value: str) -> str:
    """Decrypt an `enc:v1:` secret, passing through legacy plaintext values."""
    if not isinstance(value, str) or not value:
        return ""
    if not is_encrypted(value):
        return value
    raw_token = value[len(_ENC_PREFIX) :]
    try:
        return _get_fernet().decrypt(raw_token.encode("ascii")).decode("utf-8")
    except InvalidToken:
        logger.warning(
            "Failed to decrypt connector secret; check CONNECTOR_ENCRYPTION_KEY/AUTH_SECRET."
        )
        return ""


def encrypt_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of `config` with all secret keys Fernet-encrypted."""
    if not config:
        return {}
    out: dict[str, Any] = {}
    for key, val in config.items():
        if key in SECRET_CONFIG_KEYS and isinstance(val, str):
            stripped = val.strip()
            if stripped.startswith("••••"):
                continue
            out[key] = encrypt_secret(stripped) if stripped else ""
        else:
            out[key] = val
    return out


def decrypt_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Return a copy of `config` with all secret keys decrypted."""
    if not config:
        return {}
    out: dict[str, Any] = {}
    for key, val in config.items():
        if key in SECRET_CONFIG_KEYS and isinstance(val, str):
            out[key] = decrypt_secret(val)
        else:
            out[key] = val
    return out


def mask_config(config: dict[str, Any] | None) -> dict[str, Any]:
    """Decrypt secrets in memory and return a UI-safe masked copy (`••••tail`)."""
    decrypted = decrypt_config(config)
    masked: dict[str, Any] = {}
    for key, val in decrypted.items():
        if key in SECRET_CONFIG_KEYS and isinstance(val, str) and val:
            tail = val[-4:] if len(val) > 4 else ""
            masked[key] = f"••••{tail}"
        else:
            masked[key] = val
    return masked
