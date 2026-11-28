"""Storage abstraction — one interface, multiple backends.

Only LocalStorage exists in v0.5. Phase 14 adds S3Storage.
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
    """Factory. Settings-driven in Phase 14; local-only for now."""
    from app.storage.local import LocalStorage
    return LocalStorage()
