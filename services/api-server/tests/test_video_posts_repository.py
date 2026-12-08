"""Тесты VideoPostRepository — mock asyncpg.Pool."""
import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))
os.environ.setdefault("JWT_SECRET_KEY", "test_jwt_secret_key_for_testing_only_32chars")
os.environ.setdefault("ADMIN_TOKEN", "test_admin_token_for_testing")
os.environ.setdefault("DB_PASSWORD", "test_db_password")

from app.repositories.video_posts import VideoPostRepository


def _pool_with_row(row):
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    pool.fetchval = AsyncMock(return_value=row["id"] if row else None)
    pool.fetch = AsyncMock(return_value=[row] if row else [])
    return pool


@pytest.mark.asyncio
async def test_create_returns_pending_upload_row():
    row = {
        "id": 1, "author_type": "specialist", "author_id": 5,
        "title": "Ремонт кухни", "description": None, "status": "pending_upload",
        "is_verified": False, "is_active": True, "duration_seconds": None,
        "poster_url": None, "hls_master_url": None, "error_message": None,
        "created_at": "2026-07-31T00:00:00+00:00", "updated_at": "2026-07-31T00:00:00+00:00",
    }
    repo = VideoPostRepository(_pool_with_row(row))
    result = await repo.create(author_type="specialist", author_id=5, title="Ремонт кухни")
    assert result["id"] == 1
    assert result["status"] == "pending_upload"


@pytest.mark.asyncio
async def test_get_by_id_raw_returns_none_when_missing():
    repo = VideoPostRepository(_pool_with_row(None))
    assert await repo.get_by_id_raw(999) is None


@pytest.mark.asyncio
async def test_set_source_url_updates_row():
    row = {"id": 1, "status": "pending_upload"}
    repo = VideoPostRepository(_pool_with_row(row))
    result = await repo.set_source_url(1, "https://s3/video-posts/1/original.mp4")
    assert result["id"] == 1


@pytest.mark.asyncio
async def test_mark_queued_sets_status():
    row = {"id": 1, "status": "queued"}
    repo = VideoPostRepository(_pool_with_row(row))
    result = await repo.mark_queued(1)
    assert result["status"] == "queued"


@pytest.mark.asyncio
async def test_list_stale_pending_uploads_returns_source_urls():
    """Reaper'у нужен source_url: файл может лежать в S3 без confirm."""
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[
        {"id": 1, "source_url": "https://s3/video-posts/1/original.mp4"},
    ])
    repo = VideoPostRepository(pool)
    stale = await repo.list_stale_pending_uploads(3600)
    assert stale == [{"id": 1, "source_url": "https://s3/video-posts/1/original.mp4"}]


@pytest.mark.asyncio
async def test_delete_pending_uploads_returns_count():
    pool = MagicMock()
    pool.execute = AsyncMock(return_value="DELETE 3")
    repo = VideoPostRepository(pool)
    assert await repo.delete_pending_uploads([1, 2, 3]) == 3


@pytest.mark.asyncio
async def test_delete_pending_uploads_skips_query_on_empty_list():
    """Пустой ANY($1) — лишний поход в БД на каждом холостом проходе reaper'а."""
    pool = MagicMock()
    pool.execute = AsyncMock()
    repo = VideoPostRepository(pool)
    assert await repo.delete_pending_uploads([]) == 0
    pool.execute.assert_not_awaited()


@pytest.mark.asyncio
async def test_mark_processing_sets_heartbeat_and_increments_attempts():
    """mark_processing — единственная точка, где попытка реально засчитывается."""
    row = {"id": 1, "status": "processing", "progress_percent": None}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = VideoPostRepository(pool)
    result = await repo.mark_processing(1)
    assert result["status"] == "processing"
    args, _ = pool.fetchrow.call_args
    query = args[0]
    assert "transcode_attempts = transcode_attempts + 1" in query
    assert "heartbeat_at = now()" in query
    assert args[1] == 1


