"""Unit tests for S3Storage and settings-driven get_storage()."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from app.config import settings
from app.storage import get_storage
from app.storage.local import LocalStorage
from app.storage.s3 import S3Storage


def test_s3_storage_save_and_cache_read(tmp_path: Path) -> None:
    fake_s3 = MagicMock()
    store = S3Storage(
        bucket="ledgewise-test-bucket",
        region="eu-north-1",
        cache_dir=tmp_path,
        client=fake_s3,
    )

    key = store.save("../evil path/invoice 01.pdf", b"%PDF-1.4 test")
    assert key.startswith("uploads/")
    assert key.endswith("-invoice_01.pdf")
    fake_s3.put_object.assert_called_once()
    put_kwargs = fake_s3.put_object.call_args.kwargs
    assert put_kwargs["Bucket"] == "ledgewise-test-bucket"
    assert put_kwargs["Key"] == key
    assert put_kwargs["ServerSideEncryption"] == "AES256"

    # Cached copy is returned without calling download_file
    cached_path = store.path_for(key)
    assert cached_path.exists()
    assert cached_path.read_bytes() == b"%PDF-1.4 test"
    fake_s3.download_file.assert_not_called()


def test_s3_storage_downloads_on_cache_miss(tmp_path: Path) -> None:
    fake_s3 = MagicMock()

    def _fake_download(bucket: str, key: str, dest: str) -> None:
        Path(dest).write_bytes(b"downloaded-bytes")

    fake_s3.download_file.side_effect = _fake_download
    store = S3Storage(
        bucket="ledgewise-test-bucket",
        region="eu-north-1",
        cache_dir=tmp_path,
        client=fake_s3,
    )

    resolved = store.path_for("uploads/abc-sample.pdf")
    assert resolved.read_bytes() == b"downloaded-bytes"
    fake_s3.download_file.assert_called_once()


def test_s3_storage_rejects_traversal(tmp_path: Path) -> None:
    store = S3Storage(
        bucket="ledgewise-test-bucket",
        cache_dir=tmp_path,
        client=MagicMock(),
    )
    with pytest.raises(ValueError, match="Invalid storage key"):
        store.path_for("../../etc/passwd")


def test_get_storage_switches_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.storage.s3.boto3.client", lambda *args, **kwargs: MagicMock())

    monkeypatch.setattr(settings, "storage_backend", "local")
    assert isinstance(get_storage(), LocalStorage)

    monkeypatch.setattr(settings, "storage_backend", "s3")
    monkeypatch.setattr(settings, "s3_bucket", "my-bucket")
    monkeypatch.setattr(settings, "aws_region", "eu-north-1")
    assert isinstance(get_storage(), S3Storage)

