"""Тесты VideoPostService — mock репозитория и S3-клиента."""
import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.config import settings
from app.exceptions import ForbiddenError, ValidationError, VideoPostNotFound
from app.services.video_posts import VideoPostService

_STAGING_URL = f"{settings.S3_PUBLIC_BASE}/video-posts/1/upload/original.mp4"
_FINAL_URL = f"{settings.S3_PUBLIC_BASE}/video-posts/1/original.mp4"


@pytest.fixture(autouse=True)
def _no_real_redis(monkeypatch):
    """confirm_upload кладёт job в Redis Stream, а SafeRedis подключается лениво
    к настоящему REDIS_URL — без подмены прогон тестов писал мусорные задачи в
    живой стрим разработческого Redis."""
    fake = AsyncMock()
    monkeypatch.setattr("app.services.video_posts.enqueue_transcode_job", fake)
    return fake


@pytest.fixture(autouse=True)
def _fake_s3(monkeypatch):
    """copy_file/delete_file по умолчанию — заглушки: ходить в S3 тестам нечем."""
    monkeypatch.setattr(
        "app.services.video_posts.copy_file",
        AsyncMock(side_effect=lambda url, key: f"{settings.S3_PUBLIC_BASE}/{key}"),
    )
    monkeypatch.setattr("app.services.video_posts.delete_file", AsyncMock(return_value=True))
    monkeypatch.setattr("app.services.video_posts.delete_prefix", AsyncMock(return_value=3))


def _make_repo():
    repo = MagicMock()
    repo.get_specialist_id_by_user_id = AsyncMock(return_value=5)
    repo.get_company_id_by_user_id = AsyncMock(return_value=None)
    repo.create = AsyncMock(return_value={"id": 1, "author_type": "specialist", "author_id": 5,
                                           "status": "pending_upload", "source_url": None})
    repo.set_source_url = AsyncMock(return_value={"id": 1, "status": "pending_upload"})
    repo.mark_queued = AsyncMock(return_value={"id": 1, "status": "queued"})
    repo.get_by_id_raw = AsyncMock(return_value={
        "id": 1, "author_type": "specialist", "author_id": 5,
        "status": "pending_upload", "source_url": _STAGING_URL,
    })
    repo.set_verified = AsyncMock(return_value={"id": 1, "is_verified": True})
    repo.soft_delete = AsyncMock(return_value=True)
    return repo


@pytest.mark.asyncio
async def test_init_upload_resolves_specialist_author_and_returns_post(monkeypatch):
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_generate(**kwargs):
        return {"url": "https://s3", "fields": {"key": kwargs["key"]}}
    monkeypatch.setattr("app.services.video_posts.generate_video_upload_post", fake_generate)

    result = await service.init_upload(
        current_user={"id": 42, "user_type": "specialist"},
        content_type="video/mp4", title="Ремонт кухни", description=None,
    )
    assert result["video_post_id"] == 1
    # Подписывается staging-ключ, не финальный: подпись переживает confirm.
    assert result["upload_fields"]["key"] == "video-posts/1/upload/original.mp4"
    repo.set_source_url.assert_awaited_once()


@pytest.mark.asyncio
async def test_init_upload_derives_extension_from_content_type(monkeypatch):
    """Расширение берётся из content_type, а не из клиентских данных."""
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_generate(**kwargs):
        return {"url": "https://s3", "fields": {"key": kwargs["key"]}}
    monkeypatch.setattr("app.services.video_posts.generate_video_upload_post", fake_generate)

    result = await service.init_upload(
        current_user={"id": 42, "user_type": "specialist"},
        content_type="video/quicktime", title=None, description=None,
    )
    assert result["upload_fields"]["key"] == "video-posts/1/upload/original.mov"


@pytest.mark.asyncio
async def test_init_upload_rejects_bad_content_type():
    repo = _make_repo()
    service = VideoPostService(repo)
    with pytest.raises(ValidationError):
        await service.init_upload(
            current_user={"id": 42, "user_type": "specialist"},
            content_type="application/octet-stream",
            title=None, description=None,
        )


