"""Бэкфилл: перевести уже созданные фиды на выданный компании форк."""

import pytest

from catalog_importer.backfills import apply_personal_forks
from catalog_importer.services import company_settings, feed_sources

_URL = "https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2"


async def _cleanup(pool, company_id):
    await pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )
    await pool.execute(
        "DELETE FROM catalog_import.company_importer_access WHERE company_id = $1",
        company_id,
    )


@pytest.mark.asyncio
async def test_switches_existing_feeds_and_resets_hash(pg_pool, fresh_company_id):
    """Обычный порядок обратный: фиды заводят раньше, чем выдают форк."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url=_URL,
            interval_hours=6,
            importer_slug="tilda",
        )
        await feed_sources.mark_synced(
            pg_pool, fs["id"], status="ok", feed_hash="deadbeef", interval_hours=6
        )
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )

        async with pg_pool.acquire() as conn:
            switched = await apply_personal_forks(conn, company_id=fresh_company_id)

        assert switched == 1
        got = await feed_sources.get(pg_pool, fs["id"])
        assert got["importer_slug"] == "sonandsova"
        # без сброса хэша ближайший синк пропустит файл как неизменившийся,
        # и новый парсер не запустится до правки каталога у поставщика
        assert got["last_feed_hash"] is None
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.asyncio
async def test_leaves_feeds_of_companies_without_access(pg_pool, fresh_company_id):
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url=_URL,
            interval_hours=6,
            importer_slug="tilda",
        )
        async with pg_pool.acquire() as conn:
            assert await apply_personal_forks(conn, company_id=fresh_company_id) == 0
        assert (await feed_sources.get(pg_pool, fs["id"]))["importer_slug"] == "tilda"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.asyncio
async def test_is_idempotent(pg_pool, fresh_company_id):
    """Гоняется на каждом деплое — второй проход не должен ничего трогать."""
    try:
        await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url=_URL,
            interval_hours=6,
            importer_slug="tilda",
        )
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )
        async with pg_pool.acquire() as conn:
            assert await apply_personal_forks(conn, company_id=fresh_company_id) == 1
            assert await apply_personal_forks(conn, company_id=fresh_company_id) == 0
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.asyncio
async def test_does_not_touch_other_formats(pg_pool, fresh_company_id):
    """Форк Tilda не должен переписать YML-фид той же компании."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://supplier.test/export.yml",
            interval_hours=6,
            importer_slug="yml",
        )
        await company_settings.grant_importer_access(
            pg_pool, company_id=fresh_company_id, importer_slug="sonandsova"
        )
        async with pg_pool.acquire() as conn:
            await apply_personal_forks(conn, company_id=fresh_company_id)
        assert (await feed_sources.get(pg_pool, fs["id"]))["importer_slug"] == "yml"
    finally:
        await _cleanup(pg_pool, fresh_company_id)
