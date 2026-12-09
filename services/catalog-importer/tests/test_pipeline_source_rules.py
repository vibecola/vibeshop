"""Правила источника доезжают до разбора внутри пайплайна (NEC-547).

Колонка и адаптер бесполезны, пока фазы их не читают: правило, записанное в
источник, обязано применяться и на validate, и на apply. Разойдись эти две
фазы — предпросмотр показал бы одно, а в каталог уехало бы другое.
"""

import pytest

from catalog_importer.services import feed_sources
from catalog_importer.workers.pipeline.source_rules import rules_for_job

pytestmark = pytest.mark.asyncio

_RULES = {"price_from_descr": {"pattern": "from_amount"}}


async def _cleanup(pg_pool, company_id):
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )


async def test_job_of_a_source_gets_its_rules(pg_pool, fresh_company_id):
    try:
        source = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
            rules=_RULES,
        )
        assert await rules_for_job(
            pg_pool, {"feed_source_id": source["id"]}
        ) == _RULES
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_manual_upload_has_no_source_and_therefore_no_rules(pg_pool):
    """Ручная загрузка источником не становится: правил у неё взяться неоткуда."""
    assert await rules_for_job(pg_pool, {"feed_source_id": None}) == {}
    assert await rules_for_job(pg_pool, {}) == {}


async def test_a_deleted_source_does_not_break_the_job(pg_pool):
    """Источник удалили, пока задача шла: разбираем без правил, а не падаем."""
    from uuid import uuid4

    assert await rules_for_job(pg_pool, {"feed_source_id": uuid4()}) == {}


async def _recorder(pg_pool, seen: list):
    """Пайплайн с парсером, который запоминает, с какими правилами его позвали."""
    from types import SimpleNamespace

    class Api:
        async def upsert_products_batch(self, company_id, products, *, mode):
            return {p["sku"]: {"status": "ok"} for p in products}

        async def existing_skus_with_deletable(self, company_id, skus):
            return set(), 0

    def parse_file(path, *, rules=None):
        seen.append(rules)
        return [], []

    return SimpleNamespace(
        pool=pg_pool,
        api=Api(),
        get_parser=lambda slug: SimpleNamespace(parse_file=parse_file),
        batch_size=100,
    )


async def test_validate_parses_under_the_rules_of_the_source(
    pg_pool, insert_job, fresh_company_id
):
    from catalog_importer.workers.pipeline.validate import run_validate

    try:
        source = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
            rules=_RULES,
        )
        job_id = await insert_job(
            company_id=fresh_company_id, feed_source_id=source["id"]
        )
        seen: list = []
        deps = await _recorder(pg_pool, seen)

        await run_validate(deps, {
            "id": job_id,
            "company_id": fresh_company_id,
            "importer_slug": "tilda",
            "file_path": "/tmp/feed.json",
            "feed_source_id": source["id"],
        })

        assert seen == [_RULES]
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_apply_parses_under_the_same_rules_as_validate(
    pg_pool, insert_job, fresh_company_id
):
    """Иначе предпросмотр показал бы одно, а в каталог уехало бы другое."""
    from catalog_importer.workers.pipeline.apply import run_apply

    try:
        source = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
            rules=_RULES,
        )
        job_id = await insert_job(
            company_id=fresh_company_id, phase="apply", feed_source_id=source["id"]
        )
        seen: list = []
        deps = await _recorder(pg_pool, seen)

        await run_apply(deps, {
            "id": job_id,
            "company_id": fresh_company_id,
            "importer_slug": "tilda",
            "file_path": "/tmp/feed.json",
            "feed_source_id": source["id"],
            "delete_missing": False,
        })

        assert seen == [_RULES]
    finally:
        await _cleanup(pg_pool, fresh_company_id)