@pytest.mark.asyncio
async def test_confirm_upload_marks_queued_when_object_exists(monkeypatch):
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_get_file_info(url):
        return {"size": 123456, "content_type": "video/mp4"}
    monkeypatch.setattr("app.services.video_posts.get_file_info", fake_get_file_info)

    result = await service.confirm_upload(
        current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
    )
    assert result["status"] == "queued"
    repo.mark_queued.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_confirm_upload_enqueues_transcode_job(monkeypatch, _no_real_redis):
    """confirm_upload должен поставить задачу в Redis Stream, а не только
    перевести статус в queued — иначе воркер никогда не узнает о видео.

    В стрим уходит ФИНАЛЬНЫЙ ключ: воркер не должен качать staging, в который
    клиент может дописать ещё 15 минут по своей подписи.
    """
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_get_file_info(url):
        return {"size": 123456, "content_type": "video/mp4"}
    monkeypatch.setattr("app.services.video_posts.get_file_info", fake_get_file_info)

    await service.confirm_upload(
        current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
    )
    _no_real_redis.assert_awaited_once_with(1, _FINAL_URL)


@pytest.mark.asyncio
async def test_confirm_upload_promotes_file_out_of_staging(monkeypatch):
    """Подпись живёт дольше confirm и отзыву не подлежит — поэтому подтверждённый
    файл переезжает на ключ, куда клиентская подпись писать не разрешает."""
    repo = _make_repo()
    service = VideoPostService(repo)

    monkeypatch.setattr(
        "app.services.video_posts.get_file_info",
        AsyncMock(return_value={"size": 123456, "content_type": "video/mp4"}),
    )
    fake_copy = AsyncMock(return_value=_FINAL_URL)
    monkeypatch.setattr("app.services.video_posts.copy_file", fake_copy)
    fake_delete = AsyncMock(return_value=True)
    monkeypatch.setattr("app.services.video_posts.delete_file", fake_delete)

    await service.confirm_upload(
        current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
    )
    fake_copy.assert_awaited_once_with(_STAGING_URL, "video-posts/1/original.mp4")
    repo.set_source_url.assert_awaited_once_with(1, _FINAL_URL)
    fake_delete.assert_awaited_once_with(_STAGING_URL)


@pytest.mark.asyncio
async def test_confirm_upload_skips_promotion_when_already_final(monkeypatch):
    """confirm мог упасть между copy и mark_queued: повтор не должен копировать
    объект в самого себя — S3 такой запрос отвергает."""
    repo = _make_repo()
    repo.get_by_id_raw = AsyncMock(return_value={
        "id": 1, "author_type": "specialist", "author_id": 5,
        "status": "pending_upload", "source_url": _FINAL_URL,
    })
    service = VideoPostService(repo)

    monkeypatch.setattr(
        "app.services.video_posts.get_file_info",
        AsyncMock(return_value={"size": 123456, "content_type": "video/mp4"}),
    )
    fake_copy = AsyncMock()
    monkeypatch.setattr("app.services.video_posts.copy_file", fake_copy)

    result = await service.confirm_upload(
        current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
    )
    assert result["status"] == "queued"
    fake_copy.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_upload_fails_when_object_missing(monkeypatch):
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_get_file_info(url):
        return None
    monkeypatch.setattr("app.services.video_posts.get_file_info", fake_get_file_info)

    with pytest.raises(ValidationError):
        await service.confirm_upload(
            current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
        )
    repo.mark_queued.assert_not_awaited()


@pytest.mark.asyncio
async def test_confirm_upload_rejects_and_deletes_oversized_object(monkeypatch):
    """Defense in depth: даже если S3-политика почему-то пропустила объект
    больше лимита, confirm не должен молча ставить его в очередь."""
    repo = _make_repo()
    service = VideoPostService(repo)

    async def fake_get_file_info(url):
        return {"size": 2 * 1024 * 1024 * 1024, "content_type": "video/mp4"}  # 2 ГБ > лимита
    monkeypatch.setattr("app.services.video_posts.get_file_info", fake_get_file_info)
    fake_delete = AsyncMock(return_value=True)
    monkeypatch.setattr("app.services.video_posts.delete_file", fake_delete)

    with pytest.raises(ValidationError):
        await service.confirm_upload(
            current_user={"id": 42, "user_type": "specialist"}, video_post_id=1,
        )
    repo.mark_queued.assert_not_awaited()
    fake_delete.assert_awaited_once()


