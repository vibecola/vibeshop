"""Статус `downloading`: скачивание видно, и прерванное не висит вечно."""

import pytest

from catalog_importer.services import feed_sources

pytestmark = pytest.mark.asyncio


async def test_mark_downloading_shows_work_and_clears_old_error(pg_pool, fresh_company_id):
    fs = await feed_sources.create(
        pg_pool, company_id=fresh_company_id, url="https://x/feed.yml", interval_hours=6
    )
    await feed_sources.mark_synced(
        pg_pool, fs["id"], status="failed", error="прошлая беда", interval_hours=6
    )

    await feed_sources.mark_downloading(pg_pool, fs["id"])

    got = await feed_sources.get(pg_pool, fs["id"])
    assert got["last_sync_status"] == "downloading"
    assert got["last_sync_error"] is None


async def test_interrupted_download_goes_back_to_the_queue(pg_pool, fresh_company_id):
    """Скачивание, оборванное перезапуском, ставится заново, а не ждёт интервала."""
    broken = await feed_sources.create(
        pg_pool, company_id=fresh_company_id, url="https://x/a.yml", interval_hours=6
    )
    calm = await feed_sources.create(
        pg_pool, company_id=fresh_company_id, url="https://x/b.yml", interval_hours=6
    )
    await feed_sources.mark_downloading(pg_pool, broken["id"])
    await feed_sources.mark_synced(pg_pool, calm["id"], status="ok", interval_hours=6)

    assert await feed_sources.requeue_interrupted_downloads(pg_pool) >= 1

    got = await feed_sources.get(pg_pool, broken["id"])
    assert got["last_sync_status"] == "queued"
    assert got["sync_requested_at"] is not None
    assert (await feed_sources.get(pg_pool, calm["id"]))["last_sync_status"] == "ok"
