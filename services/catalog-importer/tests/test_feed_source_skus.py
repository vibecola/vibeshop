"""Наборы SKU по источникам фидов — основа delete_missing для нескольких фидов."""

import pytest
import pytest_asyncio

from catalog_importer.services import feed_source_skus, feed_sources

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def make_feed(pg_pool, fresh_company_id):
    created = []

    async def _create(url: str, *, company_id: int | None = None):
        source = await feed_sources.create(
            pg_pool,
            company_id=company_id or fresh_company_id,
            url=url,
            interval_hours=6,
        )
        created.append(source["id"])
        return source["id"]

    yield _create

    for feed_id in reversed(created):
        await feed_sources.delete(pg_pool, feed_id)


async def test_replace_overwrites_previous_set(pg_pool, make_feed, fresh_company_id):
    feed_id = await make_feed("https://example.com/a.yml")

    assert await feed_source_skus.replace(pg_pool, feed_id, ["A-1", "A-2"]) == 2
    assert sorted(await feed_source_skus.list_for_company(pg_pool, fresh_company_id)) == [
        "A-1",
        "A-2",
    ]

    # второй синк: товар A-2 пропал из фида, появился A-3
    await feed_source_skus.replace(pg_pool, feed_id, ["A-1", "A-3"])
    assert sorted(await feed_source_skus.list_for_company(pg_pool, fresh_company_id)) == [
        "A-1",
        "A-3",
    ]


async def test_replace_deduplicates_and_drops_empty(pg_pool, make_feed, fresh_company_id):
    feed_id = await make_feed("https://example.com/a.yml")

    assert await feed_source_skus.replace(pg_pool, feed_id, ["A-1", "A-1", "", "A-2"]) == 2
    assert sorted(await feed_source_skus.list_for_company(pg_pool, fresh_company_id)) == [
        "A-1",
        "A-2",
    ]


async def test_union_covers_all_sources_of_company(pg_pool, make_feed, fresh_company_id):
    """Главное свойство: синк одного фида видит SKU остальных и не удаляет их."""
    first = await make_feed("https://example.com/a.yml")
    second = await make_feed("https://example.com/b.yml")

    await feed_source_skus.replace(pg_pool, first, ["A-1", "A-2"])
    await feed_source_skus.replace(pg_pool, second, ["B-1"])

    union = await feed_source_skus.list_for_company(pg_pool, fresh_company_id)
    assert sorted(union) == ["A-1", "A-2", "B-1"]


async def test_union_includes_extra_from_current_import(pg_pool, make_feed, fresh_company_id):
    feed_id = await make_feed("https://example.com/a.yml")
    await feed_source_skus.replace(pg_pool, feed_id, ["A-1"])

    union = await feed_source_skus.list_for_company(
        pg_pool, fresh_company_id, extra=["A-1", "NEW-1"]
    )
    assert sorted(union) == ["A-1", "NEW-1"]


async def test_deleting_source_drops_its_skus(pg_pool, make_feed, fresh_company_id):
    """Удалили фид — его товары перестают защищать себя от delete_missing."""
    first = await make_feed("https://example.com/a.yml")
    second = await make_feed("https://example.com/b.yml")
    await feed_source_skus.replace(pg_pool, first, ["A-1"])
    await feed_source_skus.replace(pg_pool, second, ["B-1"])

    await feed_sources.delete(pg_pool, second)

    assert await feed_source_skus.list_for_company(pg_pool, fresh_company_id) == ["A-1"]


async def test_other_company_sources_are_not_mixed_in(pg_pool, make_feed, fresh_company_id):
    mine = await make_feed("https://example.com/a.yml")
    await make_feed("https://example.com/other.yml", company_id=fresh_company_id + 1)
    await feed_source_skus.replace(pg_pool, mine, ["A-1"])

    assert await feed_source_skus.list_for_company(pg_pool, fresh_company_id) == ["A-1"]
    assert await feed_source_skus.list_for_company(pg_pool, fresh_company_id + 1) == []