@pytest.mark.asyncio
async def test_admin_verify_raises_not_found_for_missing_post():
    repo = _make_repo()
    repo.get_by_id_raw = AsyncMock(return_value=None)
    service = VideoPostService(repo)
    with pytest.raises(VideoPostNotFound):
        await service.admin_verify(999, is_verified=True)


@pytest.mark.asyncio
async def test_delete_my_video_forbidden_for_other_author():
    repo = _make_repo()
    # Видео принадлежит specialist_id=5 (см. get_by_id_raw в _make_repo). Чтобы
    # смоделировать «чужого» вызывающего, резолвим user_id=999 в ДРУГОЙ
    # specialist_id (99) — иначе фиксированный AsyncMock(return_value=5) резолвил
    # бы обоих пользователей в одного и того же владельца.
    repo.get_specialist_id_by_user_id = AsyncMock(return_value=99)
    service = VideoPostService(repo)
    with pytest.raises(ForbiddenError):
        await service.delete_my_video(
            current_user={"id": 999, "user_type": "specialist"}, video_post_id=1,
        )


@pytest.mark.asyncio
async def test_delete_my_video_wipes_s3_prefix(monkeypatch):
    """Soft-delete закрывает доступ только через наш API. Бакет public-read,
    и сохранённый hls_master_url продолжал бы играть — поэтому файлы сносятся
    физически, всем префиксом (имена HLS-сегментов задаёт транскодер)."""
    fake_delete_prefix = AsyncMock(return_value=7)
    monkeypatch.setattr("app.services.video_posts.delete_prefix", fake_delete_prefix)
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    repo = _make_repo()
    service = VideoPostService(repo)

    await service.delete_my_video(
        current_user={"id": 1, "user_type": "specialist"}, video_post_id=1,
    )

    repo.soft_delete.assert_awaited_once_with(1)
    fake_delete_prefix.assert_awaited_once_with("video-posts/1/")


@pytest.mark.asyncio
async def test_delete_my_video_leaves_s3_alone_for_other_author(monkeypatch):
    """Отказ по правам не должен успеть тронуть файлы: проверка владения идёт
    до любых операций с хранилищем."""
    fake_delete_prefix = AsyncMock(return_value=0)
    monkeypatch.setattr("app.services.video_posts.delete_prefix", fake_delete_prefix)
    repo = _make_repo()
    repo.get_specialist_id_by_user_id = AsyncMock(return_value=99)
    service = VideoPostService(repo)

    with pytest.raises(ForbiddenError):
        await service.delete_my_video(
            current_user={"id": 999, "user_type": "specialist"}, video_post_id=1,
        )
    fake_delete_prefix.assert_not_awaited()
    repo.soft_delete.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_my_video_skips_s3_when_row_already_deleted(monkeypatch):
    """Гонка двух DELETE: строку уже пометили удалённой, файлы снёс первый
    вызов. Второй не должен ходить в S3 — удалять там нечего."""
    fake_delete_prefix = AsyncMock(return_value=0)
    monkeypatch.setattr("app.services.video_posts.delete_prefix", fake_delete_prefix)
    repo = _make_repo()
    repo.soft_delete = AsyncMock(return_value=False)
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.delete_my_video(
            current_user={"id": 1, "user_type": "specialist"}, video_post_id=1,
        )
    fake_delete_prefix.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_my_video_survives_storage_failure(monkeypatch):
    """Недоступное хранилище не отменяет удаление: запись уже недоступна через
    API, и ронять запрос ради осиротевших объектов смысла нет."""
    monkeypatch.setattr("app.services.video_posts.delete_prefix", AsyncMock(return_value=0))
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    repo = _make_repo()
    service = VideoPostService(repo)

    await service.delete_my_video(
        current_user={"id": 1, "user_type": "specialist"}, video_post_id=1,
    )
    repo.soft_delete.assert_awaited_once_with(1)


_HLS_URL = f"{settings.S3_PUBLIC_BASE}/video-posts/1/hls/master.m3u8"


def _unmoderated_row() -> dict:
    return {
        "id": 1, "author_type": "specialist", "author_id": 5,
        "status": "ready", "is_verified": False, "hls_master_url": _HLS_URL,
    }


