"""Логотип компании и портрет специалиста грузятся при выборе, ставятся при сохранении.

Загрузка (`POST .../logo/upload`, `.../avatar/upload`) кладёт файл в бакет и
ничего не пишет в карточку: «Отмена» в форме не должна оставлять новую картинку
на сайте. Привязка (`PUT .../logo`, `.../avatar`) принимает адреса, которые
пишет клиент, — поэтому проверяет, что они наши и что файл ещё есть, и делает
всё то же, что старая ручка: освобождает прежний файл после записи новой
ссылки, переиндексирует карточку и подпись в роликах, пишет журнал.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.config import settings
from app.models import UserType
from app.services.companies import CompanyService
from app.services.specialists import SpecialistService

BASE = settings.S3_PUBLIC_BASE
LOGO = f"{BASE}/companies/logos/abc.png"
LOGO_THUMB = f"{BASE}/companies/logos/abc_thumb512.webp"
OLD_LOGO = f"{BASE}/companies/logos/old.png"
AVATAR = f"{BASE}/specialists/avatars/abc.jpg"
AVATAR_THUMB = f"{BASE}/specialists/avatars/thumbnails/def.png"
OLD_AVATAR = f"{BASE}/specialists/avatars/old.jpg"
OLD_AVATAR_THUMB = f"{BASE}/specialists/avatars/thumbnails/old.png"

OWNER = {"id": 1, "user_type": UserType.COMPANY}
STRANGER = {"id": 2, "user_type": UserType.COMPANY}


def _file(content_type: str = "image/png"):
    file = MagicMock()
    file.content_type = content_type
    file.filename = "picture.png"
    return file


def _close(coro, **kwargs):
    coro.close()


# --- Логотип ----------------------------------------------------------------

def _company_service():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 7, "user_id": 1, "logo": OLD_LOGO, "logo_thumbnail": None})
    repo.update = AsyncMock()
    repo.logo_in_use = AsyncMock(return_value=False)
    return CompanyService(repo), repo


@pytest.mark.asyncio
async def test_logo_upload_writes_nothing_to_the_card():
    service, repo = _company_service()
    upload = AsyncMock(return_value={"public_url": LOGO, "variants": {"thumbnail": LOGO_THUMB}})
    with patch("app.services.companies.upload_image_stream", upload):
        result = await service.upload_logo_file(7, _file(), OWNER)

    assert result == {"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB}
    assert upload.await_args.kwargs["bucket"] == "companies/logos"
    assert upload.await_args.kwargs["generate_thumbnail"] is True
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_logo_upload_refuses_foreign_company():
    service, _ = _company_service()
    with pytest.raises(HTTPException) as exc:
        await service.upload_logo_file(7, _file(), STRANGER)
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_logo_upload_refuses_non_image_type():
    service, _ = _company_service()
    with pytest.raises(HTTPException) as exc:
        await service.upload_logo_file(7, _file("application/pdf"), OWNER)
    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_attach_logo_stores_link_releases_old_and_resyncs(bucket):
    service, repo = _company_service()
    order = []
    repo.update = AsyncMock(side_effect=lambda *a, **k: order.append("update"))
    repo.logo_in_use = AsyncMock(side_effect=lambda url: order.append("check") or False)
    activity = AsyncMock()
    with patch("app.services.companies.missing_files", AsyncMock(return_value=[])), \
         patch("app.services.companies.record_user_activity", activity), \
         patch("app.services.companies.ts_sync.fetch_and_upsert_company", MagicMock()), \
         patch("app.services.companies.asyncio.create_task", MagicMock()), \
         patch("app.services.companies.ts_sync.schedule", side_effect=_close) as schedule:
        result = await service.attach_logo(7, LOGO, LOGO_THUMB, OWNER)

    assert result == {"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB}
    stored = repo.update.await_args.args[0]
    assert (stored.logo, stored.logo_thumbnail) == (LOGO, LOGO_THUMB)
    assert order == ["update", "check"]
    repo.logo_in_use.assert_awaited_once_with(OLD_LOGO)
    assert bucket.delete_object.await_count >= 1
    assert schedule.call_args.kwargs["name"] == "resync_author_video_posts:company:7"
    assert activity.await_args.kwargs["metadata"] == {"logo": True}


@pytest.mark.asyncio
@pytest.mark.parametrize("url, thumb", [
    ("https://evil.example/x.png", LOGO_THUMB),
    (f"{BASE}/specialists/avatars/abc.png", f"{BASE}/specialists/avatars/abc_thumb512.webp"),
    (LOGO, f"{BASE}/companies/logos/other_thumb512.webp"),
])
async def test_attach_logo_refuses_foreign_addresses(url, thumb):
    service, repo = _company_service()
    with pytest.raises(HTTPException) as exc:
        await service.attach_logo(7, url, thumb, OWNER)
    assert exc.value.status_code == 422
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_logo_refuses_missing_file():
    service, repo = _company_service()
    with patch("app.services.companies.missing_files", AsyncMock(return_value=[LOGO])):
        with pytest.raises(HTTPException) as exc:
            await service.attach_logo(7, LOGO, LOGO_THUMB, OWNER)
    assert exc.value.status_code == 422
    repo.update.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_logo_refuses_foreign_company():
    service, repo = _company_service()
    with pytest.raises(HTTPException) as exc:
        await service.attach_logo(7, LOGO, LOGO_THUMB, STRANGER)
    assert exc.value.status_code == 403
    repo.update.assert_not_awaited()


# --- Портрет ----------------------------------------------------------------

def _specialist_service():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_user_id = AsyncMock(return_value={"id": 5})
    repo.get_by_id = AsyncMock(return_value={"id": 5})
    repo.get_avatar_urls = AsyncMock(return_value=(OLD_AVATAR, OLD_AVATAR_THUMB))
    repo.update_avatar = AsyncMock()
    repo.avatar_in_use = AsyncMock(return_value=False)
    return SpecialistService(repo), repo


@pytest.mark.asyncio
async def test_avatar_upload_sends_original_and_crop_and_writes_nothing():
    service, repo = _specialist_service()
    upload = AsyncMock(side_effect=[
        {"public_url": AVATAR, "variants": {}},
        {"public_url": AVATAR_THUMB, "variants": {}},
    ])
    with patch("app.services.specialists.upload_image_stream", upload):
        result = await service.upload_avatar_file(_file("image/jpeg"), _file(), user_id=10)

    assert result == {"avatar_url": AVATAR, "thumbnail_url": AVATAR_THUMB}
    buckets = [call.kwargs["bucket"] for call in upload.await_args_list]
    assert buckets == ["specialists/avatars", "specialists/avatars/thumbnails"]
    repo.update_avatar.assert_not_awaited()


@pytest.mark.asyncio
async def test_avatar_upload_for_unknown_specialist_is_404():
    service, repo = _specialist_service()
    repo.get_by_id = AsyncMock(return_value=None)
    from app.exceptions import SpecialistNotFound
    with pytest.raises(SpecialistNotFound):
        await service.upload_avatar_file(_file("image/jpeg"), None, specialist_id=99)


@pytest.mark.asyncio
@pytest.mark.parametrize("kwargs, actor", [({"user_id": 10}, 10), ({"specialist_id": 5}, None)])
async def test_attach_avatar_stores_releases_and_resyncs(bucket, kwargs, actor):
    service, repo = _specialist_service()
    order = []
    repo.update_avatar = AsyncMock(side_effect=lambda *a: order.append("update"))
    repo.avatar_in_use = AsyncMock(side_effect=lambda url: order.append("check") or False)
    activity = AsyncMock()
    with patch("app.services.specialists.missing_files", AsyncMock(return_value=[])), \
         patch("app.services.specialists.record_user_activity", activity), \
         patch("app.services.specialists.ts_sync.schedule", side_effect=_close) as schedule:
        result = await service.attach_avatar(AVATAR, AVATAR_THUMB, **kwargs)

    assert result == {"avatar_url": AVATAR, "thumbnail_url": AVATAR_THUMB}
    repo.update_avatar.assert_awaited_once_with(5, AVATAR, AVATAR_THUMB)
    assert order == ["update", "check", "check"]
    assert bucket.delete_object.await_count >= 2
    assert activity.await_args.kwargs["actor_user_id"] == actor
    # Карточка и подпись в роликах — обе переиндексации.
    assert schedule.call_count == 2


@pytest.mark.asyncio
async def test_attach_avatar_without_crop_is_allowed():
    service, repo = _specialist_service()
    with patch("app.services.specialists.missing_files", AsyncMock(return_value=[])), \
         patch("app.services.specialists.record_user_activity", AsyncMock()), \
         patch("app.services.specialists.ts_sync.schedule", side_effect=_close):
        result = await service.attach_avatar(AVATAR, None, user_id=10)
    assert result == {"avatar_url": AVATAR, "thumbnail_url": None}
    repo.update_avatar.assert_awaited_once_with(5, AVATAR, None)


@pytest.mark.asyncio
@pytest.mark.parametrize("url, thumb", [
    ("https://evil.example/a.jpg", AVATAR_THUMB),
    (AVATAR_THUMB, AVATAR_THUMB),  # кружок вместо оригинала — не та папка
    (AVATAR, f"{BASE}/specialists/avatars/def.png"),  # оригинал вместо кружка
    (f"{BASE}/companies/logos/abc.png", None),
    (AVATAR, f"{BASE}/specialists/avatars/thumbnails/x/y.png"),
])
async def test_attach_avatar_refuses_foreign_addresses(url, thumb):
    service, repo = _specialist_service()
    with pytest.raises(HTTPException) as exc:
        await service.attach_avatar(url, thumb, user_id=10)
    assert exc.value.status_code == 422
    repo.update_avatar.assert_not_awaited()


@pytest.mark.asyncio
async def test_attach_avatar_refuses_missing_file():
    service, repo = _specialist_service()
    with patch("app.services.specialists.missing_files", AsyncMock(return_value=[AVATAR_THUMB])):
        with pytest.raises(HTTPException) as exc:
            await service.attach_avatar(AVATAR, AVATAR_THUMB, user_id=10)
    assert exc.value.status_code == 422
    repo.update_avatar.assert_not_awaited()


# --- Маршруты ---------------------------------------------------------------

@pytest.fixture
def client():
    from fastapi.testclient import TestClient

    from app.database import get_db_pool
    from app.main import app
    from app.utils.security import get_current_user

    user = {"value": {"id": 10, "user_type": UserType.SPECIALIST}}

    async def override_user():
        return user["value"]

    async def override_pool():
        return AsyncMock()

    app.dependency_overrides[get_current_user] = override_user
    app.dependency_overrides[get_db_pool] = override_pool
    try:
        yield TestClient(app), user
    finally:
        app.dependency_overrides = {}


def test_my_avatar_routes_reach_the_service(client):
    http, _ = client
    with patch.object(SpecialistService, "upload_avatar_file",
                      AsyncMock(return_value={"avatar_url": AVATAR, "thumbnail_url": AVATAR_THUMB})) as up, \
         patch.object(SpecialistService, "attach_avatar",
                      AsyncMock(return_value={"avatar_url": AVATAR, "thumbnail_url": None})) as attach:
        r = http.post("/api/specialists/me/avatar/upload",
                      files={"file": ("a.jpg", b"x", "image/jpeg"), "thumbnail": ("t.png", b"y", "image/png")})
        assert r.status_code == 201, r.text
        assert up.await_args.kwargs == {"user_id": 10}

        r = http.put("/api/specialists/me/avatar", json={"avatar_url": AVATAR})
        assert r.status_code == 200, r.text
        assert attach.await_args.args == (AVATAR, None)
        assert attach.await_args.kwargs == {"user_id": 10}


def test_admin_avatar_routes_refuse_non_admin(client):
    http, _ = client
    with patch.object(SpecialistService, "attach_avatar", AsyncMock()) as attach:
        r = http.put("/api/specialists/5/avatar", json={"avatar_url": AVATAR})
    assert r.status_code == 403
    attach.assert_not_awaited()


def test_my_logo_routes_reach_the_service(client):
    http, user = client
    user["value"] = {"id": 1, "user_type": UserType.COMPANY}
    with patch.object(CompanyService, "get_company_by_user_id", AsyncMock(return_value={"id": 7})), \
         patch.object(CompanyService, "upload_logo_file",
                      AsyncMock(return_value={"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB})) as up, \
         patch.object(CompanyService, "attach_logo",
                      AsyncMock(return_value={"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB})) as attach:
        r = http.post("/api/companies/me/logo/upload", files={"file": ("a.png", b"x", "image/png")})
        assert r.status_code == 201, r.text
        assert up.await_args.args[0] == 7

        r = http.put("/api/companies/me/logo", json={"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB})
        assert r.status_code == 200, r.text
        assert attach.await_args.args[:3] == (7, LOGO, LOGO_THUMB)


def test_my_logo_routes_refuse_non_company(client):
    http, _ = client
    r = http.put("/api/companies/me/logo", json={"logo_url": LOGO, "logo_thumbnail": LOGO_THUMB})
    assert r.status_code == 403
