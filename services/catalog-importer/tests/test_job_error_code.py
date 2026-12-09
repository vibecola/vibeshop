"""Код причины падения доезжает до задачи (NEC-549).

Целиком упавший импорт оставлял после себя только `error_text`. Экран из текста
не выводит действие: «Мы такой формат ещё не знаем» и «Некорректный XML» читаются
одинаково, а выходы у них разные — заявка на разбор против «проверьте файл».
"""

import json

import pytest

from catalog_importer.services import jobs as job_repo
from catalog_importer.workers.lease import mark_failed

pytestmark = pytest.mark.asyncio


async def _stats(pg_pool, job_id) -> dict:
    raw = await pg_pool.fetchval(
        "SELECT stats FROM catalog_import.jobs WHERE id = $1", job_id
    )
    if isinstance(raw, str):
        return json.loads(raw)
    return raw or {}


async def test_failure_code_lands_in_stats(pg_pool, fresh_company_id, insert_job):
    job_id = await insert_job(company_id=fresh_company_id)
    await mark_failed(
        pg_pool, job_id=job_id, reason="Мы такой формат ещё не знаем", code="format_unknown"
    )
    assert (await _stats(pg_pool, job_id))["error_code"] == "format_unknown"


async def test_failure_without_a_code_leaves_stats_alone(
    pg_pool, fresh_company_id, insert_job
):
    """Большинство падений кода не имеют, и затирать ими собранную статистику нельзя."""
    job_id = await insert_job(company_id=fresh_company_id)
    await job_repo.finish_job(
        pg_pool, job_id=job_id, status="running", stats={"parsed_rows": 7}
    )

    await mark_failed(pg_pool, job_id=job_id, reason="Некорректный XML")

    assert (await _stats(pg_pool, job_id))["parsed_rows"] == 7


async def test_code_is_added_next_to_what_was_already_counted(
    pg_pool, fresh_company_id, insert_job
):
    job_id = await insert_job(company_id=fresh_company_id)
    await job_repo.finish_job(
        pg_pool, job_id=job_id, status="running", stats={"parsed_rows": 7}
    )

    await mark_failed(pg_pool, job_id=job_id, reason="чужой формат", code="format_unknown")

    stats = await _stats(pg_pool, job_id)
    assert stats["parsed_rows"] == 7
    assert stats["error_code"] == "format_unknown"
