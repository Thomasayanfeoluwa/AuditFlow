"""Local-disk storage. Writes to output/uploads/."""

from __future__ import annotations

import re
import uuid
from pathlib import Path

from app.storage import StorageBackend

_DEFAULT_BASE = Path("output") / "uploads"


class LocalStorage(StorageBackend):
    def __init__(self, base: Path = _DEFAULT_BASE):
        self.base = base
        self.base.mkdir(parents=True, exist_ok=True)

    def save(self, filename: str, content: bytes) -> str:
        # Strip any directory components in the filename to prevent traversal
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)
        key = f"{uuid.uuid4().hex}-{safe}"
        (self.base / key).write_bytes(content)
        return key

    def path_for(self, key: str) -> Path:
        return self.base / key
