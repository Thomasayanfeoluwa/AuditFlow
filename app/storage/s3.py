"""Amazon S3 storage backend with local read-through cache."""

from __future__ import annotations

import re
import tempfile
import uuid
from pathlib import Path

import boto3

from app.storage import StorageBackend

_DEFAULT_CACHE_DIR = Path(tempfile.gettempdir()) / "ledgewise_s3_cache"


class S3Storage(StorageBackend):
    def __init__(
        self,
        bucket: str,
        region: str = "eu-north-1",
        endpoint_url: str = "",
        cache_dir: Path = _DEFAULT_CACHE_DIR,
        client=None,
    ):
        if not bucket:
            raise ValueError("S3_BUCKET must be configured when STORAGE_BACKEND=s3")
        self.bucket = bucket
        self.region = region
        self.endpoint_url = endpoint_url
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._client = client or boto3.client(
            "s3",
            region_name=region,
            endpoint_url=endpoint_url or None,
        )

    @staticmethod
    def _safe_key(key: str) -> str:
        clean = key.lstrip("/").replace("\\", "/")
        if ".." in Path(clean).parts:
            raise ValueError("Invalid storage key")
        return clean

    def save(self, filename: str, content: bytes) -> str:
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", Path(filename).name)
        key = f"uploads/{uuid.uuid4().hex}-{safe}"
        self._client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=content,
            ServerSideEncryption="AES256",
        )
        local_path = self.cache_dir / key
        local_path.parent.mkdir(parents=True, exist_ok=True)
        local_path.write_bytes(content)
        return key

    def path_for(self, key: str) -> Path:
        clean_key = self._safe_key(key)
        local_path = self.cache_dir / clean_key
        if not local_path.exists():
            local_path.parent.mkdir(parents=True, exist_ok=True)
            self._client.download_file(self.bucket, clean_key, str(local_path))
        return local_path
