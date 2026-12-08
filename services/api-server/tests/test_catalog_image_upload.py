"""Картинка категории и снимок комнаты: загрузка при выборе, привязка по «Сохранить».

`POST /categories/images/upload` и `POST /rooms/images/upload` кладут файл в
бакет и отдают адреса, ничего не записывая в БД (у новой карточки id ещё нет);
`PUT /{id}/image` ставит присланные адреса в карточку — с теми же проверками
адреса, что у фото проектов и услуг, и с теми же последствиями записи, что у
старой загрузки (кэш, документ каталога в Typesense).
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.models import UserType
from app.redis import get_redis
from app.services.categories import CategoryService
from app.services.rooms import RoomService
from app.utils import security
from app.utils.admin_auth import require_admin

S3_BASE = "https://storage.example.com/bucket"
UPLOAD_RESULT = {
    "public_url": f"{S3_BASE}/categories/abc.png",
    "variants": {"thumbnail": f"{S3_BASE}/categories/abc_thumb512.webp"},
}
CATEGORY_IMAGE = {
    "image_url": f"{S3_BASE}/categories/abc.png",
    "thumbnail_url": f"{S3_BASE}/categories/abc_thumb512.webp",
}
ROOM_IMAGE = {
    "image_url": f"{S3_BASE}/rooms/abc.png",
    "thumbnail_url": f"{S3_BASE}/rooms/abc_thumb512.webp",
}


class FakeUpload:
    def __init__(self, data=b"png-bytes", content_type="image/png", filename="photo.png"):
        self._data = data
        self.content_type = content_type
        self.filename = filename

    async def read(self, size=-1):
        data, self._data = self._data, b""
        return data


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


def _category_service(exists=True):
    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 5, "name": "Свет"} if exists else None)
    repo.set_image_url = AsyncMock(return_value=True)
    redis = AsyncMock()
    service = CategoryService(repo, redis)
    service.invalidate_catalog_cache = AsyncMock()
    return service, repo


def _room_service(exists=True):
    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 3, "name": "Кухня"} if exists else None)
    repo.set_image_url = AsyncMock(return_value=True)
    service = RoomService(repo, MagicMock(), AsyncMock())
    service.invalidate_cache = AsyncMock()
    return service, repo


# --- Загрузка без записи ---

@pytest.mark.asyncio
async def test_category_upload_file_writes_nothing():
    service, repo = _category_service()
    with patch("app.services.categories.upload_image", AsyncMock(return_value=UPLOAD_RESULT)) as up:
        result = await service.upload_image_file(FakeUpload())

    assert result == CATEGORY_IMAGE
    assert up.await_args.kwargs["bucket"] == "categories"
    assert up.await_args.kwargs["generate_thumbnail"] is True
    repo.set_image_url.assert_not_awaited()
    repo.get_by_id.assert_not_awaited()
    service.invalidate_catalog_cache.assert_not_awaited()


@pytest.mark.asyncio
async def test_room_upload_file_writes_nothing():
    service, repo = _room_service()
    with patch("app.services.rooms.upload_image", AsyncMock(return_value=UPLOAD_RESULT)) as up:
        await service.upload_image_file(FakeUpload())

    assert up.await_args.kwargs["bucket"] == "rooms"
    repo.set_image_url.assert_not_awaited()
    service.invalidate_cache.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [_category_service, _room_service])
async def test_upload_file_rejects_pdf(make):
    service, _ = make()
    with pytest.raises(HTTPException) as exc:
        await service.upload_image_file(FakeUpload(content_type="application/pdf"))
    assert exc.value.status_code == 400


# --- Привязка ---

@pytest.mark.asyncio
async def test_category_attach_writes_and_resyncs(s3_base):
    service, repo = _category_service()
    with patch("app.services.categories.upsert_catalog_item", MagicMock(return_value=None)) as upsert, \
         patch("app.services.categories._spawn") as spawn, \
         patch("app.services.categories.missing_files", AsyncMock(return_value=[])):
        result = await service.attach_image(5, **CATEGORY_IMAGE)

    assert result == CATEGORY_IMAGE
    repo.set_image_url.assert_awaited_once_with(5, CATEGORY_IMAGE["image_url"], CATEGORY_IMAGE["thumbnail_url"])
    service.invalidate_catalog_cache.assert_awaited_once()
    spawn.assert_called_once()
    upsert.assert_called_once()


@pytest.mark.asyncio
async def test_room_attach_writes_and_resyncs(s3_base):
    service, repo = _room_service()
    with patch("app.services.rooms.upsert_catalog_item", MagicMock(return_value=None)) as upsert, \
         patch("app.services.rooms._spawn") as spawn, \
         patch("app.services.rooms.missing_files", AsyncMock(return_value=[])):
        result = await service.attach_image(3, **ROOM_IMAGE)

    assert result == ROOM_IMAGE
    repo.set_image_url.assert_awaited_once_with(3, ROOM_IMAGE["image_url"], ROOM_IMAGE["thumbnail_url"])
    service.invalidate_cache.assert_awaited_once_with(3)
    spawn.assert_called_once()
    upsert.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make, image, detail",
    [
        (_category_service, {"image_url": "https://evil.example/x.png", "thumbnail_url": "https://evil.example/x.png"},
         "адрес не наш"),
        # Чужая папка бакета: снимок комнаты в категорию не ставится.
        (_category_service, ROOM_IMAGE, "адрес не наш"),
        (_room_service, CATEGORY_IMAGE, "адрес не наш"),
        (_room_service, {"image_url": f"{S3_BASE}/rooms/abc.png",
                         "thumbnail_url": f"{S3_BASE}/rooms/other_thumb512.webp"}, "Превью"),
    ],
)
async def test_attach_rejects_foreign_urls(s3_base, make, image, detail):
    service, repo = make()
    with pytest.raises(HTTPException) as exc:
        await service.attach_image(1, **image)
    assert exc.value.status_code == 422
    assert detail in exc.value.detail
    repo.set_image_url.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make, module, image",
    [(_category_service, "categories", CATEGORY_IMAGE), (_room_service, "rooms", ROOM_IMAGE)],
)
async def test_attach_refuses_address_without_file(s3_base, make, module, image):
    service, repo = make()
    with patch(f"app.services.{module}.missing_files", AsyncMock(return_value=[image["image_url"]])):
        with pytest.raises(HTTPException) as exc:
            await service.attach_image(1, **image)
    assert exc.value.status_code == 422
    assert exc.value.detail == "Фото нужно загрузить заново"
    repo.set_image_url.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "make, image", [(_category_service, CATEGORY_IMAGE), (_room_service, ROOM_IMAGE)],
)
async def test_attach_unknown_card_is_404(s3_base, make, image):
    service, repo = make(exists=False)
    with pytest.raises(HTTPException) as exc:
        await service.attach_image(1, **image)
    assert exc.value.status_code == 404
    repo.set_image_url.assert_not_awaited()


# --- Ручки ---

@pytest.fixture
def client():
    redis = AsyncMock()
    redis.get = AsyncMock(return_value=None)
    app.dependency_overrides[get_db_pool] = lambda: MagicMock()
    app.dependency_overrides[get_redis] = lambda: redis
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


async def _admin():
    return {"id": 1, "username": "admin", "user_type": UserType.ADMIN}


async def _specialist():
    return {"id": 2, "username": "user", "user_type": UserType.SPECIALIST}


@patch("app.services.categories.CategoryService.upload_image_file", new_callable=AsyncMock)
def test_category_upload_endpoint(mock_upload, client):
    app.dependency_overrides[require_admin] = _admin
    mock_upload.return_value = CATEGORY_IMAGE
    resp = client.post("/api/categories/images/upload", files={"file": ("a.png", b"x", "image/png")})
    assert resp.status_code == 201
    assert resp.json() == CATEGORY_IMAGE


@patch("app.services.categories.CategoryService.attach_image", new_callable=AsyncMock)
def test_category_attach_endpoint(mock_attach, client):
    app.dependency_overrides[require_admin] = _admin
    mock_attach.return_value = CATEGORY_IMAGE
    resp = client.put("/api/categories/5/image", json=CATEGORY_IMAGE)
    assert resp.status_code == 200
    mock_attach.assert_awaited_once_with(5, CATEGORY_IMAGE["image_url"], CATEGORY_IMAGE["thumbnail_url"])


def test_category_endpoints_need_admin(client):
    app.dependency_overrides[security.get_current_user] = _specialist
    assert client.post(
        "/api/categories/images/upload", files={"file": ("a.png", b"x", "image/png")}
    ).status_code in (401, 403)
    assert client.put("/api/categories/5/image", json=CATEGORY_IMAGE).status_code in (401, 403)


@patch("app.services.rooms.RoomService.upload_image_file", new_callable=AsyncMock)
def test_room_upload_endpoint(mock_upload, client):
    app.dependency_overrides[security.get_current_user] = _admin
    mock_upload.return_value = ROOM_IMAGE
    resp = client.post("/api/rooms/images/upload", files={"file": ("a.png", b"x", "image/png")})
    assert resp.status_code == 201
    assert resp.json() == ROOM_IMAGE


@patch("app.services.rooms.RoomService.attach_image", new_callable=AsyncMock)
def test_room_attach_endpoint(mock_attach, client):
    app.dependency_overrides[security.get_current_user] = _admin
    mock_attach.return_value = ROOM_IMAGE
    resp = client.put("/api/rooms/3/image", json=ROOM_IMAGE)
    assert resp.status_code == 200
    mock_attach.assert_awaited_once_with(3, ROOM_IMAGE["image_url"], ROOM_IMAGE["thumbnail_url"])


def test_room_endpoints_need_admin(client):
    app.dependency_overrides[security.get_current_user] = _specialist
    assert client.post(
        "/api/rooms/images/upload", files={"file": ("a.png", b"x", "image/png")}
    ).status_code == 403
    assert client.put("/api/rooms/3/image", json=ROOM_IMAGE).status_code == 403