@pytest.mark.asyncio
async def test_mark_processing_guards_status():
    """Дубль задачи не должен утаскивать готовое видео обратно в processing.

    Хендофф at-least-once: реап реквеуит запись, провисевшую в queued, при
    живом сообщении в стриме, а XAUTOCLAIM возвращает незаакнутое после
    complete. Без WHERE по статусу второй start убрал бы ready-видео из ленты.
    """
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    repo = VideoPostRepository(pool)
    await repo.mark_processing(1)
    query = pool.fetchrow.call_args[0][0]
    assert "status IN ('queued', 'processing')" in query


@pytest.mark.asyncio
async def test_mark_processing_returns_none_when_missing():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    repo = VideoPostRepository(pool)
    assert await repo.mark_processing(999) is None


@pytest.mark.asyncio
async def test_touch_heartbeat_without_progress_keeps_progress_untouched():
    row = {"id": 1, "status": "processing", "progress_percent": 40}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = VideoPostRepository(pool)
    result = await repo.touch_heartbeat(1, None)
    assert result["progress_percent"] == 40
    args, _ = pool.fetchrow.call_args
    assert "progress_percent = $2" not in args[0]
    assert args[1] == 1


@pytest.mark.asyncio
async def test_touch_heartbeat_with_progress_updates_it():
    row = {"id": 1, "status": "processing", "progress_percent": 55}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = VideoPostRepository(pool)
    result = await repo.touch_heartbeat(1, 55)
    assert result["progress_percent"] == 55
    args, _ = pool.fetchrow.call_args
    assert "progress_percent = $2" in args[0]
    assert args[1:] == (1, 55)


@pytest.mark.asyncio
async def test_touch_heartbeat_returns_none_when_missing():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    repo = VideoPostRepository(pool)
    assert await repo.touch_heartbeat(999, 10) is None


@pytest.mark.asyncio
async def test_list_stale_transcodes_returns_rows():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[
        {"id": 1, "source_url": "https://s3/video-posts/1/original.mp4",
         "status": "processing", "transcode_attempts": 1},
        {"id": 2, "source_url": "https://s3/video-posts/2/original.mp4",
         "status": "queued", "transcode_attempts": 0},
    ])
    repo = VideoPostRepository(pool)
    stale = await repo.list_stale_transcodes(120, 600)
    assert len(stale) == 2
    assert stale[0]["status"] == "processing"
    assert stale[1]["status"] == "queued"
    args, _ = pool.fetch.call_args
    assert args[1] == "120"
    assert args[2] == "600"


@pytest.mark.asyncio
async def test_requeue_transcode_sets_queued_when_status_matches():
    row = {"id": 1, "status": "queued"}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = VideoPostRepository(pool)
    result = await repo.requeue_transcode(1, "processing")
    assert result["status"] == "queued"
    args, _ = pool.fetchrow.call_args
    assert args[1] == 1
    assert args[2] == "processing"


@pytest.mark.asyncio
async def test_requeue_transcode_returns_none_on_status_race():
    """Воркер успел отчитаться complete/fail между выборкой и апдейтом — не перетираем."""
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    repo = VideoPostRepository(pool)
    assert await repo.requeue_transcode(1, "processing") is None


@pytest.mark.asyncio
async def test_fail_stale_transcode_guards_on_status():
    """Реап не авторитетен: воркер мог сдать complete между выборкой и апдейтом."""
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    repo = VideoPostRepository(pool)

    assert await repo.fail_stale_transcode(1, "processing", "боль") is None
    sql = pool.fetchrow.await_args.args[0]
    assert "status = $2" in sql


@pytest.mark.asyncio
async def test_mark_failed_does_not_guard_on_status():
    """Отчёт самого воркера авторитетен — failed из любого состояния."""
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={"id": 1, "status": "failed"})
    repo = VideoPostRepository(pool)

    await repo.mark_failed(1, "ffmpeg упал")
    sql = pool.fetchrow.await_args.args[0]
    assert "status = $2" not in sql
