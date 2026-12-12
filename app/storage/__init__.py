"""Storage abstraction — one interface, multiple backends.

Callers use get_storage().save() and .path_for() — never import a backend directly.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path


class StorageBackend(ABC):
    @abstractmethod
    def save(self, filename: str, content: bytes) -> str:
        """Save the file. Return a storage key (relative identifier)."""

    @abstractmethod
    def path_for(self, key: str) -> Path:
        """Return a filesystem path that can be opened for reading."""


def get_storage() -> StorageBackend:
    """Factory driven by settings.storage_backend (local | s3)."""
    from app.config import settings

    if settings.storage_backend.lower() == "s3":
        from app.storage.s3 import S3Storage

        return S3Storage(
            bucket=settings.s3_bucket,
            region=settings.aws_region,
            endpoint_url=settings.s3_endpoint_url,
        )

    from app.storage.local import LocalStorage

    return LocalStorage()
