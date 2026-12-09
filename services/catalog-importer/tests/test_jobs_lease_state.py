"""Integration tests for refresh_lease, set_step, finish_job."""
from datetime import UTC, datetime

import pytest

from catalog_importer.services.jobs import (
    finish_job,
    finish_job_from,
    get_job,
    refresh_lease,
    set_step,
)


@pytest.mark.asyncio
async def test_refresh_lease_extends_when_same_worker(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-A",
        lease_offset_s=10,
        attempt=1,
    )

    refreshed = await refresh_lease(
        pg_pool, job_id=job_id, worker_id="worker-A", lease_ttl_s=120
    )

    assert refreshed is True
    job = await get_job(pg_pool, job_id)
    assert job["lease_expires_at"] > datetime.now(UTC)


@pytest.mark.asyncio
async def test_refresh_lease_returns_false_for_other_worker(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-A",
        lease_offset_s=60,
        attempt=1,
    )

    refreshed = await refresh_lease(
        pg_pool, job_id=job_id, worker_id="worker-B", lease_ttl_s=120
    )

    assert refreshed is False


@pytest.mark.asyncio
async def test_set_step_updates_field(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-A",
        lease_offset_s=120,
        attempt=1,
    )

    await set_step(pg_pool, job_id=job_id, step="validating")

    job = await get_job(pg_pool, job_id)
    assert job["step"] == "validating"


@pytest.mark.asyncio
async def test_finish_job_sets_status_clears_step_writes_stats(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-A",
        lease_offset_s=120,
        attempt=1,
    )
    # First set a step
    await set_step(pg_pool, job_id=job_id, step="applying")

    await finish_job(
        pg_pool,
        job_id=job_id,
        status="awaiting_apply",
        stats={"total_rows": 5, "error_count": 0},
        progress=100,
    )

    job = await get_job(pg_pool, job_id)
    assert job["status"] == "awaiting_apply"
    assert job["step"] is None
    assert job["stats"]["total_rows"] == 5
    assert job["stats"]["error_count"] == 0
    assert job["finished_at"] is not None


@pytest.mark.asyncio
async def test_finish_job_from_moves_the_job_only_once(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Два воркера закрывают последние фото одного импорта одновременно.

    Переход из `downloading_images` выигрывает ровно один — и только он
    просит переиндексацию. Второй получает False и молчит.
    """
    job_id = await insert_job(
        company_id=fresh_company_id, status="downloading_images", phase="apply"
    )

    first = await finish_job_from(
        pg_pool,
        job_id=job_id,
        expected_status="downloading_images",
        status="done",
        stats={"a": 1},
        progress=100,
    )
    second = await finish_job_from(
        pg_pool,
        job_id=job_id,
        expected_status="downloading_images",
        status="done_with_warnings",
        stats={"a": 2},
        progress=100,
    )

    assert (first, second) == (True, False)
    job = await get_job(pg_pool, job_id)
    assert job["status"] == "done"
    assert job["stats"] == {"a": 1}
    assert job["finished_at"] is not None
