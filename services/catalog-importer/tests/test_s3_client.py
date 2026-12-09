import hashlib
import io
from unittest.mock import AsyncMock

import pytest
from botocore.exceptions import ClientError
from PIL import Image

from catalog_importer.clients import s3
from catalog_importer.workers.errors import RetriableError


def _png_bytes(size=(400, 300)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, (10, 120, 200)).save(buf, format="PNG")
    return buf.getvalue()


def _client_error(code):
    return ClientError({"Error": {"Code": code}}, "HeadObject")


@pytest.fixture
def s3_client(monkeypatch):
    """Подменить долгоживущий клиент и публичную базу."""
    client = AsyncMock()
    client.head_object.side_effect = _client_error("404")  # объекта нет → put выполнится
    monkeypatch.setattr(s3, "_client", client)
    monkeypatch.setattr(s3, "_bucket", "test-bucket")
    monkeypatch.setattr(s3, "_public_base", "https://s3.test/test-bucket")
    return client


@pytest.mark.asyncio
async def test_upload_image_key_is_sha256_of_source_bytes(s3_client):
    data = _png_bytes()
    result = await s3.upload_image(
        file_bytes=data,
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
    )

    digest = hashlib.sha256(data).hexdigest()
    put = s3_client.put_object.await_args_list[0].kwargs
    assert put["Bucket"] == "test-bucket"
    assert put["Key"].startswith(f"products/imports/{digest}")
    assert result["public_url"] == f"https://s3.test/test-bucket/{put['Key']}"


@pytest.mark.asyncio
async def test_upload_same_bytes_twice_gives_same_key(s3_client):
    data = _png_bytes()
    r1 = await s3.upload_image(
        file_bytes=data,
        filename="a.png",
        bucket="products",
        content_type="image/png",
    )
    r2 = await s3.upload_image(
        file_bytes=data,
        filename="b.png",
        bucket="products",
        content_type="image/png",
    )
    assert r1["public_url"] == r2["public_url"]


@pytest.mark.asyncio
async def test_head_non_404_error_becomes_retriable(s3_client):
    s3_client.head_object.side_effect = _client_error("500")
    with pytest.raises(RetriableError):
        await s3.upload_image(
            file_bytes=_png_bytes(),
            filename="a.png",
            bucket="products",
            content_type="image/png",
        )
    assert s3_client.put_object.await_count == 0


@pytest.mark.asyncio
async def test_upload_skips_put_when_object_exists(s3_client):
    s3_client.head_object.side_effect = None
    s3_client.head_object.return_value = {"ContentLength": 1}
    result = await s3.upload_image(
        file_bytes=_png_bytes(),
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
        generate_thumbnail=True,
    )
    assert s3_client.put_object.await_count == 0
    assert result["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_existing_object_skips_pil_entirely(s3_client, monkeypatch):
    """Ключ выводится из заголовка, поэтому на попадании PIL не запускается.

    Для воркера это главный выигрыш: переимпорт неизменившегося каталога больше
    не декодирует и не ресайзит каждую картинку заново.
    """
    s3_client.head_object.side_effect = None
    s3_client.head_object.return_value = {"ContentLength": 1}

    def _boom(*args, **kwargs):
        raise AssertionError("ImageProcessor не должен вызываться на попадании")

    monkeypatch.setattr(s3.ImageProcessor, "process", staticmethod(_boom))
    monkeypatch.setattr(s3.ImageProcessor, "process_with_thumbnail", staticmethod(_boom))

    result = await s3.upload_image(
        file_bytes=_png_bytes(),
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
        generate_thumbnail=True,
    )
    assert s3_client.put_object.await_count == 0
    assert result["public_url"].endswith(".png")
    assert result["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_missing_thumbnail_falls_back_to_processing(s3_client):
    """Оригинал есть, превью нет — обрабатываем и дозаливаем недостающее."""
    async def _head(**kw):
        if kw["Key"].endswith(".png"):
            return {"ContentLength": 1}
        raise _client_error("404")

    s3_client.head_object.side_effect = _head
    result = await s3.upload_image(
        file_bytes=_png_bytes(),
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
        generate_thumbnail=True,
    )
    assert s3_client.put_object.await_count == 1        # залито только превью
    put_key = s3_client.put_object.await_args.kwargs["Key"]
    assert put_key.endswith(f"_thumb{s3._THUMB_SIZE}.webp")
    assert result["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_upload_image_with_thumbnail_writes_paired_webp(s3_client):
    result = await s3.upload_image(
        file_bytes=_png_bytes(),
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
        generate_thumbnail=True,
    )

    keys = [c.kwargs["Key"] for c in s3_client.put_object.await_args_list]
    assert len(keys) == 2
    main_key, thumb_key = keys
    stem = main_key.rsplit(".", 1)[0]
    # превью делит хеш-stem с оригиналом — на этой паре держится чистка сирот
    assert thumb_key == f"{stem}_thumb{s3._THUMB_SIZE}.webp"
    assert result["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_upload_image_returns_absolute_url(s3_client):
    result = await s3.upload_image(
        file_bytes=_png_bytes(),
        filename="source.png",
        bucket="products/imports",
        content_type="image/png",
    )
    assert result["public_url"].startswith("https://s3.test/test-bucket/")


@pytest.mark.asyncio
async def test_upload_image_wraps_storage_failure_in_retriable_error(s3_client):
    s3_client.put_object.side_effect = RuntimeError("connection reset")

    with pytest.raises(RetriableError):
        await s3.upload_image(
            file_bytes=_png_bytes(),
            filename="source.png",
            bucket="products/imports",
            content_type="image/png",
        )


@pytest.mark.asyncio
async def test_upload_image_without_client_raises_retriable(monkeypatch):
    monkeypatch.setattr(s3, "_client", None)

    with pytest.raises(RetriableError):
        await s3.upload_image(
            file_bytes=_png_bytes(),
            filename="source.png",
            bucket="products/imports",
            content_type="image/png",
        )
