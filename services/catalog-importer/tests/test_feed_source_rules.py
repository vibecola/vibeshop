"""Правила источника доезжают от строки БД до парсера (NEC-547)."""

import pytest

from catalog_importer.services import feed_sources

pytestmark = pytest.mark.asyncio

_RULES = {
    "price_from_descr": {"pattern": "from_amount"},
    "edition_axes": {"source": "json_options"},
}


async def _cleanup(pg_pool, company_id):
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )


async def test_a_source_without_rules_has_an_empty_set_not_null(
    pg_pool, fresh_company_id
):
    """«Правил нет» и «правила не читали» — одно и то же, и код не должен
    различать два способа сказать «ничего особенного»."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/feed.yml",
            interval_hours=6,
        )
        assert fs["rules"] == {}
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_rules_come_back_as_an_object_not_a_json_string(
    pg_pool, fresh_company_id
):
    """asyncpg отдаёт jsonb строкой без кодека, а парсеру нужен объект."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
            rules=_RULES,
        )
        assert fs["rules"] == _RULES

        got = await feed_sources.get(pg_pool, fs["id"])
        assert got["rules"]["price_from_descr"]["pattern"] == "from_amount"

        [listed] = await feed_sources.list_by_company(pg_pool, fresh_company_id)
        assert listed["rules"] == _RULES
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_rules_can_be_changed_without_touching_anything_else(
    pg_pool, fresh_company_id
):
    """В этом и смысл: правило настраивается, а не выкладывается."""
    try:
        fs = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
        )
        updated = await feed_sources.update(pg_pool, fs["id"], rules=_RULES)
        assert updated["rules"] == _RULES
        assert updated["interval_hours"] == 6
        assert updated["importer_slug"] == fs["importer_slug"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)
