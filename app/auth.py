"""Authentication, multi-company isolation, RBAC, and usage quota helpers."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import time
import uuid
from enum import StrEnum
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.db.models import Company, UserAccount


class Role(StrEnum):
    uploader = "uploader"
    reviewer = "reviewer"
    admin = "admin"


_ROLE_LEVEL: dict[Role, int] = {
    Role.uploader: 1,
    Role.reviewer: 2,
    Role.admin: 3,
}

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_bearer_scheme = HTTPBearer(auto_error=False)


class User(BaseModel):
    id: str
    email: str
    name: str
    role: Role
    company_id: str | None = None
    is_creator: bool = False


def hash_password(password: str) -> str:
    """Hash a password using salted PBKDF2-SHA256."""
    salt = secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
    )
    return f"pbkdf2_sha256${salt}${dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a plaintext password against a stored PBKDF2-SHA256 hash."""
    try:
        scheme, salt, hex_digest = stored_hash.split("$", 2)
        if scheme != "pbkdf2_sha256":
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), salt.encode("utf-8"), 100_000
        )
        return hmac.compare_digest(dk.hex(), hex_digest)
    except Exception:
        return False


def validate_email(email: str) -> str:
    clean = email.strip().lower()
    if not _EMAIL_RE.match(clean):
        raise ValueError("Please enter a valid email address.")
    return clean


def _to_user_model(row: UserAccount) -> User:
    return User(
        id=str(row.id),
        email=row.email,
        name=row.name,
        role=Role(row.role),
        company_id=str(row.company_id),
        is_creator=row.is_creator,
    )


def ensure_creator_account(db: Session) -> UserAccount:
    """Ensure the private unrestricted Creator account exists in the database."""
    creator_email = settings.creator_email.strip().lower()
    existing = db.scalar(
        select(UserAccount).where(UserAccount.email == creator_email)
    )
    if existing is not None:
        if not verify_password(settings.creator_password, existing.password_hash):
            existing.password_hash = hash_password(settings.creator_password)
            db.commit()
            db.refresh(existing)
        return existing

    company = Company(
        name="AuditFlow Creator Workspace",
        is_creator=True,
        usage_count=0,
        usage_limit=999_999,
    )
    db.add(company)
    db.flush()

    creator = UserAccount(
        company_id=company.id,
        email=creator_email,
        name=settings.creator_name,
        password_hash=hash_password(settings.creator_password),
        role=Role.admin.value,
        is_creator=True,
        is_active=True,
    )
    db.add(creator)
    db.commit()
    db.refresh(creator)
    return creator


def get_company_usage(db: Session, company_id: str | None) -> dict[str, Any]:
    if not company_id:
        return {
            "company_name": "System",
            "usage_count": 0,
            "usage_limit": settings.free_tier_max_uses,
            "remaining": settings.free_tier_max_uses,
            "is_unrestricted": False,
        }
    comp = db.get(Company, uuid.UUID(company_id))
    if comp is None:
        return {
            "company_name": "Unknown",
            "usage_count": 0,
            "usage_limit": settings.free_tier_max_uses,
            "remaining": 0,
            "is_unrestricted": False,
        }
    if comp.is_creator:
        return {
            "company_name": comp.name,
            "usage_count": comp.usage_count,
            "usage_limit": None,
            "remaining": None,
            "is_unrestricted": True,
        }
    remaining = max(0, comp.usage_limit - comp.usage_count)
    return {
        "company_name": comp.name,
        "usage_count": comp.usage_count,
        "usage_limit": comp.usage_limit,
        "remaining": remaining,
        "is_unrestricted": False,
    }


def check_and_increment_usage(db: Session, company_id: str | None) -> None:
    """Enforce the free-tier usage cap (3 total usages) for non-creator accounts."""
    if not company_id:
        return
    comp = db.get(Company, uuid.UUID(company_id))
    if comp is None:
        raise HTTPException(status_code=403, detail="Workspace not found.")
    if comp.is_creator:
        comp.usage_count += 1
        return
    if comp.usage_count >= comp.usage_limit:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Free tier usage limit reached ({comp.usage_count}/{comp.usage_limit} uses). "
                "Contact the platform creator for unrestricted access."
            ),
        )
    comp.usage_count += 1


