import hashlib
import io
from unittest.mock import AsyncMock

import pytest
from botocore.exceptions import ClientError
from fastapi import HTTPException
from PIL import Image

from app.clients import s3
from app.utils import image_processing


def _jpeg(w=800, h=600):
    buf = io.BytesIO()
    Image.new("RGB", (w, h)).save(buf, format="JPEG")
    return buf.getvalue()


def _gif(w=10, h=10):
    buf = io.BytesIO()
    Image.new("P", (w, h)).save(buf, format="GIF")
    return buf.getvalue()


class _Body:
    def __init__(self, data): self._d = data
    async def read(self): return self._d


def _client_error(code):
    return ClientError({"Error": {"Code": code}}, "HeadObject")


class _FakeS3:
    def __init__(self, get_error=None, exists=False, head_error=None):
        self.put = AsyncMock()
        self.delete = AsyncMock()
        self._get_error = get_error
        self._exists = exists
        self._head_error = head_error
        self.generate_presigned_post = AsyncMock(return_value={"url": "", "fields": {}})
    async def put_object(self, **kw): return await self.put(**kw)
    async def delete_object(self, **kw): return await self.delete(**kw)
    async def head_object(self, **kw):
        if self._head_error is not None:
            raise self._head_error
        if self._exists:
            return {"ContentLength": 123, "ContentType": "image/jpeg"}
        raise _client_error("404")
    async def get_object(self, **kw):
        if self._get_error is not None:
            raise self._get_error
        return {"Body": _Body(_jpeg())}


@pytest.fixture(autouse=True)
def _s3_endpoint(monkeypatch):
    monkeypatch.setattr(s3.settings, "S3_ENDPOINT", "https://storage.yandexcloud.net")


