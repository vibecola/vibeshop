import io
from pathlib import Path

import pytest
from fastapi import UploadFile

from catalog_importer.storage.uploads import FileTooLarge, save_upload


@pytest.mark.asyncio
async def test_save_upload_writes_file_with_job_id_name(tmp_path: Path) -> None:
    upload = UploadFile(filename="catalog.xlsx", file=io.BytesIO(b"hello xlsx"))

    path = await save_upload(upload, upload_dir=tmp_path, job_id="abc", max_mb=10)

    assert path == tmp_path / "abc.xlsx"
    assert path.read_bytes() == b"hello xlsx"
    assert not (tmp_path / ".tmp.abc.xlsx").exists()


@pytest.mark.asyncio
async def test_save_upload_rejects_oversize_and_removes_tmp(tmp_path: Path) -> None:
    upload = UploadFile(filename="big.xlsx", file=io.BytesIO(b"x" * 2048))

    with pytest.raises(FileTooLarge):
        await save_upload(upload, upload_dir=tmp_path, job_id="abc", max_mb=0)

    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_save_upload_creates_upload_dir(tmp_path: Path) -> None:
    upload_dir = tmp_path / "nested" / "uploads"
    upload = UploadFile(filename="catalog.xlsx", file=io.BytesIO(b"x"))

    path = await save_upload(upload, upload_dir=upload_dir, job_id="id", max_mb=1)

    assert path.exists()


@pytest.mark.asyncio
async def test_save_upload_returns_absolute_path_for_relative_upload_dir(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.chdir(tmp_path)
    upload = UploadFile(filename="catalog.xlsx", file=io.BytesIO(b"x"))

    path = await save_upload(upload, upload_dir=Path("uploads"), job_id="abc", max_mb=1)

    assert path == tmp_path / "uploads" / "abc.xlsx"
    assert path.is_absolute()
