"""Integration tests for acquire_job_for_worker — skipped if PG is unavailable."""
import pytest

from catalog_importer.services.jobs import acquire_job_for_worker, get_job


@pytest.mark.asyncio
async def test_acquire_picks_up_queued_job(pg_pool, insert_job, fresh_company_id) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id, status="queued")

    result = await acquire_job_for_worker(
        pg_pool, job_id=job_id, worker_id="worker-A", lease_ttl_s=120, max_attempts=3
    )

    assert result is not None
    assert result["status"] == "running"
    assert result["step"] == "parsing"
    assert result["worker_id"] == "worker-A"
    assert result["attempt"] == 1


@pytest.mark.asyncio
async def test_acquire_skips_running_with_live_lease(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-other",
        lease_offset_s=300,  # lease expires in 5 minutes — still alive
        attempt=1,
    )

    result = await acquire_job_for_worker(
        pg_pool, job_id=job_id, worker_id="worker-B", lease_ttl_s=120, max_attempts=3
    )

    assert result is None


@pytest.mark.asyncio
async def test_acquire_reclaims_running_with_expired_lease(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status="running",
        worker_id="worker-A",
        lease_offset_s=-60,  # lease expired 60 seconds ago
        attempt=1,
    )

    result = await acquire_job_for_worker(
        pg_pool, job_id=job_id, worker_id="worker-B", lease_ttl_s=120, max_attempts=3
    )

    assert result is not None
    assert result["worker_id"] == "worker-B"
    assert result["attempt"] == 2


@pytest.mark.asyncio
async def test_acquire_marks_failed_when_max_attempts_exceeded(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    # attempt=3, max_attempts=3 → next attempt would be 4 > 3
    job_id = await insert_job(
        company_id=company_id,
        status="queued",
        attempt=3,
    )

    result = await acquire_job_for_worker(
        pg_pool, job_id=job_id, worker_id="worker-A", lease_ttl_s=120, max_attempts=3
    )

    assert result is None
    job = await get_job(pg_pool, job_id)
    assert job["status"] == "failed"
    assert "лимит попыток" in job["error_text"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "terminal_status",
    ["done", "done_with_warnings", "failed", "awaiting_apply", "downloading_images"],
)
async def test_acquire_does_not_pick_up_terminal_or_intermediate(
    pg_pool, insert_job, fresh_company_id, terminal_status: str
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(
        company_id=company_id,
        status=terminal_status,
        attempt=1,
    )

    result = await acquire_job_for_worker(
        pg_pool, job_id=job_id, worker_id="worker-A", lease_ttl_s=120, max_attempts=3
    )

    assert result is None
