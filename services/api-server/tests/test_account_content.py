"""Контент удалённого аккаунта: сущности гаснут мягко, файлы уходят из S3.

Проверяют то, чего не видно в мокнутом сервисе и что дороже всего стоит ошибок:

- фото и ролики действительно удаляются из бакета (публичный бакет — строка с
  deleted_at не закрывает URL);
- **чужой файл не удаляется**: ключи контент-адресные, и одна и та же
  фотография производителя у двух поставщиков — один объект;
- манифест delete-marker'ов пишется и снимается, то есть возврат возможен;
- отметка удаления — метка времени аккаунта, поэтому восстановление не
  воскрешает то, что было удалено своей жизнью.
"""
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.clients import s3 as real_s3
from app.services.account_content import (
    AccountContentService,
    retire_account_content,
    return_account_content,
)

MIGRATION = (
    Path(__file__).resolve().parent.parent / "migrations" / "179_s3_deleted_objects.sql"
)
DELETED_AT = datetime(2026, 9, 1, 12, 0, tzinfo=UTC)
BASE = "https://storage.example/bucket"


def _service(*, media, shared=(), video_ids=(), pending=()):
    service = AccountContentService(MagicMock())
    repo = MagicMock()
    repo.company_media_urls = AsyncMock(return_value=list(media))
    repo.specialist_media_urls = AsyncMock(return_value=[])
    repo.referenced_elsewhere = AsyncMock(return_value=set(shared))
    repo.video_post_ids = AsyncMock(return_value=list(video_ids))
    repo.soft_delete_company_content = AsyncMock(return_value={"products": 3})
    repo.soft_delete_specialist_content = AsyncMock(return_value={"projects": 1})
    repo.restore_company_content = AsyncMock(return_value={"products": 3})
    repo.restore_specialist_content = AsyncMock(return_value={"projects": 1})
    repo.record_deleted_objects = AsyncMock(side_effect=lambda uid, e: len(e))
    repo.pending_deleted_objects = AsyncMock(return_value=list(pending))
    repo.mark_objects_restored = AsyncMock(return_value=len(pending))
    repo.forget_deleted_objects = AsyncMock(return_value=0)
    service.repo = repo
    return service


def _s3_patch():
    """Замена клиента S3 с честным `key_from_url` и пустым бакетом."""
    s3 = MagicMock()
    s3.key_from_url = lambda url: url[len(BASE) + 1:] if url.startswith(BASE) else url
    # Пара «оригинал + превью» решается настоящей функцией: на моке
    # любой ключ дал бы один и тот же стем, и не удалялось бы ничего.
    s3.key_stem = real_s3.key_stem
    s3.delete_keys = AsyncMock(
        side_effect=lambda keys: [
            {"key": k, "delete_marker_version_id": f"mrk-{k}"} for k in keys
        ]
    )
    s3.delete_prefix_entries = AsyncMock(return_value=[])
    s3.restore_keys = AsyncMock(side_effect=lambda entries: len(entries))
    s3.bucket_versioning = AsyncMock(return_value="Enabled")
    return s3


