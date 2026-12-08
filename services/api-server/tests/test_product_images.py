"""
Фото товара грузится при выборе, а привязывается при сохранении.

`POST /products/images/upload` кладёт файл в бакет и отдаёт адреса, ничего не
записывая в БД (у нового товара ещё нет id); `POST /products/{id}/images`
привязывает список адресов одним запросом под лимитом и блокировкой товара.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.exceptions import ProductNotFound
from app.main import app
from app.redis import get_redis
from app.repositories.products import ProductRepository
from app.services.products import ProductService

S3_BASE = "https://storage.example/bucket"

OWN_IMAGE = {
    "image_url": f"{S3_BASE}/products/abc.jpg",
    "thumbnail_url": f"{S3_BASE}/products/abc_thumb512.webp",
}
OTHER_IMAGE = {
    "image_url": f"{S3_BASE}/products/def.jpg",
    "thumbnail_url": f"{S3_BASE}/products/def_thumb512.webp",
}

COMPANY_USER = {"id": 20, "role": "company", "user_type": "company", "email": "c@example.com"}
ADMIN_USER = {"id": 1, "role": "admin", "user_type": "admin", "email": "admin@example.com"}
SPECIALIST_USER = {"id": 10, "role": "specialist", "user_type": "specialist", "email": "s@example.com"}

UPLOAD_RESULT = {
    "public_url": OWN_IMAGE["image_url"],
    "variants": {"thumbnail": OWN_IMAGE["thumbnail_url"]},
}


class AsyncBytesFile:
    filename = "photo.jpg"
    content_type = "image/jpeg"

    async def read(self, size: int = -1) -> bytes:
        return b""


@pytest.fixture
def s3_base():
    with (
        patch("app.utils.uploaded_images.settings") as s,
        patch("app.clients.s3.settings") as s3s,
    ):
        for mocked in (s, s3s):
            mocked.S3_PUBLIC_BASE = S3_BASE
            mocked.S3_BUCKET = "bucket"
        yield


@pytest.fixture
def files_exist():
    with patch("app.services.products.missing_files", AsyncMock(return_value=[])) as mocked:
        yield mocked


def _service(added=None, owner_user_id=20):
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_owner_user_id = AsyncMock(return_value=owner_user_id)
    repo.get_by_id = AsyncMock(return_value={"id": 5})
    repo.mark_manual_edit = AsyncMock()
    repo.create_images_with_limit = AsyncMock(return_value=added)
    service = ProductService(repo, MagicMock(), MagicMock(), MagicMock(), MagicMock())
    service._schedule_product_sync = MagicMock()
    return service, repo


# =============================================================================
# Сервис: загрузка без товара
# =============================================================================


@pytest.mark.asyncio
async def test_upload_image_blob_writes_nothing_to_db():
    service, repo = _service()

    with patch(
        "app.services.products.mediabucket_upload_stream", AsyncMock(return_value=UPLOAD_RESULT)
    ) as mock_upload:
        result = await service.upload_image_blob(AsyncBytesFile(), COMPANY_USER)

    assert result == OWN_IMAGE
    assert mock_upload.call_args.kwargs["bucket"] == "products"
    assert mock_upload.call_args.kwargs["generate_thumbnail"] is True
    assert repo.method_calls == []


@pytest.mark.asyncio
async def test_upload_image_blob_rejects_pdf():
    service, _ = _service()
    pdf = AsyncBytesFile()
    pdf.content_type = "application/pdf"

    with pytest.raises(Exception) as exc:
        await service.upload_image_blob(pdf, COMPANY_USER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_upload_image_blob_refuses_specialist():
    service, _ = _service()
    with patch("app.services.products.mediabucket_upload_stream", AsyncMock()) as mock_upload:
        with pytest.raises(Exception) as exc:
            await service.upload_image_blob(AsyncBytesFile(), SPECIALIST_USER)
    assert exc.value.status_code == 403
    mock_upload.assert_not_awaited()


# =============================================================================
# Сервис: привязка
# =============================================================================


@pytest.mark.asyncio
async def test_attach_images_adds_in_order(s3_base, files_exist):
    added = [
        {"id": 7, "product_id": 5, **OWN_IMAGE, "sort_order": 2},
        {"id": 8, "product_id": 5, **OTHER_IMAGE, "sort_order": 3},
    ]
    service, repo = _service(added)

    with patch("app.services.products.record_user_activity", AsyncMock()) as mock_activity:
        result = await service.attach_images(5, [OWN_IMAGE, OTHER_IMAGE], COMPANY_USER)

    assert result == added
    repo.create_images_with_limit.assert_awaited_once_with(5, [OWN_IMAGE, OTHER_IMAGE], 8)
    repo.mark_manual_edit.assert_awaited_once_with(5)
    # Индекс и балл ленты — как у одиночной загрузки.
    service._schedule_product_sync.assert_called_once_with(5)
    # Одно событие журнала на сохранение, со списком id, а не по строке на фото.
    assert mock_activity.await_count == 1
    assert mock_activity.await_args.kwargs["action"] == "image_added"
    assert mock_activity.await_args.kwargs["metadata"] == {"image_ids": [7, 8]}


@pytest.mark.asyncio
async def test_attach_images_refuses_foreign_product(s3_base, files_exist):
    service, repo = _service([], owner_user_id=999)

    with pytest.raises(Exception) as exc:
        await service.attach_images(5, [OWN_IMAGE], COMPANY_USER)

    assert exc.value.status_code == 403
    repo.create_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_unknown_product_is_not_found(s3_base, files_exist):
    service, repo = _service([], owner_user_id=None)

    with pytest.raises(ProductNotFound):
        await service.attach_images(5, [OWN_IMAGE], COMPANY_USER)
    repo.create_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_admin_skips_ownership_and_manual_edit(s3_base, files_exist):
    added = [{"id": 7, "product_id": 5, **OWN_IMAGE, "sort_order": 0}]
    service, repo = _service(added, owner_user_id=999)

    with patch("app.services.products.record_user_activity", AsyncMock()):
        await service.attach_images(5, [OWN_IMAGE], ADMIN_USER)

    repo.get_owner_user_id.assert_not_awaited()
    repo.mark_manual_edit.assert_not_awaited()
    repo.create_images_with_limit.assert_awaited_once()


@pytest.mark.asyncio
async def test_attach_images_admin_unknown_product_is_not_found(s3_base, files_exist):
    service, repo = _service([])
    repo.get_by_id = AsyncMock(return_value=None)

    with pytest.raises(ProductNotFound):
        await service.attach_images(5, [OWN_IMAGE], ADMIN_USER)
    repo.create_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "images, detail",
    [
        ([{"image_url": "https://evil.example/x.jpg", "thumbnail_url": "https://evil.example/x.jpg"}],
         "адрес не наш"),
        ([{"image_url": f"{S3_BASE}/projects/abc.jpg",
           "thumbnail_url": f"{S3_BASE}/projects/abc_thumb512.webp"}],
         "адрес не наш"),
        ([{"image_url": f"{S3_BASE}/products/abc.jpg",
           "thumbnail_url": f"{S3_BASE}/products/other_thumb512.webp"}],
         "Превью"),
        ([OWN_IMAGE, OWN_IMAGE], "дважды"),
    ],
)
async def test_attach_images_rejects_foreign_urls(s3_base, files_exist, images, detail):
    service, repo = _service([])

    with pytest.raises(Exception) as exc:
        await service.attach_images(5, images, COMPANY_USER)

    assert exc.value.status_code == 422
    assert detail in exc.value.detail
    repo.create_images_with_limit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_over_limit_is_400(s3_base, files_exist):
    service, repo = _service(None)

    with pytest.raises(Exception) as exc:
        await service.attach_images(5, [OWN_IMAGE], COMPANY_USER)

    assert exc.value.status_code == 400
    assert "8" in exc.value.detail
    repo.mark_manual_edit.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_images_refuses_address_without_file(s3_base):
    """Между загрузкой и сохранением файл мог быть освобождён чужим удалением
    того же фото. Привязать адрес без файла — получить битую картинку молча."""
    service, repo = _service([])

    with patch(
        "app.services.products.missing_files", AsyncMock(return_value=[OWN_IMAGE["image_url"]])
    ):
        with pytest.raises(Exception) as exc:
            await service.attach_images(5, [OWN_IMAGE], COMPANY_USER)

    assert exc.value.status_code == 422
    assert "загрузить заново" in exc.value.detail
    repo.create_images_with_limit.assert_not_awaited()


# =============================================================================
# Репозиторий: пачка под блокировкой и лимитом, эмбеддинг на каждое фото
# =============================================================================


def _repo_with_conn(count, rows):
    conn = MagicMock()
    conn.execute = AsyncMock()
    conn.fetchval = AsyncMock(return_value=count)
    conn.fetch = AsyncMock(return_value=rows)
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    return ProductRepository(pool), conn


@pytest.mark.asyncio
async def test_create_images_with_limit_inserts_and_enqueues_each():
    rows = [
        {"id": 11, "sort_order": 4, **OTHER_IMAGE},
        {"id": 10, "sort_order": 3, **OWN_IMAGE},
    ]
    repo, conn = _repo_with_conn(3, rows)

    with patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock) as enq:
        added = await repo.create_images_with_limit(5, [OWN_IMAGE, OTHER_IMAGE], 8)

    assert [row["id"] for row in added] == [10, 11]
    conn.execute.assert_awaited_once_with("SELECT pg_advisory_xact_lock($1, $2)", 42_002, 5)
    args = conn.fetch.await_args.args
    assert args[1:] == (
        5,
        [OWN_IMAGE["image_url"], OTHER_IMAGE["image_url"]],
        [OWN_IMAGE["thumbnail_url"], OTHER_IMAGE["thumbnail_url"]],
    )
    assert [c.args[0] for c in enq.await_args_list] == [10, 11]


@pytest.mark.asyncio
async def test_create_images_with_limit_all_or_nothing():
    repo, conn = _repo_with_conn(7, [])

    with patch("app.repositories.products.enqueue_embed_job", new_callable=AsyncMock) as enq:
        added = await repo.create_images_with_limit(5, [OWN_IMAGE, OTHER_IMAGE], 8)

    assert added is None
    conn.fetch.assert_not_awaited()
    enq.assert_not_awaited()


# =============================================================================
# Маршруты
# =============================================================================


@pytest.fixture
def client():
    mock_pool = MagicMock()
    mock_pool.close = AsyncMock()
    mock_redis = AsyncMock()
    app.dependency_overrides[get_db_pool] = lambda: mock_pool
    app.dependency_overrides[get_redis] = lambda: mock_redis
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@patch("app.services.products.ProductService.upload_image_blob", new_callable=AsyncMock)
def test_upload_image_blob_endpoint(mock_upload, client):
    """Путь `/products/images/upload` не ловится маршрутом `/{product_id}/images/upload`."""
    from app.utils import security as sec

    mock_upload.return_value = OWN_IMAGE
    app.dependency_overrides[sec.get_current_user] = lambda: COMPANY_USER
    resp = client.post(
        "/api/products/images/upload",
        files={"file": ("photo.jpg", b"fake-image-bytes", "image/jpeg")},
    )
    assert resp.status_code == 201
    assert resp.json() == OWN_IMAGE
    mock_upload.assert_awaited_once()


@patch("app.services.products.ProductService.attach_images", new_callable=AsyncMock)
def test_attach_images_endpoint(mock_attach, client):
    from app.utils import security as sec

    mock_attach.return_value = [{"id": 7, "product_id": 5, **OWN_IMAGE, "sort_order": 0}]
    app.dependency_overrides[sec.get_current_user] = lambda: COMPANY_USER
    resp = client.post("/api/products/5/images", json={"images": [OWN_IMAGE]})
    assert resp.status_code == 201
    assert resp.json()[0]["id"] == 7
    mock_attach.assert_awaited_once_with(5, [OWN_IMAGE], COMPANY_USER)


@patch("app.services.products.ProductService.attach_images", new_callable=AsyncMock)
def test_attach_images_endpoint_caps_batch_at_limit(mock_attach, client):
    from app.utils import security as sec

    app.dependency_overrides[sec.get_current_user] = lambda: COMPANY_USER
    images = [
        {"image_url": f"{S3_BASE}/products/{i}.jpg", "thumbnail_url": f"{S3_BASE}/products/{i}_thumb512.webp"}
        for i in range(9)
    ]
    resp = client.post("/api/products/5/images", json={"images": images})
    assert resp.status_code == 422
    mock_attach.assert_not_awaited()
