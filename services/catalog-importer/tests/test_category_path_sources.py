"""Папки очереди уходят вместе с источником, который их приносил.

Случай, ради которого это написано: у компании одна живая лента на четыре
товара, а пульт звал сопоставить 295 папок — 294 остались от двух удалённых
лент и висели бы ещё месяц.
"""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from catalog_importer.services import category_mappings, feed_sources

pytestmark = pytest.mark.asyncio


async def _seed(pg_pool, company_id, norms):
    await category_mappings.upsert_pending(
        pg_pool,
        company_id,
        [(norm, norm.title()) for norm in norms],
        seen_at=datetime.now(UTC),
    )


async def _pending(pg_pool, company_id) -> set[str]:
    rows = await category_mappings.list_mappings(
        pg_pool, company_id, unmapped=True, limit=100, offset=0
    )
    return {row["source_path_norm"] for row in rows}


async def _links(pg_pool, company_id) -> list:
    return await pg_pool.fetch(
        """
        SELECT source_path_norm, feed_source_id
          FROM catalog_import.category_path_sources
         WHERE company_id = $1
        """,
        company_id,
    )


async def test_deleting_feed_drops_only_the_folders_it_alone_brought(
    pg_pool, fresh_company_id
):
    company = fresh_company_id
    feed_a = await feed_sources.create(
        pg_pool, company_id=company, url="https://a/feed.yml", interval_hours=6
    )
    feed_b = await feed_sources.create(
        pg_pool, company_id=company, url="https://b/feed.yml", interval_hours=6
    )

    await _seed(pg_pool, company, ["только а", "а и б", "а и файл", "без связей"])
    # «сопоставлена» — папка ленты А, которую компания уже разметила.
    await category_mappings.set_target(
        pg_pool,
        company,
        source_path_raw="Сопоставлена",
        source_path_norm="сопоставлена",
        target_category_id=49,
    )
    await category_mappings.record_path_sources(
        pg_pool,
        company,
        ["только а", "а и б", "а и файл", "сопоставлена"],
        feed_source_id=feed_a["id"],
    )
    await category_mappings.record_path_sources(
        pg_pool, company, ["а и б"], feed_source_id=feed_b["id"]
    )
    await category_mappings.record_path_sources(
        pg_pool, company, ["а и файл"], feed_source_id=None
    )

    assert await feed_sources.delete(pg_pool, feed_a["id"]) is True

    # Ушла одна папка — та, которую не видел больше никто. Папка без связей
    # засеяна до их появления, и чья она, неизвестно: её не трогаем.
    assert await _pending(pg_pool, company) == {"а и б", "а и файл", "без связей"}
    mapped = await category_mappings.list_mappings(
        pg_pool, company, unmapped=False, limit=10, offset=0
    )
    assert [row["source_path_norm"] for row in mapped] == ["сопоставлена"]
    # Связи удалённой ленты ушли каскадом, чужие остались.
    links = await _links(pg_pool, company)
    assert {(r["source_path_norm"], r["feed_source_id"]) for r in links} == {
        ("а и б", feed_b["id"]),
        ("а и файл", None),
    }


async def test_deleting_feed_leaves_other_companies_alone(pg_pool, fresh_company_id):
    company, neighbour = fresh_company_id, fresh_company_id + 1
    feed = await feed_sources.create(
        pg_pool, company_id=company, url="https://a/feed.yml", interval_hours=6
    )
    await _seed(pg_pool, company, ["общая"])
    await _seed(pg_pool, neighbour, ["общая"])
    await category_mappings.record_path_sources(
        pg_pool, company, ["общая"], feed_source_id=feed["id"]
    )

    await feed_sources.delete(pg_pool, feed["id"])

    assert await _pending(pg_pool, company) == set()
    assert await _pending(pg_pool, neighbour) == {"общая"}


async def test_file_upload_link_is_recorded_once(pg_pool, fresh_company_id):
    """NULLS NOT DISTINCT: вторая загрузка файлом находит свою строку."""
    for _ in range(2):
        await category_mappings.record_path_sources(
            pg_pool, fresh_company_id, ["диваны", "диваны", ""], feed_source_id=None
        )
    rows = await _links(pg_pool, fresh_company_id)
    assert [(r["source_path_norm"], r["feed_source_id"]) for r in rows] == [("диваны", None)]


async def test_link_to_vanished_feed_is_skipped(pg_pool, fresh_company_id):
    await category_mappings.record_path_sources(
        pg_pool, fresh_company_id, ["диваны"], feed_source_id=uuid4()
    )
    assert await _links(pg_pool, fresh_company_id) == []


async def test_cleanup_drops_links_whose_folder_is_gone(pg_pool, fresh_company_id):
    await _seed(pg_pool, fresh_company_id, ["живая"])
    await category_mappings.record_path_sources(
        pg_pool, fresh_company_id, ["живая", "удалённая"], feed_source_id=None
    )

    await category_mappings.delete_stale_unmapped(pg_pool, older_than_days=30)

    rows = await _links(pg_pool, fresh_company_id)
    assert [r["source_path_norm"] for r in rows] == ["живая"]
