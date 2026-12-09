"""Бэкфилл URL фидов: без него защита от дублей дырявая для старых записей."""

import pytest

from catalog_importer.backfills import normalize_feed_source_urls
from catalog_importer.services import feed_source_skus, feed_sources

pytestmark = pytest.mark.asyncio

_RAW = (
    "https://store.tildaapi.com/api/getproductslist/"
    "?storepartuid=555&recid=777&c=1786192178951&getparts=true&slice=1&size=36"
)
_CANONICAL = "https://store.tildaapi.com/api/getproductslist/?recid=777&storepartuid=555"


async def _cleanup(pg_pool, company_id):
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )


async def test_rewrites_raw_url_to_canonical(pg_pool, fresh_company_id):
    company_id = fresh_company_id
    source = await feed_sources.create(
        pg_pool, company_id=company_id, url=_RAW, interval_hours=6, importer_slug="tilda"
    )
    try:
        async with pg_pool.acquire() as conn:
            updated, removed = await normalize_feed_source_urls(conn, company_id=company_id)
        assert updated >= 1
        assert removed == 0
        assert (await feed_sources.get(pg_pool, source["id"]))["url"] == _CANONICAL
    finally:
        await _cleanup(pg_pool, company_id)


async def test_merges_duplicates_keeping_last_synced(pg_pool, fresh_company_id):
    """Ровно тот случай, что случился в бою: старая сырая запись и новая
    каноническая на один раздел — UNIQUE их не поймал."""
    company_id = fresh_company_id
    old = await feed_sources.create(
        pg_pool, company_id=company_id, url=_RAW, interval_hours=6, importer_slug="tilda"
    )
    new = await feed_sources.create(
        pg_pool, company_id=company_id, url=_CANONICAL, interval_hours=6, importer_slug="tilda"
    )
    await feed_source_skus.replace(pg_pool, old["id"], ["A-1", "A-2"])
    # свежий синк у новой записи — она и должна выжить
    await feed_sources.mark_synced(pg_pool, new["id"], status="ok", interval_hours=6)

    try:
        async with pg_pool.acquire() as conn:
            _, removed = await normalize_feed_source_urls(conn, company_id=company_id)
        assert removed == 1

        left = await feed_sources.list_by_company(pg_pool, company_id)
        assert [row["id"] for row in left] == [new["id"]]
        assert left[0]["url"] == _CANONICAL

        # SKU проигравшего переехали к выжившему: иначе объединение для
        # delete_missing потеряло бы их и соседний фид удалил бы товары
        assert sorted(await feed_source_skus.list_for_company(pg_pool, company_id)) == [
            "A-1",
            "A-2",
        ]
    finally:
        await _cleanup(pg_pool, company_id)


async def test_is_idempotent(pg_pool, fresh_company_id):
    """Бэкфилл выполняется на каждом деплое — второй прогон обязан быть пустым."""
    company_id = fresh_company_id
    await feed_sources.create(
        pg_pool, company_id=company_id, url=_RAW, interval_hours=6, importer_slug="tilda"
    )
    try:
        async with pg_pool.acquire() as conn:
            await normalize_feed_source_urls(conn, company_id=company_id)
            updated, removed = await normalize_feed_source_urls(conn, company_id=company_id)
        assert (updated, removed) == (0, 0)
    finally:
        await _cleanup(pg_pool, company_id)


async def test_leaves_other_companies_alone(pg_pool, fresh_company_id):
    """Одинаковый URL у разных компаний — не дубль: UNIQUE scoped по company_id."""
    mine, other = fresh_company_id, fresh_company_id + 1
    await feed_sources.create(
        pg_pool, company_id=mine, url=_CANONICAL, interval_hours=6, importer_slug="tilda"
    )
    await feed_sources.create(
        pg_pool, company_id=other, url=_CANONICAL, interval_hours=6, importer_slug="tilda"
    )
    try:
        async with pg_pool.acquire() as conn:
            for scope in (mine, other):
                _, removed = await normalize_feed_source_urls(conn, company_id=scope)
                assert removed == 0
        assert len(await feed_sources.list_by_company(pg_pool, mine)) == 1
        assert len(await feed_sources.list_by_company(pg_pool, other)) == 1
    finally:
        await _cleanup(pg_pool, mine)
        await _cleanup(pg_pool, other)


async def test_same_url_with_different_parsers_is_not_a_duplicate(pg_pool, fresh_company_id):
    """Один URL с разными парсерами — законное ручное переопределение."""
    company_id = fresh_company_id
    a = await feed_sources.create(
        pg_pool, company_id=company_id, url=_CANONICAL, interval_hours=6, importer_slug="tilda"
    )
    b = await feed_sources.create(
        pg_pool,
        company_id=company_id,
        url=_CANONICAL + "&x=1",
        interval_hours=6,
        importer_slug="lighttech",
    )
    try:
        async with pg_pool.acquire() as conn:
            _, removed = await normalize_feed_source_urls(conn, company_id=company_id)
        assert removed == 0
        assert len(await feed_sources.list_by_company(pg_pool, company_id)) == 2
    finally:
        await feed_sources.delete(pg_pool, a["id"])
        await feed_sources.delete(pg_pool, b["id"])