def register_company(
    db: Session, *, company_name: str, name: str, email: str, password: str
) -> tuple[User, dict[str, Any]]:
    clean_email = validate_email(email)
    clean_company = company_name.strip()
    clean_name = name.strip()
    if len(clean_company) < 2:
        raise ValueError("Company name must be at least 2 characters.")
    if len(clean_name) < 2:
        raise ValueError("Your name must be at least 2 characters.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")

    ensure_creator_account(db)
    existing = db.scalar(
        select(UserAccount).where(UserAccount.email == clean_email)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    company = Company(
        name=clean_company,
        is_creator=False,
        usage_count=0,
        usage_limit=settings.free_tier_max_uses,
    )
    db.add(company)
    db.flush()

    user_row = UserAccount(
        company_id=company.id,
        email=clean_email,
        name=clean_name,
        password_hash=hash_password(password),
        role=Role.admin.value,
        is_creator=False,
        is_active=True,
    )
    db.add(user_row)
    db.commit()
    db.refresh(user_row)
    return _to_user_model(user_row), get_company_usage(db, str(company.id))


def create_sandbox_workspace(db: Session) -> tuple[User, dict[str, Any]]:
    """Create an isolated temporary 3-use sandbox workspace for a visitor."""
    suffix = secrets.token_hex(4)
    company = Company(
        name=f"Sandbox-{suffix.upper()}",
        is_creator=False,
        usage_count=0,
        usage_limit=settings.free_tier_max_uses,
    )
    db.add(company)
    db.flush()

    user_row = UserAccount(
        company_id=company.id,
        email=f"sandbox-{suffix}@sandbox.auditflow.local",
        name=f"Sandbox Admin ({suffix.upper()})",
        password_hash=hash_password(secrets.token_urlsafe(16)),
        role=Role.admin.value,
        is_creator=False,
        is_active=True,
    )
    db.add(user_row)
    db.commit()
    db.refresh(user_row)
    return _to_user_model(user_row), get_company_usage(db, str(company.id))


def authenticate_user(db: Session, email: str, password: str) -> User | None:
    """Verify email and password against the users table."""
    ensure_creator_account(db)
    clean_email = email.strip().lower()
    row = db.scalar(select(UserAccount).where(UserAccount.email == clean_email))
    if row is None or not row.is_active:
        return None
    if not verify_password(password, row.password_hash):
        return None
    return _to_user_model(row)


def list_company_users(db: Session, company_id: str) -> list[dict[str, Any]]:
    rows = db.scalars(
        select(UserAccount)
        .where(UserAccount.company_id == uuid.UUID(company_id))
        .order_by(UserAccount.created_at.asc())
    ).all()
    return [
        {
            "id": str(r.id),
            "email": r.email,
            "name": r.name,
            "role": r.role,
            "is_active": r.is_active,
            "is_creator": r.is_creator,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]


def create_team_user(
    db: Session,
    *,
    company_id: str,
    name: str,
    email: str,
    password: str,
    role: Role,
) -> dict[str, Any]:
    clean_email = validate_email(email)
    clean_name = name.strip()
    if len(clean_name) < 2:
        raise ValueError("Name must be at least 2 characters.")
    if len(password) < 8:
        raise ValueError("Password must be at least 8 characters.")

    existing = db.scalar(
        select(UserAccount).where(UserAccount.email == clean_email)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists.",
        )

    row = UserAccount(
        company_id=uuid.UUID(company_id),
        email=clean_email,
        name=clean_name,
        password_hash=hash_password(password),
        role=role.value,
        is_creator=False,
        is_active=True,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "id": str(row.id),
        "email": row.email,
        "name": row.name,
        "role": row.role,
        "is_active": row.is_active,
        "is_creator": row.is_creator,
        "created_at": row.created_at.isoformat(),
    }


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
        "company_id": user.company_id,
        "is_creator": user.is_creator,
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
            company_id=data.get("company_id"),
            is_creator=bool(data.get("is_creator", False)),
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
    """Returns User if a valid bearer token is supplied; raises 401 if invalid."""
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
