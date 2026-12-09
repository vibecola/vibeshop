from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from catalog_importer.workers.image_download import DownloadedImage
from catalog_importer.workers.image_runner import handle_image_task


@pytest.mark.asyncio
async def test_handle_image_task_downloads_uploads_and_attaches_in_order() -> None:
    calls = []
    deps = SimpleNamespace(
        # Сессия поставщика берётся по хосту, поэтому redis нужен даже там,
        # где картинка ничья: `cookie_for_url` для чужой ссылки вернёт None.
        redis=AsyncMock(),
        image_http=object(),
        image_download_timeout_s=7.5,
        image_download_max_bytes=1024,
        image_upload_bucket="import-images",
        storage=SimpleNamespace(upload_image=AsyncMock()),
    )
    task = {
        "company_id": 42,
        "product_id": 99,
        "source_url": "https://example.test/source.jpg",
    }

    async def upload_image(**kwargs):
        calls.append(("upload", kwargs))
        return {"public_url": "https://cdn.example.test/static/source.jpg"}

    deps.storage.upload_image.side_effect = upload_image

    async def fake_download(*args, **kwargs):
        calls.append(("download", args, kwargs))
        return DownloadedImage(
            content=b"image-bytes",
            content_type="image/jpeg",
            filename="source.jpg",
        )

    with patch(
        "catalog_importer.workers.image_runner.download_image",
        side_effect=fake_download,
    ) as download:
        result = await handle_image_task(deps, task)

    # URL сохраняется абсолютным — хост больше не срезается
    assert result == ("https://cdn.example.test/static/source.jpg", None)
    download.assert_awaited_once_with(
        deps.image_http,
        "https://example.test/source.jpg",
        timeout_s=7.5,
        max_bytes=1024,
        # Чужой хост: сессии нет, и заголовок не ставится.
        cookie=None,
    )
    deps.storage.upload_image.assert_awaited_once_with(
        file_bytes=b"image-bytes",
        filename="source.jpg",
        bucket="import-images",
        content_type="image/jpeg",
        generate_thumbnail=True,
    )
    assert [call[0] for call in calls] == ["download", "upload"]


@pytest.mark.asyncio
async def test_handle_image_task_downloads_google_drive_source() -> None:
    deps = SimpleNamespace(
        # Сессия поставщика берётся по хосту, поэтому redis нужен даже там,
        # где картинка ничья: `cookie_for_url` для чужой ссылки вернёт None.
        redis=AsyncMock(),
        image_http=object(),
        google_drive_client=object(),
        image_download_timeout_s=7.5,
        image_download_max_bytes=1024,
        image_upload_bucket="import-images",
        storage=SimpleNamespace(
            upload_image=AsyncMock(
                return_value={"public_url": "https://cdn.example.test/drive.jpg"}
            )
        ),
    )
    downloaded = DownloadedImage(
        content=b"drive-image",
        content_type="image/jpeg",
        filename="drive.jpg",
    )
    source = "gdrive://file-id?name=drive.jpg&size=11&md5=" + "0" * 32 + "&mime=image/jpeg"

    with patch(
        "catalog_importer.workers.image_runner.download_google_drive_image",
        AsyncMock(return_value=downloaded),
    ) as drive_download:
        result = await handle_image_task(deps, {"source_url": source})

    assert result == ("https://cdn.example.test/drive.jpg", None)
    drive_download.assert_awaited_once_with(
        deps.google_drive_client,
        source,
        max_bytes=1024,
    )