@pytest.mark.asyncio
async def test_strip_removes_account_files_from_the_bucket():
    """Бакет public-read: флаг в базе не закрывает сохранённый URL."""
    service = _service(media=[f"{BASE}/products/a.jpg", f"{BASE}/products/a_thumb512.webp"])
    s3 = _s3_patch()

    with patch("app.services.account_content.s3", s3):
        result = await service.strip(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    assert s3.delete_keys.await_args.args[0] == [
        "products/a.jpg", "products/a_thumb512.webp",
    ]
    assert result["objects"] == 2
    service.repo.soft_delete_company_content.assert_awaited_once_with(42, DELETED_AT)


@pytest.mark.asyncio
async def test_strip_keeps_a_file_another_account_still_references():
    """Ключи контент-адресные: одно фото производителя — один объект на всех.

    Удалить его «вместе с аккаунтом» значит погасить картинку живому чужому
    товару, и вернуть её будет некому.
    """
    mine = f"{BASE}/products/mine.jpg"
    shared = f"{BASE}/products/shared.jpg"
    service = _service(media=[mine, shared], shared=[shared])
    s3 = _s3_patch()

    with patch("app.services.account_content.s3", s3):
        await service.strip(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    assert s3.delete_keys.await_args.args[0] == ["products/mine.jpg"]


@pytest.mark.asyncio
async def test_strip_keeps_the_original_when_only_its_thumbnail_is_referenced():
    """Оригинал и превью — один снимок и одна судьба.

    Снимок заказа хранит адрес превью (`COALESCE(thumbnail_url, image_url)`), и
    удаление «только оригинала» оставило бы покупателю карточку, которую нечем
    открыть в полный размер.
    """
    original = f"{BASE}/products/a.jpg"
    thumb = f"{BASE}/products/a_thumb512.webp"
    service = _service(media=[original, thumb], shared=[thumb])
    s3 = _s3_patch()

    with patch("app.services.account_content.s3", s3):
        await service.strip(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    assert s3.delete_keys.await_args.args[0] == []


@pytest.mark.asyncio
async def test_strip_wipes_video_prefixes_whole():
    """Имена HLS-сегментов придумывает транскодер — в БД их нет."""
    service = _service(media=[], video_ids=[4, 9])
    s3 = _s3_patch()

    with patch("app.services.account_content.s3", s3):
        await service.strip(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    prefixes = [c.args[0] for c in s3.delete_prefix_entries.await_args_list]
    assert prefixes == ["video-posts/4/", "video-posts/9/"]


@pytest.mark.asyncio
async def test_strip_warns_when_files_cannot_come_back():
    """Бакет без версионирования: удаление окончательное, и это видно сразу."""
    service = _service(media=[f"{BASE}/products/a.jpg"])
    s3 = _s3_patch()
    s3.delete_keys = AsyncMock(
        return_value=[{"key": "products/a.jpg", "delete_marker_version_id": None}]
    )
    s3.bucket_versioning = AsyncMock(return_value="Disabled")

    with patch("app.services.account_content.s3", s3):
        await service.strip(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    s3.bucket_versioning.assert_awaited_once()


@pytest.mark.asyncio
async def test_restore_removes_delete_markers_then_revives_rows():
    """Возврат — снятие delete-marker'ов по сохранённому VersionId."""
    pending = [
        {"id": 1, "object_key": "products/a.jpg", "delete_marker_version_id": "mrk-1"},
        {"id": 2, "object_key": "products/b.jpg", "delete_marker_version_id": "mrk-2"},
    ]
    service = _service(media=[], pending=pending)
    s3 = _s3_patch()

    with patch("app.services.account_content.s3", s3):
        result = await service.restore(
            user_id=7, company_id=42, specialist_id=None, deleted_at=DELETED_AT
        )

    assert [e["delete_marker_version_id"] for e in s3.restore_keys.await_args.args[0]] == [
        "mrk-1", "mrk-2",
    ]
    service.repo.mark_objects_restored.assert_awaited_once_with([1, 2])
    service.repo.restore_company_content.assert_awaited_once_with(42, DELETED_AT)
    assert result["objects"] == 2


@pytest.mark.asyncio
async def test_retire_order_search_then_files():
    """Сначала выдача, потом файлы: удаление файлов — единственный необратимый шаг."""
    calls = []
    ts = MagicMock()
    for name in (
        "delete_company", "delete_all_company_products", "delete_all_author_video_posts",
    ):
        setattr(ts, name, AsyncMock(side_effect=lambda *a, _n=name, **k: calls.append(_n)))
    content = MagicMock()
    content.strip = AsyncMock(side_effect=lambda **k: calls.append("strip"))

    with patch("app.services.account_content.ts_sync", ts), \
         patch("app.services.account_content.AccountContentService", return_value=content):
        await retire_account_content(
            MagicMock(), user_id=7, company_id=42, specialist_id=None,
            deleted_at=DELETED_AT,
        )

    assert calls[-1] == "strip"
    assert calls[0] == "delete_company"


@pytest.mark.asyncio
async def test_retire_stops_company_feeds_before_anything_else(importer_feeds):
    """Импорт посреди удаления воскресил бы товары и вернул бы стёртые фото."""
    calls = []
    ts = MagicMock()
    for name in (
        "delete_company", "delete_all_company_products", "delete_all_author_video_posts",
    ):
        setattr(ts, name, AsyncMock(side_effect=lambda *a, _n=name, **k: calls.append(_n)))
    content = MagicMock()
    content.strip = AsyncMock(side_effect=lambda **k: calls.append("strip"))

    async def feeds(company_id, action):
        calls.append(f"feeds:{action}:{company_id}")
        return 2

    with patch("app.services.account_content.ts_sync", ts), \
         patch("app.services.account_content.AccountContentService", return_value=content), \
         patch("app.clients.catalog_importer._ask", side_effect=feeds):
        await retire_account_content(
            MagicMock(), user_id=7, company_id=42, specialist_id=None,
            deleted_at=DELETED_AT,
        )

    assert calls[0] == "feeds:suspend:42"
    assert calls[-1] == "strip"


@pytest.mark.asyncio
async def test_return_resumes_company_feeds_last(importer_feeds):
    """Импорт должен прийти в уже восстановленный каталог."""
    calls = []
    ts = MagicMock()
    for name in (
        "fetch_and_upsert_company", "resync_company_products", "reindex_author_video_posts",
    ):
        setattr(ts, name, AsyncMock(side_effect=lambda *a, _n=name, **k: calls.append(_n)))
    content = MagicMock()
    content.restore = AsyncMock(side_effect=lambda **k: calls.append("restore"))

    async def feeds(company_id, action):
        calls.append(f"feeds:{action}:{company_id}")
        return 2

    with patch("app.services.account_content.ts_sync", ts), \
         patch("app.services.account_content.AccountContentService", return_value=content), \
         patch("app.clients.catalog_importer._ask", side_effect=feeds):
        await return_account_content(
            MagicMock(), user_id=7, company_id=42, specialist_id=None,
            deleted_at=DELETED_AT,
        )

    assert calls[0] == "restore"
    assert calls[-1] == "feeds:resume:42"


@pytest.mark.asyncio
async def test_specialist_account_has_no_feeds_to_touch(importer_feeds):
    ts = MagicMock()
    for name in (
        "delete_specialist", "delete_all_specialist_projects",
        "delete_all_specialist_articles", "delete_all_author_video_posts",
    ):
        setattr(ts, name, AsyncMock())
    content = MagicMock()
    content.strip = AsyncMock()

    with patch("app.services.account_content.ts_sync", ts), \
         patch("app.services.account_content.AccountContentService", return_value=content):
        await retire_account_content(
            MagicMock(), user_id=7, company_id=None, specialist_id=5,
            deleted_at=DELETED_AT,
        )

    assert importer_feeds == []


@pytest.mark.asyncio
async def test_return_order_files_then_search():
    """Ресинк последним: до снятия отметки запросы индексации товаров не видят."""
    calls = []
    ts = MagicMock()
    for name in (
        "fetch_and_upsert_company", "resync_company_products", "reindex_author_video_posts",
    ):
        setattr(ts, name, AsyncMock(side_effect=lambda *a, _n=name, **k: calls.append(_n)))
    content = MagicMock()
    content.restore = AsyncMock(side_effect=lambda **k: calls.append("restore"))

    with patch("app.services.account_content.ts_sync", ts), \
         patch("app.services.account_content.AccountContentService", return_value=content):
        await return_account_content(
            MagicMock(), user_id=7, company_id=42, specialist_id=None,
            deleted_at=DELETED_AT,
        )

    assert calls[0] == "restore"
    assert calls[-1] == "reindex_author_video_posts"


def test_restore_targets_only_rows_the_account_deletion_stamped():
    """Возврат снимает ровно ту метку, которую поставил.

    Товар, пропавший из выгрузки поставщика месяцем раньше, несёт свой
    `deleted_at`, и восстановление аккаунта не должно его воскрешать.
    """
    text = (
        Path(__file__).resolve().parent.parent
        / "app" / "repositories" / "account_content.py"
    ).read_text(encoding="utf-8")
    restore = text.split("async def restore_company_content")[1].split("    async def")[0]
    assert "SET deleted_at = NULL" in restore
    assert "AND deleted_at = $2" in restore
    assert "deleted_at IS NOT NULL" not in restore

    strip = text.split("async def soft_delete_company_content")[1].split("    async def")[0]
    assert "SET deleted_at = $2" in strip
    assert "AND deleted_at IS NULL" in strip


def test_migration_creates_the_restore_manifest():
    sql = MIGRATION.read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS mydb.s3_deleted_objects" in sql
    assert "delete_marker_version_id" in sql
    assert "REFERENCES mydb.users(id) ON DELETE CASCADE" in sql


def test_lifecycle_retention_must_outlive_the_account_grace(monkeypatch):
    """Срок хранения версий — часть обещания «30 дней можно вернуть».

    Версия удалённого файла живёт `NoncurrentVersionExpiration` дней; если это
    не больше грейса, аккаунт, восстановленный на последнем дне, возвращается с
    битыми картинками, и узнать об этом можно только по жалобе.
    """
    import sys

    from app.config import settings
    from scripts import setup_s3_lifecycle as lifecycle

    assert lifecycle.DEFAULT_DAYS > settings.ACCOUNT_DELETE_GRACE_DAYS

    monkeypatch.setattr(
        sys, "argv",
        ["setup_s3_lifecycle", "--apply",
         "--days", str(settings.ACCOUNT_DELETE_GRACE_DAYS)],
    )
    with pytest.raises(SystemExit):
        lifecycle.main()


@pytest.mark.asyncio
async def test_admin_restore_returns_content_too():
    """Админское восстановление обязано вернуть то же, что и кнопка владельца.

    Иначе аккаунт оживает наполовину: войти можно, каталога и файлов нет.
    """
    from app.models import UserType
    from app.services.users import UserService

    repo = MagicMock()
    repo.pool = MagicMock()
    repo.pool.fetchval = AsyncMock(return_value=42)
    repo.get_deleted_at = AsyncMock(return_value=DELETED_AT)
    repo.get_by_id = AsyncMock(return_value={"id": 7, "user_type": UserType.COMPANY})
    repo.restore = AsyncMock()

    scheduled = []
    with patch("app.services.users.ts_sync") as ts:
        ts.schedule = lambda coro, **kw: (scheduled.append(coro), coro.close())[0]
        await UserService(repo).restore_user(7, {"id": 1, "user_type": UserType.ADMIN})

    assert len(scheduled) == 1
    assert scheduled[0].__name__ == "return_account_content"


def test_referenced_elsewhere_sees_procurement_project_files():
    """Одна картинка, загруженная дважды, — две строки с одним адресом: удаление
    одной не должно гасить файл второй."""
    from app.repositories.account_content import _REFERENCED_ELSEWHERE_SQL as sql

    assert "procurement_project_files" in sql
    assert "pf.url = ANY($1::text[])" in sql
    assert "pf.thumbnail_url = ANY($1::text[])" in sql
    assert "pp.specialist_id IS DISTINCT FROM $3" in sql
