"""Подсказка правила по последнему скачанному фиду (NEC-547).

Экран закрытия заявки с исходом «правило источника» стоит ровно на этой ручке:
она отвечает числом, а не догадкой, и ничего не меняет.
"""

import shutil
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from catalog_importer.services import feed_sources, intake

pytestmark = pytest.mark.asyncio

_SAMPLE = (
    Path(__file__).resolve().parents[1]
    / "catalog_importer"
    / "importers"
    / "sonandsova"
    / "tests"
    / "fixtures"
    / "sample.json"
)


def _deps(pg_pool, tmp_path):
    return intake.Deps(
        pool=pg_pool,
        redis=AsyncMock(),
        api_client=AsyncMock(),
        upload_dir=tmp_path,
        max_upload_mb=10,
        stream_name="catalog_import:imports",
    )


async def _cleanup(pg_pool, company_id):
    await pg_pool.execute(
        "DELETE FROM catalog_import.feed_sources WHERE company_id = $1", company_id
    )


async def _source_with_feed(pg_pool, company_id, insert_job, tmp_path, *, slug="tilda"):
    """Источник, у которого уже есть скачанный фид с ценами в описании."""
    feed = tmp_path / "feed.json"
    shutil.copy(_SAMPLE, feed)

    source = await feed_sources.create(
        pg_pool,
        company_id=company_id,
        url="https://store.tildaapi.com/api/getproductslist/?storepartuid=1&recid=2",
        interval_hours=6,
        importer_slug=slug,
    )
    job_id = await insert_job(company_id=company_id, feed_source_id=source["id"])
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET file_path = $2 WHERE id = $1",
        job_id,
        str(feed),
    )
    await pg_pool.execute(
        "UPDATE catalog_import.feed_sources SET last_job_id = $2 WHERE id = $1",
        source["id"],
        job_id,
    )
    return source


@pytest.mark.skipif(not _SAMPLE.exists(), reason="нет фикстуры каталога")
async def test_suggestion_answers_with_numbers_not_a_guess(
    pg_pool, tmp_path, fresh_company_id, insert_job
):
    try:
        source = await _source_with_feed(
            pg_pool, fresh_company_id, insert_job, tmp_path
        )
        answer = await intake.suggest_feed_rules(
            _deps(pg_pool, tmp_path), source["id"]
        )

        assert answer["current_rules"] == {}
        [suggestion] = answer["suggestions"]
        assert suggestion["rules"] == {"price_from_descr": {"pattern": "from_amount"}}
        assert suggestion["adds"] > 0
        assert suggestion["with_price_after"] > suggestion["with_price_now"]
        assert suggestion["samples"]
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.skipif(not _SAMPLE.exists(), reason="нет фикстуры каталога")
async def test_a_rule_already_on_is_not_offered_again(
    pg_pool, tmp_path, fresh_company_id, insert_job
):
    """Кнопка «включить» под уже включённым правилом ничего не меняет.

    Список с ней читается так, будто выбор ещё не сделан, и админ включает
    одно и то же по второму разу, не понимая, почему числа не двигаются.
    """
    try:
        source = await _source_with_feed(
            pg_pool, fresh_company_id, insert_job, tmp_path
        )
        await feed_sources.update(
            pg_pool,
            source["id"],
            rules={"price_from_descr": {"pattern": "from_amount"}},
        )

        answer = await intake.suggest_feed_rules(
            _deps(pg_pool, tmp_path), source["id"]
        )

        assert answer["current_rules"] == {
            "price_from_descr": {"pattern": "from_amount"}
        }
        assert answer["suggestions"] == []
        assert answer["reason"] == "nothing_to_offer"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.skipif(not _SAMPLE.exists(), reason="нет фикстуры каталога")
async def test_suggestion_does_not_change_anything(
    pg_pool, tmp_path, fresh_company_id, insert_job
):
    """Предпросмотр с последствиями не нажимают."""
    try:
        source = await _source_with_feed(
            pg_pool, fresh_company_id, insert_job, tmp_path
        )
        await intake.suggest_feed_rules(_deps(pg_pool, tmp_path), source["id"])

        after = await feed_sources.get(pg_pool, source["id"])
        assert after["rules"] == {}
        assert after["importer_slug"] == "tilda"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_a_feed_never_downloaded_says_so_instead_of_guessing(
    pg_pool, tmp_path, fresh_company_id
):
    """Ни одной синхронизации не было: предлагать не по чему, и это не ошибка."""
    try:
        source = await feed_sources.create(
            pg_pool,
            company_id=fresh_company_id,
            url="https://x/tilda.json",
            interval_hours=6,
            importer_slug="tilda",
        )
        answer = await intake.suggest_feed_rules(
            _deps(pg_pool, tmp_path), source["id"]
        )
        assert answer["suggestions"] == []
        assert answer["reason"] == "no_feed"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_a_file_gone_from_disk_is_the_same_honest_answer(
    pg_pool, tmp_path, fresh_company_id, insert_job
):
    try:
        source = await _source_with_feed(
            pg_pool, fresh_company_id, insert_job, tmp_path
        )
        (tmp_path / "feed.json").unlink()

        answer = await intake.suggest_feed_rules(
            _deps(pg_pool, tmp_path), source["id"]
        )
        assert answer["suggestions"] == []
        assert answer["reason"] == "no_feed"
    finally:
        await _cleanup(pg_pool, fresh_company_id)


@pytest.mark.skipif(not _SAMPLE.exists(), reason="нет фикстуры каталога")
async def test_a_format_without_warehouses_says_so_with_empty_lists(
    pg_pool, tmp_path, fresh_company_id, insert_job
):
    """Склады и поля артикула — понятие выгрузки 1С, у Tilda их нет.

    Ключи всё равно есть и пусты: экран, у которого поле то появляется, то
    исчезает, приходится читать через `if`, и любая забытая ветка рисует
    пустой блок «выберите склад» там, где выбирать нечего.
    """
    try:
        source = await _source_with_feed(
            pg_pool, fresh_company_id, insert_job, tmp_path
        )
        answer = await intake.suggest_feed_rules(
            _deps(pg_pool, tmp_path), source["id"]
        )

        assert answer["warehouses"] == []
        assert answer["sku_fields"] == []
        # Подсказка по цене при этом есть, и «предлагать нечего» тут неправда.
        assert answer["reason"] is None
    finally:
        await _cleanup(pg_pool, fresh_company_id)


async def test_unknown_source_is_not_found(pg_pool, tmp_path):
    from uuid import uuid4

    with pytest.raises(intake.FeedSourceNotFound):
        await intake.suggest_feed_rules(_deps(pg_pool, tmp_path), uuid4())
