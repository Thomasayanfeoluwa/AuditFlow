"""Authentication and role helpers.

Local development uses seeded demo users with HMAC-signed bearer tokens.
Production deployments swap or layer Cognito JWT verification cleanly here.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from enum import StrEnum
from typing import Annotated

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import settings


class Role(StrEnum):
    uploader = "uploader"
    reviewer = "reviewer"
    admin = "admin"


_ROLE_LEVEL: dict[Role, int] = {
    Role.uploader: 1,
    Role.reviewer: 2,
    Role.admin: 3,
}


class User(BaseModel):
    id: str
    email: str
    name: str
    role: Role


# Seeded demo accounts (local development & showcase only)
_DEMO_USERS: dict[str, tuple[User, str]] = {
    "amara@auditflow.demo": (
        User(
            id="user-admin-1",
            email="amara@auditflow.demo",
            name="Amara Okafor",
            role=Role.admin,
        ),
        "admin123",
    ),
    "daniel@auditflow.demo": (
        User(
            id="user-reviewer-1",
            email="daniel@auditflow.demo",
            name="Daniel Mensah",
            role=Role.reviewer,
        ),
        "reviewer123",
    ),
    "grace@auditflow.demo": (
        User(
            id="user-uploader-1",
            email="grace@auditflow.demo",
            name="Grace Bello",
            role=Role.uploader,
        ),
        "uploader123",
    ),
}


_bearer_scheme = HTTPBearer(auto_error=False)


def list_demo_users() -> list[User]:
    """Return seeded demo users (without passwords) for Settings/Admin view."""
    return [u for u, _ in _DEMO_USERS.values()]


def authenticate_user(email: str, password: str) -> User | None:
    """Verify credentials against seeded users. Returns User or None."""
    entry = _DEMO_USERS.get(email.strip().lower())
    if entry is None:
        return None
    user, expected_pw = entry
    if not hmac.compare_digest(password, expected_pw):
        return None
    return user


def _sign(payload_b64: str) -> str:
    sig = hmac.new(
        settings.auth_secret.encode("utf-8"),
        payload_b64.encode("utf-8"),
        hashlib.sha256,
    ).digest()
    return base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")


def create_access_token(user: User) -> str:
    """Create a signed, expiring bearer token."""
    payload = {
        "sub": user.id,
        "email": user.email,
        "name": user.name,
        "role": user.role.value,
        "exp": int(time.time()) + settings.auth_token_ttl_seconds,
    }
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    payload_b64 = base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")
    signature = _sign(payload_b64)
    return f"{payload_b64}.{signature}"


def verify_access_token(token: str) -> User | None:
    """Validate signature and expiry. Returns User or None."""
    try:
        payload_b64, sig = token.split(".", 1)
    except ValueError:
        return None

    expected_sig = _sign(payload_b64)
    if not hmac.compare_digest(sig, expected_sig):
        return None

    try:
        padded = payload_b64 + "=" * (-len(payload_b64) % 4)
        data = json.loads(base64.urlsafe_b64decode(padded).decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return User(
            id=str(data["sub"]),
            email=str(data["email"]),
            name=str(data["name"]),
            role=Role(data["role"]),
        )
    except Exception:
        return None


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User:
    """Strict dependency: requires valid bearer token (401 otherwise)."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = verify_access_token(credentials.credentials)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def get_optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer_scheme)],
) -> User | None:
    """Returns User if a valid bearer token is supplied; raises 401 if a malformed token is supplied."""
    if credentials is None or not credentials.credentials:
        return None
    user = verify_access_token(credentials.credentials)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_role(min_role: Role):
    """Dependency factory enforcing minimum role privilege."""

    def _checker(user: Annotated[User, Depends(get_current_user)]) -> User:
        if _ROLE_LEVEL[user.role] < _ROLE_LEVEL[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires {min_role.value} role or higher",
            )
        return user

    return _checker