@pytest.mark.asyncio
async def test_get_playlist_url_returns_master_of_public_video():
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value={"id": 1, "hls_master_url": _HLS_URL})
    service = VideoPostService(repo)

    assert await service.get_playlist_url(1) == _HLS_URL
    repo.get_public_by_id.assert_awaited_once_with(1)


@pytest.mark.asyncio
async def test_get_playlist_url_404_for_non_public_video():
    """Фильтр ready/verified/active живёт в get_public_by_id — непубличное видео
    приходит сюда как None, и анониму адрес отдавать нельзя."""
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value=None)
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.get_playlist_url(1)


@pytest.mark.asyncio
async def test_get_playlist_url_404_when_master_missing():
    """Колонка nullable: без этой проверки редирект ушёл бы на None → 500."""
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value={"id": 1, "hls_master_url": None})
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.get_playlist_url(1)


@pytest.mark.asyncio
async def test_get_playlist_url_admin_sees_unmoderated_video():
    """Админу видео надо отсмотреть, чтобы промодерировать, а адрес из индекса
    он больше взять не может — значит ручка обязана отдать его до модерации."""
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value=None)
    repo.get_by_id_raw = AsyncMock(return_value=_unmoderated_row())
    service = VideoPostService(repo)

    assert await service.get_playlist_url(1, {"id": 9, "user_type": "admin"}) == _HLS_URL


@pytest.mark.asyncio
async def test_get_playlist_url_author_sees_own_unmoderated_video():
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value=None)
    repo.get_by_id_raw = AsyncMock(return_value=_unmoderated_row())
    service = VideoPostService(repo)

    assert await service.get_playlist_url(
        1, {"id": 1, "user_type": "specialist"}
    ) == _HLS_URL


@pytest.mark.asyncio
async def test_get_playlist_url_404_for_stranger():
    """Чужое непубличное видео для постороннего не существует — 404, а не 403:
    иначе ручка стала бы способом перебирать id."""
    repo = _make_repo()
    repo.get_public_by_id = AsyncMock(return_value=None)
    repo.get_specialist_id_by_user_id = AsyncMock(return_value=77)
    repo.get_by_id_raw = AsyncMock(return_value=_unmoderated_row())
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.get_playlist_url(1, {"id": 2, "user_type": "specialist"})


# --- Передача ролика автору ---
#
# Владение видео — это пара (author_type, author_id): по ней резолвится и
# scoped-ключ «мои видео», и подпись автора в документе Typesense. Поэтому
# передача проверяется именно по ней, а не по отдельному флагу.


def _make_admin_video_repo():
    repo = _make_repo()
    repo.get_by_id_raw = AsyncMock(return_value={
        "id": 1, "author_type": "admin", "author_id": 42,
        "status": "ready", "source_url": _FINAL_URL,
    })
    repo.specialist_exists = AsyncMock(return_value=True)
    repo.company_exists = AsyncMock(return_value=True)
    repo.set_author = AsyncMock(side_effect=lambda vid, atype, aid: {
        "id": vid, "author_type": atype, "author_id": aid, "status": "ready",
    })
    return repo


@pytest.mark.asyncio
async def test_admin_transfer_to_specialist_changes_author(monkeypatch):
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    repo = _make_admin_video_repo()
    service = VideoPostService(repo)

    result = await service.admin_transfer(1, "specialist", 7)

    repo.set_author.assert_awaited_once_with(1, "specialist", 7)
    assert (result["author_type"], result["author_id"]) == ("specialist", 7)


@pytest.mark.asyncio
async def test_admin_transfer_to_company_checks_company_table(monkeypatch):
    """Существование получателя проверяется по его таблице: id специалистов и
    компаний идут из разных последовательностей."""
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    repo = _make_admin_video_repo()
    service = VideoPostService(repo)

    result = await service.admin_transfer(1, "company", 3)

    repo.company_exists.assert_awaited_once_with(3)
    repo.specialist_exists.assert_not_awaited()
    assert (result["author_type"], result["author_id"]) == ("company", 3)


