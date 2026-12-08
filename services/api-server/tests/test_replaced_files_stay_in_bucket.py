"""Что происходит с прежним файлом, когда картинку профиля заменяют или убирают.

Ключи адресуются содержимым: тот же логотип, аватар или картинка раздела может
стоять у другой записи, и удаление «своего» старого файла оставило бы её без
картинки. Так пропали фото проекта 283 (см. tests/test_project_images.py).

Логотип компании и аватар специалиста — чужие изображения, и убранное человеком
не должно оставаться в открытом бакете. Поэтому прежний файл стирается, но
только ПОСЛЕ того, как новая ссылка записана, и только если он больше ни у
кого не стоит. Раньше он стирался до загрузки нового: отказ загрузки (слишком
большой кадр, сбой хранилища) оставлял запись со ссылкой на удалённый файл.

Картинки категорий и комнат — наш собственный контент: их прежние файлы просто
остаются, сирот подбирает scripts/cleanup_orphan_s3.py.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models import UserType
from app.services.categories import CategoryService
from app.services.companies import CompanyService
from app.services.rooms import RoomService
from app.services.specialists import SpecialistService

OLD = "https://storage.yandexcloud.net/blagoustroymediadev/x/old.jpg"
OLD_THUMB = "https://storage.yandexcloud.net/blagoustroymediadev/x/old_thumb512.webp"
UPLOADED = {
    "public_url": "https://storage.yandexcloud.net/blagoustroymediadev/x/new.jpg",
    "variants": {"thumbnail": "https://storage.yandexcloud.net/blagoustroymediadev/x/new_thumb512.webp"},
}
OWNER = {"id": 1, "user_type": UserType.COMPANY}


def _file(content_type: str = "image/png"):
    file = MagicMock()
    file.content_type = content_type
    file.filename = "picture.png"
    file.read = AsyncMock(return_value=b"bytes")
    return file


def _deleted_keys(bucket) -> set[str]:
    return {call.kwargs["Key"] for call in bucket.delete_object.await_args_list}


def _no_indexing(module: str):
    """Фоновая индексация тут не проверяется — корутины закрываем, чтобы не текли."""
    def close(coro, **kwargs):
        coro.close()

    return patch(f"app.services.{module}.ts_sync.schedule", side_effect=close)


# --- Логотип компании -------------------------------------------------------

def _company_service():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 7, "user_id": 1, "logo": OLD, "logo_thumbnail": OLD_THUMB})
    repo.update = AsyncMock()
    repo.logo_in_use = AsyncMock(return_value=False)
    return CompanyService(repo), repo


def _company_patches(upload):
    return (
        patch("app.services.companies.upload_image", upload),
        patch("app.services.companies.record_user_activity", AsyncMock()),
        patch("app.services.companies.ts_sync.fetch_and_upsert_company", AsyncMock()),
        _no_indexing("companies"),
    )


@pytest.mark.asyncio
async def test_replacing_logo_removes_old_file_after_new_link_is_stored(bucket):
    service, repo = _company_service()
    order = []
    repo.update = AsyncMock(side_effect=lambda *a, **k: order.append("update"))
    bucket.delete_object = AsyncMock(side_effect=lambda **k: order.append("delete"))
    p1, p2, p3, p4 = _company_patches(AsyncMock(return_value=UPLOADED))

    with p1, p2, p3, p4:
        result = await service.upload_logo(7, _file(), OWNER)

    assert result["logo_url"] == UPLOADED["public_url"]
    assert order[0] == "update"
    repo.logo_in_use.assert_awaited_once_with(OLD)
    assert "x/old.jpg" in _deleted_keys(bucket)


@pytest.mark.asyncio
async def test_replacing_logo_keeps_old_file_someone_else_uses(bucket):
    """«Кто-то ещё» — это и сама компания, загрузившая тот же файл заново:
    ключ совпал, новая ссылка равна старой, и стирать нечего."""
    service, repo = _company_service()
    repo.logo_in_use = AsyncMock(return_value=True)
    p1, p2, p3, p4 = _company_patches(AsyncMock(return_value=UPLOADED))

    with p1, p2, p3, p4:
        await service.upload_logo(7, _file(), OWNER)

    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_logo_stays_when_usage_check_fails(bucket):
    """Не смогли проверить — не удаляем: лишний файл дешевле битой карточки."""
    service, repo = _company_service()
    repo.logo_in_use = AsyncMock(side_effect=RuntimeError("db down"))
    p1, p2, p3, p4 = _company_patches(AsyncMock(return_value=UPLOADED))

    with p1, p2, p3, p4:
        result = await service.upload_logo(7, _file(), OWNER)

    assert result["logo_url"] == UPLOADED["public_url"]
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_failed_logo_upload_leaves_old_file_alone(bucket):
    """Раньше старый логотип стирался до загрузки нового: отказ загрузки
    оставлял компанию со ссылкой на удалённый файл."""
    service, repo = _company_service()
    p1, p2, p3, p4 = _company_patches(AsyncMock(side_effect=HTTPException(400, "Слишком большое изображение")))

    with p1, p2, p3, p4:
        with pytest.raises(HTTPException):
            await service.upload_logo(7, _file(), OWNER)

    repo.update.assert_not_awaited()
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_deleting_logo_removes_file(bucket):
    service, repo = _company_service()
    p1, p2, p3, p4 = _company_patches(AsyncMock())

    with p1, p2, p3, p4:
        await service.delete_logo(7, OWNER)

    assert repo.update.await_args.args[0].logo is None
    assert "x/old.jpg" in _deleted_keys(bucket)


@pytest.mark.asyncio
async def test_deleting_logo_keeps_file_another_company_uses(bucket):
    service, repo = _company_service()
    repo.logo_in_use = AsyncMock(return_value=True)
    p1, p2, p3, p4 = _company_patches(AsyncMock())

    with p1, p2, p3, p4:
        await service.delete_logo(7, OWNER)

    bucket.delete_object.assert_not_awaited()


# --- Аватар специалиста -----------------------------------------------------

def _specialist_service():
    repo = MagicMock()
    repo.pool = MagicMock()
    specialist = {"id": 5, "user_id": 10}
    repo.get_by_user_id = AsyncMock(return_value=specialist)
    repo.get_by_id = AsyncMock(return_value=specialist)
    repo.get_avatar_urls = AsyncMock(return_value=(OLD, OLD_THUMB))
    repo.update_avatar = AsyncMock()
    repo.update_specialist = AsyncMock()
    repo.avatar_in_use = AsyncMock(return_value=False)
    service = SpecialistService(repo)
    service._resync_video_author = MagicMock()
    return service, repo


_AVATAR_CALLS = [
    ("upload_my_avatar", lambda: (10, _file("image/jpeg")), (5, UPLOADED["public_url"], None)),
    ("upload_avatar", lambda: (5, _file("image/jpeg")), (5, UPLOADED["public_url"], None)),
    ("delete_my_avatar", lambda: (10,), (5, None, None)),
    ("delete_avatar", lambda: (5,), (5, None, None)),
]


async def _change_avatar(service, method, args, upload=None):
    with (
        patch("app.services.specialists.upload_image", upload or AsyncMock(return_value=UPLOADED)),
        patch("app.services.specialists.record_user_activity", AsyncMock()),
        _no_indexing("specialists"),
    ):
        await getattr(service, method)(*args())


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "args", "stored"), _AVATAR_CALLS)
async def test_avatar_change_removes_old_files_after_new_link_is_stored(bucket, method, args, stored):
    """Превью аватара — отдельный файл, который грузит клиент: уходят оба."""
    service, repo = _specialist_service()
    order = []
    repo.update_avatar = AsyncMock(side_effect=lambda *a: order.append("update"))
    bucket.delete_object = AsyncMock(side_effect=lambda **k: order.append("delete"))

    await _change_avatar(service, method, args)

    repo.update_avatar.assert_awaited_once_with(*stored)
    assert order[0] == "update"
    assert {"x/old.jpg", "x/old_thumb512.webp"} <= _deleted_keys(bucket)


@pytest.mark.asyncio
@pytest.mark.parametrize(("method", "args", "stored"), _AVATAR_CALLS)
async def test_avatar_change_keeps_files_someone_else_uses(bucket, method, args, stored):
    service, repo = _specialist_service()
    repo.avatar_in_use = AsyncMock(return_value=True)

    await _change_avatar(service, method, args)

    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["upload_my_avatar", "upload_avatar"])
async def test_failed_avatar_upload_leaves_old_files_alone(bucket, method):
    service, repo = _specialist_service()
    args = (lambda: (10, _file("image/jpeg"))) if method == "upload_my_avatar" else (lambda: (5, _file("image/jpeg")))

    with pytest.raises(HTTPException):
        await _change_avatar(service, method, args,
                             upload=AsyncMock(side_effect=HTTPException(400, "Слишком большое изображение")))

    repo.update_avatar.assert_not_awaited()
    bucket.delete_object.assert_not_awaited()


# --- Картинка категории и комнаты -------------------------------------------

def _category_service():
    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 3, "image_url": OLD, "thumbnail_url": OLD_THUMB})
    repo.set_image_url = AsyncMock()
    return CategoryService(repo, MagicMock(delete=AsyncMock())), repo


def _room_service():
    repo = MagicMock()
    repo.get_by_id = AsyncMock(return_value={"id": 3, "image_url": OLD, "thumbnail_url": OLD_THUMB})
    repo.set_image_url = AsyncMock()
    return RoomService(repo, MagicMock(), MagicMock(delete=AsyncMock())), repo


def _catalog_patches(module: str, doc_builder: str):
    """Документ каталога и его отправка тут не проверяются."""
    return (
        patch(f"app.services.{module}.upload_image", AsyncMock(return_value=UPLOADED)),
        patch(f"app.services.{module}.{doc_builder}", MagicMock(return_value={})),
        patch(f"app.services.{module}.upsert_catalog_item", AsyncMock()),
    )


_CATALOG_CASES = [
    (_category_service, "categories", "category_to_doc"),
    (_room_service, "rooms", "room_to_doc"),
]


@pytest.mark.asyncio
@pytest.mark.parametrize(("make", "module", "doc_builder"), _CATALOG_CASES)
async def test_replacing_catalog_image_keeps_old_file(bucket, make, module, doc_builder):
    service, repo = make()
    p1, p2, p3 = _catalog_patches(module, doc_builder)

    with p1, p2, p3:
        result = await service.upload_image(3, _file())

    assert result["image_url"] == UPLOADED["public_url"]
    repo.set_image_url.assert_awaited_once_with(3, UPLOADED["public_url"], UPLOADED["variants"]["thumbnail"])
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize(("make", "module", "doc_builder"), _CATALOG_CASES)
async def test_deleting_catalog_image_keeps_file(bucket, make, module, doc_builder):
    service, repo = make()
    p1, p2, p3 = _catalog_patches(module, doc_builder)

    with p1, p2, p3:
        await service.delete_image(3)

    repo.set_image_url.assert_awaited_once_with(3, None, None)
    bucket.delete_object.assert_not_awaited()
