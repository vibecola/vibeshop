"""Освобождение файла после удаления строки: стирается только ничей.

Удалённое человеком фото не должно оставаться в открытом бакете — но ключи
адресуются содержимым, и тот же объект может стоять у другого поставщика, в
другом проекте или в снимке чужого заказа. Так пропали фото проекта 283: админ
убрал дубли, а файлы были общими с оставшимися экземплярами.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from botocore.exceptions import ClientError

from app.config import settings
from app.services import file_release

BASE = settings.S3_PUBLIC_BASE
PHOTO = f"{BASE}/products/aaa.jpg"
THUMB = f"{BASE}/products/aaa_thumb512.webp"
OTHER = f"{BASE}/products/bbb.jpg"
OTHER_THUMB = f"{BASE}/products/bbb_thumb512.webp"


def _deleted(bucket) -> set[str]:
    return {call.kwargs["Key"] for call in bucket.delete_object.await_args_list}


def _references(*urls):
    return patch(
        "app.services.file_release.AccountContentRepository.referenced_elsewhere",
        AsyncMock(return_value=set(urls)),
    )


@pytest.mark.asyncio
async def test_unreferenced_file_is_deleted_with_its_thumbnail(bucket):
    with _references() as query:
        removed = await file_release.release_files(MagicMock(), [PHOTO, THUMB])

    # «Кто угодно», а не «кто-то кроме меня»: своя строка к этому моменту удалена.
    query.assert_awaited_once_with([PHOTO, THUMB], None, None)
    assert removed == 1
    assert {"products/aaa.jpg", "products/aaa_thumb512.webp"} <= _deleted(bucket)


@pytest.mark.asyncio
async def test_file_someone_references_stays(bucket):
    with _references(PHOTO):
        removed = await file_release.release_files(MagicMock(), [PHOTO, THUMB, OTHER, OTHER_THUMB])

    assert removed == 1
    deleted = _deleted(bucket)
    assert "products/bbb.jpg" in deleted
    assert not {k for k in deleted if k.startswith("products/aaa")}


@pytest.mark.asyncio
async def test_reference_to_thumbnail_keeps_the_original(bucket):
    """Снимок заказа хранит адрес превью: оригинал и превью — одна судьба."""
    with _references(THUMB):
        removed = await file_release.release_files(MagicMock(), [PHOTO, THUMB])

    assert removed == 0
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_nothing_is_deleted_when_the_check_fails(bucket):
    """Не смогли проверить — не удаляем: лишний файл дешевле битой карточки."""
    with patch(
        "app.services.file_release.AccountContentRepository.referenced_elsewhere",
        AsyncMock(side_effect=RuntimeError("db down")),
    ):
        removed = await file_release.release_files(MagicMock(), [PHOTO, THUMB])

    assert removed == 0
    bucket.delete_object.assert_not_awaited()


@pytest.mark.asyncio
async def test_foreign_address_is_never_deleted(bucket):
    """Адрес не из нашего бакета: разбор ключа «на глаз» стёр бы чужой объект."""
    with _references() as query:
        removed = await file_release.release_files(MagicMock(), ["https://example.com/blagoustroy/x.jpg"])

    assert removed == 0
    query.assert_not_awaited()
    bucket.delete_object.assert_not_awaited()


def test_schedule_skips_empty_and_repeated_addresses(released):
    pool = MagicMock()

    file_release.schedule_release(pool, PHOTO, None, "", THUMB, PHOTO)
    file_release.schedule_release(pool, None, "")

    assert released == [[PHOTO, THUMB]]


@pytest.mark.asyncio
async def test_release_waits_before_checking(bucket):
    """Выдержка закрывает форму, где фото убрали и тут же выбрали заново:
    удаления при сохранении идут раньше привязки, и без паузы файл ушёл бы
    за секунду до того, как на него снова появится ссылка."""
    order = []

    async def sleep(seconds):
        order.append(("sleep", seconds))

    async def check(self, urls, company_id, specialist_id):
        order.append(("check", None))
        return set()

    with (
        patch("app.services.file_release.asyncio.sleep", sleep),
        patch("app.services.file_release.AccountContentRepository.referenced_elsewhere", check),
    ):
        await file_release._release_later(MagicMock(), [PHOTO], 120)

    assert order == [("sleep", 120), ("check", None)]
    assert "products/aaa.jpg" in _deleted(bucket)


def _head_error(code: str) -> ClientError:
    return ClientError({"Error": {"Code": code}}, "HeadObject")


@pytest.mark.asyncio
async def test_missing_files_reports_only_what_is_really_absent(bucket):
    async def head(Bucket, Key):
        if Key == "products/aaa.jpg":
            raise _head_error("404")
        if Key == "products/bbb.jpg":
            raise _head_error("SlowDown")  # сбой хранилища — не повод отказывать в сохранении
        return {}

    bucket.head_object = AsyncMock(side_effect=head)

    missing = await file_release.missing_files([PHOTO, OTHER, THUMB])

    assert missing == [PHOTO]