@pytest.mark.asyncio
async def test_admin_transfer_rejects_video_of_another_author():
    """Ролик компании админ не отбирает: у него свой кабинет и свой автор."""
    repo = _make_admin_video_repo()
    repo.get_by_id_raw = AsyncMock(return_value={
        "id": 1, "author_type": "company", "author_id": 3,
        "status": "ready", "source_url": _FINAL_URL,
    })
    service = VideoPostService(repo)

    with pytest.raises(ValidationError):
        await service.admin_transfer(1, "specialist", 7)
    repo.set_author.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_transfer_rejects_unknown_specialist():
    repo = _make_admin_video_repo()
    repo.specialist_exists = AsyncMock(return_value=False)
    service = VideoPostService(repo)

    with pytest.raises(ValidationError):
        await service.admin_transfer(1, "specialist", 999)
    repo.set_author.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_transfer_rejects_unknown_company():
    repo = _make_admin_video_repo()
    repo.company_exists = AsyncMock(return_value=False)
    service = VideoPostService(repo)

    with pytest.raises(ValidationError):
        await service.admin_transfer(1, "company", 999)
    repo.set_author.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_transfer_raises_not_found_for_missing_post():
    repo = _make_admin_video_repo()
    repo.get_by_id_raw = AsyncMock(return_value=None)
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.admin_transfer(999, "specialist", 7)


# --- Админская правка и удаление чужого ролика ---
#
# Пути отдельные от /me/*: те проверяют владение (_get_owned) и для чужого
# видео дали бы ForbiddenError. Права проверяет роутер, сервис проверяет только
# существование записи.


def _make_foreign_video_repo():
    """Ролик компании — то есть чужой и для админа, и для тестового специалиста."""
    repo = _make_repo()
    repo.get_by_id_raw = AsyncMock(return_value={
        "id": 1, "author_type": "company", "author_id": 3,
        "status": "ready", "source_url": _FINAL_URL,
    })
    repo.update_fields = AsyncMock(side_effect=lambda vid, fields: {"id": vid, **fields})
    return repo


class _AdminUpdate:
    def __init__(self, title=None, description=None):
        self.title = title
        self.description = description


@pytest.mark.asyncio
async def test_admin_update_changes_title_of_foreign_video(monkeypatch):
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    repo = _make_foreign_video_repo()
    service = VideoPostService(repo)

    result = await service.admin_update(1, _AdminUpdate(title="Исправленный заголовок"))

    repo.update_fields.assert_awaited_once_with(1, {"title": "Исправленный заголовок"})
    assert result["title"] == "Исправленный заголовок"


@pytest.mark.asyncio
async def test_admin_update_rejects_empty_payload():
    repo = _make_foreign_video_repo()
    service = VideoPostService(repo)

    with pytest.raises(ValidationError):
        await service.admin_update(1, _AdminUpdate())
    repo.update_fields.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_update_raises_not_found_for_missing_post():
    repo = _make_foreign_video_repo()
    repo.get_by_id_raw = AsyncMock(return_value=None)
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.admin_update(999, _AdminUpdate(title="x"))
    repo.update_fields.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_delete_wipes_s3_prefix_of_foreign_video(monkeypatch):
    """Снос префикса обязателен: бакет public-read, и один только deleted_at
    оставил бы ролик играющим по сохранённому hls_master_url."""
    monkeypatch.setattr("app.services.video_posts.schedule", lambda coro: coro.close())
    delete_prefix = AsyncMock(return_value=7)
    monkeypatch.setattr("app.services.video_posts.delete_prefix", delete_prefix)
    repo = _make_foreign_video_repo()
    service = VideoPostService(repo)

    await service.admin_delete(1)

    repo.soft_delete.assert_awaited_once_with(1)
    delete_prefix.assert_awaited_once_with("video-posts/1/")


@pytest.mark.asyncio
async def test_admin_delete_raises_not_found_for_missing_post(monkeypatch):
    delete_prefix = AsyncMock(return_value=0)
    monkeypatch.setattr("app.services.video_posts.delete_prefix", delete_prefix)
    repo = _make_foreign_video_repo()
    repo.get_by_id_raw = AsyncMock(return_value=None)
    service = VideoPostService(repo)

    with pytest.raises(VideoPostNotFound):
        await service.admin_delete(999)
    repo.soft_delete.assert_not_awaited()
    delete_prefix.assert_not_awaited()