@pytest.mark.asyncio
async def test_upload_image_returns_absolute_url_and_thumbnail(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    res = await s3.upload_image(_jpeg(), "photo.jpg", "companies/logos", "image/jpeg",
                                generate_thumbnail=True)
    assert res["public_url"].startswith("https://storage.yandexcloud.net/blagoustroymediadev/companies/logos/")
    assert res["public_url"].endswith(".jpg")
    # размер входит в имя превью — иначе 200px и 512px делили бы один ключ
    assert res["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")
    assert fake.put.await_count == 2  # main + thumbnail


@pytest.mark.asyncio
async def test_upload_image_supports_1440_by_810_project_thumbnail(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    res = await s3.upload_image(
        _jpeg(1600, 900),
        "project.jpg",
        "projects",
        "image/jpeg",
        generate_thumbnail=True,
        thumbnail_size=1440,
    )

    thumbnail_put = fake.put.await_args_list[-1].kwargs
    assert thumbnail_put["Key"].endswith("_thumb1440.webp")
    assert res["variants"]["thumbnail"].endswith("_thumb1440.webp")
    with Image.open(io.BytesIO(thumbnail_put["Body"])) as thumbnail:
        assert thumbnail.size == (1440, 810)


@pytest.mark.asyncio
async def test_upload_non_image_passthrough_pdf(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    pdf = b"%PDF-1.4 fake pdf bytes"
    res = await s3.upload_image(pdf, "plan.pdf", "projects/plans", "application/pdf")
    assert res["public_url"].endswith(".pdf")
    assert res["variants"] == {}
    assert fake.put.await_count == 1
    kw = fake.put.await_args.kwargs
    # Content-Type клиента в объект не идёт — иначе публичный бакет отдаёт
    # ровно то, что прислал клиент (потенциальный XSS).
    assert kw["ContentType"] == "application/octet-stream"
    assert kw["ContentDisposition"] == "attachment"
    assert kw["Body"] == pdf


@pytest.mark.asyncio
async def test_upload_non_image_passthrough_rejects_unknown_type(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    with pytest.raises(HTTPException) as exc_info:
        await s3.upload_image(b"<script>alert(1)</script>", "x.html", "support", "text/html")
    assert exc_info.value.status_code == 400
    assert fake.put.await_count == 0


@pytest.mark.asyncio
async def test_upload_non_image_passthrough_ignores_client_extension(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    pdf = b"%PDF-1.4 fake pdf bytes"
    res = await s3.upload_image(pdf, "plan.svg", "projects/plans", "application/pdf")
    assert res["public_url"].endswith(".pdf")


@pytest.mark.asyncio
async def test_upload_gif_keeps_gif_content_type(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    res = await s3.upload_image(_gif(), "anim.gif", "support", "image/gif")
    assert res["public_url"].endswith(".gif")
    assert fake.put.await_args.kwargs["ContentType"] == "image/gif"


@pytest.mark.asyncio
async def test_delete_file_derives_key_from_url(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    monkeypatch.setattr(s3.settings, "S3_BUCKET", "blagoustroymediadev")
    ok = await s3.delete_file("https://storage.yandexcloud.net/blagoustroymediadev/companies/logos/abc.jpg")
    assert ok is True
    called = fake.delete.await_args.kwargs
    assert called["Key"] == "companies/logos/abc.jpg"


@pytest.mark.asyncio
async def test_rotate_downloads_and_reuploads_same_key(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    monkeypatch.setattr(s3.settings, "S3_BUCKET", "blagoustroymediadev")
    ok = await s3.rotate_file(
        "https://storage.yandexcloud.net/blagoustroymediadev/projects/x.jpg", 90)
    assert ok is True
    assert fake.put.await_args.kwargs["Key"] == "projects/x.jpg"


@pytest.mark.asyncio
async def test_rotate_missing_object_raises_404(monkeypatch):
    from fastapi import HTTPException
    err = ClientError({"Error": {"Code": "NoSuchKey"}}, "GetObject")
    fake = _FakeS3(get_error=err)
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    monkeypatch.setattr(s3.settings, "S3_BUCKET", "blagoustroymediadev")
    with pytest.raises(HTTPException) as exc:
        await s3.rotate_file(
            "https://storage.yandexcloud.net/blagoustroymediadev/projects/gone.jpg", 90)
    assert exc.value.status_code == 404
    assert exc.value.detail == "Файл не найден в хранилище"


@pytest.mark.asyncio
async def test_get_client_raises_when_not_initialized():
    with pytest.raises(RuntimeError):
        s3._get_client()


@pytest.mark.asyncio
async def test_upload_stream_size_message_uses_max_size(monkeypatch):
    from fastapi import HTTPException

    class _File:
        def __init__(self): self._chunks = [b"x" * (1024 * 1024), b"x" * (1024 * 1024)]
        async def read(self, n):
            return self._chunks.pop(0) if self._chunks else b""

    with pytest.raises(HTTPException) as exc:
        await s3.upload_image_stream(
            file=_File(), filename="a.jpg", bucket="b", content_type="image/jpeg",
            max_size=1024 * 1024)
    assert exc.value.status_code == 400
    assert "1 МБ" in exc.value.detail


@pytest.mark.asyncio
async def test_upload_image_key_is_sha256_of_source_bytes(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    data = _jpeg()
    res = await s3.upload_image(data, "photo.jpg", "companies/logos", "image/jpeg")
    digest = hashlib.sha256(data).hexdigest()
    key = fake.put.await_args.kwargs["Key"]
    assert key.startswith(f"companies/logos/{digest}")
    assert res["public_url"].endswith(f"/{key}")


@pytest.mark.asyncio
async def test_upload_same_bytes_twice_gives_same_key(monkeypatch):
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    data = _jpeg()
    r1 = await s3.upload_image(data, "a.jpg", "products", "image/jpeg")
    r2 = await s3.upload_image(data, "b.jpg", "products", "image/jpeg")
    assert r1["public_url"] == r2["public_url"]


@pytest.mark.asyncio
async def test_upload_skips_put_when_object_exists(monkeypatch):
    fake = _FakeS3(exists=True)
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    res = await s3.upload_image(_jpeg(), "photo.jpg", "companies/logos", "image/jpeg",
                                generate_thumbnail=True)
    assert fake.put.await_count == 0            # ничего не залили повторно
    assert res["public_url"].startswith("https://storage.yandexcloud.net/")
    assert res["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_existing_object_skips_pil_entirely(monkeypatch):
    """Ключ выводится из заголовка, поэтому на попадании PIL не запускается.

    Обработка — самая дорогая часть заливки; на повторных загрузках того же
    файла (переимпорт каталога) она не нужна вовсе.
    """
    fake = _FakeS3(exists=True)
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    def _boom(*args, **kwargs):
        raise AssertionError("ImageProcessor не должен вызываться на попадании")

    monkeypatch.setattr(s3.ImageProcessor, "process", staticmethod(_boom))
    monkeypatch.setattr(s3.ImageProcessor, "process_with_thumbnail", staticmethod(_boom))

    res = await s3.upload_image(_jpeg(), "photo.jpg", "products", "image/jpeg",
                                generate_thumbnail=True)
    assert fake.put.await_count == 0
    assert res["public_url"].endswith(".jpg")
    assert res["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_missing_thumbnail_falls_back_to_processing(monkeypatch):
    """Оригинал есть, превью нет — обрабатываем и дозаливаем недостающее."""
    fake = _FakeS3()
    seen: list[str] = []

    async def _head(**kw):
        seen.append(kw["Key"])
        # оригинал на месте, превью отсутствует
        if kw["Key"].endswith(".jpg"):
            return {"ContentLength": 1}
        raise _client_error("404")

    fake.head_object = _head
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    res = await s3.upload_image(_jpeg(), "photo.jpg", "products", "image/jpeg",
                                generate_thumbnail=True)
    assert fake.put.await_count == 1            # залито только превью
    assert fake.put.await_args.kwargs["Key"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")
    assert res["variants"]["thumbnail"].endswith(f"_thumb{s3._THUMB_SIZE}.webp")


@pytest.mark.asyncio
async def test_head_object_non_404_error_becomes_502(monkeypatch):
    from fastapi import HTTPException
    fake = _FakeS3(head_error=_client_error("403"))
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    with pytest.raises(HTTPException) as exc:
        await s3.upload_image(_jpeg(), "photo.jpg", "companies/logos", "image/jpeg")
    assert exc.value.status_code == 502
    assert exc.value.detail == "Ошибка хранилища файлов"
    assert fake.put.await_count == 0


@pytest.mark.asyncio
async def test_decompression_bomb_becomes_400_not_502(monkeypatch):
    """Bomb — ошибка клиента: 400, и в бакет ничего не уходит.

    502 здесь врал бы про сбой хранилища и уводил разбор не туда.
    """
    from fastapi import HTTPException
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    monkeypatch.setattr(image_processing, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(HTTPException) as exc:
        await s3.upload_image(_jpeg(), "bomb.jpg", "companies/logos", "image/jpeg")
    assert exc.value.status_code == 400
    assert fake.put.await_count == 0


@pytest.mark.asyncio
async def test_rotate_bomb_becomes_400(monkeypatch):
    from fastapi import HTTPException
    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)
    monkeypatch.setattr(s3.settings, "S3_BUCKET", "blagoustroymediadev")
    monkeypatch.setattr(image_processing, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(HTTPException) as exc:
        await s3.rotate_file(
            "https://storage.yandexcloud.net/blagoustroymediadev/projects/x.jpg", 90)
    assert exc.value.status_code == 400
    assert fake.put.await_count == 0


@pytest.mark.asyncio
async def test_generate_video_upload_post_signs_exact_key(monkeypatch):
    fake = _FakeS3()
    fake.generate_presigned_post = AsyncMock(return_value={
        "url": "https://storage.yandexcloud.net/blagoustroymediadev",
        "fields": {"key": "video-posts/42/original.mp4", "Content-Type": "video/mp4"},
    })
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    result = await s3.generate_video_upload_post(
        key="video-posts/42/original.mp4", content_type="video/mp4",
        max_size=500 * 1024 * 1024,
    )

    assert result["fields"]["key"] == "video-posts/42/original.mp4"
    call_kwargs = fake.generate_presigned_post.await_args.kwargs
    assert call_kwargs["Key"] == "video-posts/42/original.mp4"
    assert ["content-length-range", 1, 500 * 1024 * 1024] in call_kwargs["Conditions"]


@pytest.mark.asyncio
async def test_image_processing_is_capped_by_semaphore(monkeypatch):
    """Одновременных обработок PIL не больше _IMAGE_CONCURRENCY на весь процесс.

    Без семафора пул asyncio.to_thread пускает до 32 битмапов разом — это и есть
    вектор исчерпания памяти, лимит пикселей сам по себе его не закрывает.

    Настоящих потоков тут нет: conftest подменяет asyncio.to_thread прямым
    вызовом. Поэтому считаем не потоки, а вход в отданную в to_thread работу —
    измеряется ровно то, что и ограничивает семафор.
    """
    import asyncio

    fake = _FakeS3()
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    live = peak = 0

    async def _slow_to_thread(func, *args, **kwargs):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        try:
            await asyncio.sleep(0.01)   # держим слот, чтобы наложения были видны
            return func(*args, **kwargs)
        finally:
            live -= 1

    monkeypatch.setattr(asyncio, "to_thread", _slow_to_thread)
    # Разные байты у каждой задачи, иначе они схлопнутся в один ключ.
    await asyncio.gather(*[
        s3.upload_image(_jpeg(800, 600 + i), f"p{i}.jpg", "products", "image/jpeg")
        for i in range(12)
    ])
    assert peak == s3._IMAGE_CONCURRENCY, (
        f"одновременных обработок {peak}, ожидался потолок {s3._IMAGE_CONCURRENCY}"
    )


class _FakePaginator:
    """Постраничный list_objects_v2: страницы отдаются как async-итератор."""
    def __init__(self, pages):
        self._pages = pages
        self.calls = []

    def paginate(self, **kw):
        self.calls.append(kw)
        pages = self._pages

        async def _gen():
            for page in pages:
                yield page
        return _gen()


class _FakeListS3(_FakeS3):
    """Бакет с версионированием: DeleteObjects отвечает как настоящий.

    Ответ важен целиком, а не только ошибками: при `Quiet: False` S3 перечисляет
    удалённое в `Deleted`, и у каждой записи есть `DeleteMarkerVersionId` — тот
    самый идентификатор, которым потом снимается delete-marker. Фейк, молчавший
    о `Deleted`, скрывал бы, что манифест восстановления собирать не из чего.
    """

    def __init__(self, pages, errors=None):
        super().__init__()
        self._paginator = _FakePaginator(pages)
        self._errors = errors or []
        self.delete_objects_calls = []

    def get_paginator(self, name):
        assert name == "list_objects_v2"
        return self._paginator

    async def delete_objects(self, **kw):
        self.delete_objects_calls.append(kw)
        failed = {e["Key"] for e in self._errors}
        deleted = [
            {"Key": o["Key"], "DeleteMarkerVersionId": f"mrk-{o['Key']}"}
            for o in kw["Delete"]["Objects"]
            if o["Key"] not in failed
        ]
        return {"Deleted": deleted, "Errors": self._errors}


@pytest.mark.asyncio
async def test_delete_prefix_removes_every_listed_object(monkeypatch):
    """Имена HLS-сегментов api-server не знает — они приходят из листинга."""
    pages = [{"Contents": [
        {"Key": "video-posts/4/original.mp4"},
        {"Key": "video-posts/4/poster_1.webp"},
        {"Key": "video-posts/4/hls/720p/seg_001.ts"},
    ]}]
    fake = _FakeListS3(pages)
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    assert await s3.delete_prefix("video-posts/4/") == 3
    assert fake._paginator.calls[0]["Prefix"] == "video-posts/4/"
    sent = fake.delete_objects_calls[0]["Delete"]["Objects"]
    assert [o["Key"] for o in sent] == [
        "video-posts/4/original.mp4",
        "video-posts/4/poster_1.webp",
        "video-posts/4/hls/720p/seg_001.ts",
    ]


@pytest.mark.asyncio
async def test_delete_prefix_batches_one_request_per_page(monkeypatch):
    """Один DeleteObjects на страницу, а не запрос на сегмент: у минутного
    ролика сегментов сотни, и по-объектное удаление стоило бы столько же
    запросов."""
    pages = [
        {"Contents": [{"Key": f"video-posts/4/hls/a/{i}.ts"} for i in range(1000)]},
        {"Contents": [{"Key": f"video-posts/4/hls/b/{i}.ts"} for i in range(37)]},
    ]
    fake = _FakeListS3(pages)
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    assert await s3.delete_prefix("video-posts/4/") == 1037
    assert len(fake.delete_objects_calls) == 2


@pytest.mark.asyncio
async def test_delete_prefix_skips_empty_page(monkeypatch):
    """Пустой префикс (файлов не было вовсе) — не повод звать DeleteObjects:
    с пустым списком ключей S3 отвечает ошибкой."""
    fake = _FakeListS3([{}])
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    assert await s3.delete_prefix("video-posts/4/") == 0
    assert fake.delete_objects_calls == []


@pytest.mark.asyncio
async def test_delete_prefix_counts_only_successful_deletes(monkeypatch):
    """Частичный отказ штатен: остальные ключи всё равно удаляем, а в счётчик
    неудавшиеся не попадают."""
    pages = [{"Contents": [{"Key": "a"}, {"Key": "b"}, {"Key": "c"}]}]
    fake = _FakeListS3(pages, errors=[{"Key": "b", "Code": "AccessDenied"}])
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    assert await s3.delete_prefix("video-posts/4/") == 2


@pytest.mark.asyncio
async def test_delete_prefix_swallows_storage_failure(monkeypatch):
    """Не бросает: вызывающий уже пометил запись удалённой, и падать из-за
    недоступного хранилища ему поздно."""
    class _Boom(_FakeS3):
        def get_paginator(self, name):
            raise RuntimeError("s3 down")

    monkeypatch.setattr(s3, "_get_client", lambda: _Boom())
    assert await s3.delete_prefix("video-posts/4/") == 0


@pytest.mark.asyncio
async def test_delete_prefix_refuses_empty_prefix(monkeypatch):
    """Пустой префикс матчит ВЕСЬ бакет — такой вызов не выполняем."""
    fake = _FakeListS3([{"Contents": [{"Key": "products/x.jpg"}]}])
    monkeypatch.setattr(s3, "_get_client", lambda: fake)

    assert await s3.delete_prefix("") == 0
    assert fake.delete_objects_calls == []
