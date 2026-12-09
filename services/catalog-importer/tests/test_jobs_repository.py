from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

from catalog_importer.services import jobs


@pytest.mark.asyncio
async def test_insert_job_includes_feed_source_and_auto_apply_in_sql() -> None:
    pool = AsyncMock()
    feed_source_id = uuid4()
    job_id = uuid4()

    await jobs.insert_job(
        pool,
        job_id=job_id,
        company_id=7,
        phase="validate",
        importer_slug="yml",
        file_path="/tmp/feed.yml",
        source_filename="feed.yml",
        feed_source_id=feed_source_id,
        auto_apply=True,
    )

    sql = pool.execute.await_args.args[0]
    assert "feed_source_id" in sql
    assert "auto_apply" in sql
    args = pool.execute.await_args.args[1:]
    assert feed_source_id in args
    assert True in args


@pytest.mark.asyncio
async def test_insert_job_persists_feed_source_and_auto_apply(pg_pool, fresh_company_id) -> None:
    feed_source_id = uuid4()
    job_id = uuid4()
    try:
        await jobs.insert_job(
            pg_pool,
            job_id=job_id,
            company_id=fresh_company_id,
            phase="validate",
            importer_slug="yml",
            file_path="/tmp/feed.yml",
            source_filename="feed.yml",
            feed_source_id=feed_source_id,
            auto_apply=True,
        )
        job = await jobs.get_job(pg_pool, job_id)
        assert job["feed_source_id"] == feed_source_id
        assert job["auto_apply"] is True
    finally:
        await pg_pool.execute("DELETE FROM catalog_import.jobs WHERE id = $1", job_id)


@pytest.mark.asyncio
async def test_insert_job_defaults_feed_source_none_auto_apply_false(
    pg_pool, fresh_company_id
) -> None:
    job_id = uuid4()
    try:
        await jobs.insert_job(
            pg_pool,
            job_id=job_id,
            company_id=fresh_company_id,
            phase="validate",
            importer_slug="xlsx",
            file_path="/tmp/x.xlsx",
            source_filename="x.xlsx",
        )
        job = await jobs.get_job(pg_pool, job_id)
        assert job["feed_source_id"] is None
        assert job["auto_apply"] is False
    finally:
        await pg_pool.execute("DELETE FROM catalog_import.jobs WHERE id = $1", job_id)


@pytest.mark.asyncio
async def test_list_active_uploads_filters_not_done_unarchived() -> None:
    pool = AsyncMock()
    pool.fetch.return_value = []

    result = await jobs.list_active_uploads(pool, company_id=42, limit=25, offset=5)

    assert result == []
    sql = pool.fetch.await_args.args[0]
    assert "job.phase IN ('validate', 'apply')" in sql
    assert "'downloading_images'" in sql
    assert "job.phase = 'validate'" in sql
    assert "job.status = 'awaiting_apply'" in sql
    assert "apply_job.parent_job_id = job.id" in sql
    assert "apply_job.phase = 'apply'" in sql
    assert "job.archived_at IS NULL" in sql
    assert pool.fetch.await_args.args[1:] == (42, 25, 5)


@pytest.mark.asyncio
async def test_list_active_uploads_excludes_validate_waiting_with_apply_child(
    pg_pool,
    fresh_company_id,
) -> None:
    validate_with_child_id = uuid4()
    apply_child_id = uuid4()
    validate_without_child_id = uuid4()
    created_ids = [validate_with_child_id, apply_child_id, validate_without_child_id]

    try:
        await jobs.insert_job(
            pg_pool,
            job_id=validate_with_child_id,
            company_id=fresh_company_id,
            phase="validate",
            importer_slug="xlsx",
            file_path="/tmp/validate-with-child.xlsx",
            source_filename="validate-with-child.xlsx",
        )
        await pg_pool.execute(
            "UPDATE catalog_import.jobs SET status = 'awaiting_apply' WHERE id = $1",
            validate_with_child_id,
        )
        await jobs.insert_job(
            pg_pool,
            job_id=apply_child_id,
            company_id=fresh_company_id,
            phase="apply",
            importer_slug="xlsx",
            file_path="/tmp/apply-child.xlsx",
            source_filename="apply-child.xlsx",
            parent_job_id=validate_with_child_id,
        )
        await jobs.insert_job(
            pg_pool,
            job_id=validate_without_child_id,
            company_id=fresh_company_id,
            phase="validate",
            importer_slug="xlsx",
            file_path="/tmp/validate-without-child.xlsx",
            source_filename="validate-without-child.xlsx",
        )
        await pg_pool.execute(
            "UPDATE catalog_import.jobs SET status = 'awaiting_apply' WHERE id = $1",
            validate_without_child_id,
        )

        result = await jobs.list_active_uploads(
            pg_pool,
            company_id=fresh_company_id,
            limit=100,
            offset=0,
        )

        result_ids = {row["id"] for row in result}
        assert validate_with_child_id not in result_ids
        assert apply_child_id in result_ids
        assert validate_without_child_id in result_ids
    finally:
        for job_id in reversed(created_ids):
            await pg_pool.execute("DELETE FROM catalog_import.jobs WHERE id = $1", job_id)


@pytest.mark.asyncio
async def test_failed_upload_is_listed_until_it_is_hidden(
    pg_pool,
    fresh_company_id,
) -> None:
    """Упавшая задача видна, пока её не спрятали кнопкой.

    Раньше было наоборот: `completed` брал `failed` только с проставленным
    `archived_at`, то есть показывал ровно то, что человек убрал с глаз, и
    прятал то, что он ещё не видел. Сценарий инцидента NEC-540 — «не
    разобралось ни одной строки» — на пульте выглядел как «результата нет».
    """
    failed_id = uuid4()

    try:
        await jobs.insert_job(
            pg_pool,
            job_id=failed_id,
            company_id=fresh_company_id,
            phase="validate",
            importer_slug="xlsx",
            file_path="/tmp/failed.xlsx",
            source_filename="failed.xlsx",
        )
        await pg_pool.execute(
            "UPDATE catalog_import.jobs SET status = 'failed' WHERE id = $1",
            failed_id,
        )

        listed = await jobs.list_completed_uploads(
            pg_pool, company_id=fresh_company_id, limit=100, offset=0
        )
        assert failed_id in {row["id"] for row in listed}

        await jobs.archive_failed_job(pg_pool, failed_id)

        after_hiding = await jobs.list_completed_uploads(
            pg_pool, company_id=fresh_company_id, limit=100, offset=0
        )
        assert failed_id not in {row["id"] for row in after_hiding}
    finally:
        await pg_pool.execute("DELETE FROM catalog_import.jobs WHERE id = $1", failed_id)


@pytest.mark.asyncio
async def test_list_completed_uploads_filters_apply_done_and_unhidden_failed() -> None:
    pool = AsyncMock()
    pool.fetch.return_value = []

    result = await jobs.list_completed_uploads(pool, company_id=None, limit=100, offset=0)

    assert result == []
    sql = pool.fetch.await_args.args[0]
    assert "job.phase = 'apply' AND job.status = 'done'" in sql
    assert "job.status = 'images_cancelled'" in sql
    assert "job.status = 'cancelled'" in sql
    assert "job.status = 'failed'" in sql
    assert "job.archived_at IS NOT NULL" not in sql
    assert "AND job.archived_at IS NULL" in sql
    assert pool.fetch.await_args.args[1:] == (None, 100, 0)


@pytest.mark.asyncio
async def test_image_task_progress_counts_uploaded_and_remaining() -> None:
    pool = AsyncMock()
    pool.fetchrow.return_value = {
        "total": 10,
        "uploaded": 7,
        "pending": 1,
        "running": 2,
        "failed": 1,
        "cancelled": 0,
    }

    result = await jobs.image_task_progress(pool, "job-id")

    assert result == {
        "total": 10,
        "uploaded": 7,
        "remaining": 3,
        "pending": 1,
        "running": 2,
        "failed": 1,
        "cancelled": 0,
    }
    sql = pool.fetchrow.await_args.args[0]
    assert "uploaded_url IS NOT NULL" in sql
    assert "WHERE job_id = $1" in sql


@pytest.mark.asyncio
async def test_update_progress_sets_percent_and_merges_row_counts(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="validate", status="running")

    await jobs.update_progress(pg_pool, job_id=job_id, processed=50, total=200, step="validating")

    job = await jobs.get_job(pg_pool, job_id)
    assert job["progress"] == 25  # floor(50/200*100)
    assert job["step"] == "validating"
    assert job["stats"]["processed_rows"] == 50
    assert job["stats"]["total_rows"] == 200


@pytest.mark.asyncio
async def test_update_progress_zero_total_is_safe(pg_pool, insert_job, fresh_company_id) -> None:
    job_id = await insert_job(company_id=fresh_company_id, phase="apply", status="running")

    await jobs.update_progress(pg_pool, job_id=job_id, processed=0, total=0)

    job = await jobs.get_job(pg_pool, job_id)
    assert job["progress"] == 0
    assert job["stats"]["total_rows"] == 0


@pytest.mark.asyncio
async def test_image_task_progress_for_jobs_batches_by_job_id(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_a = await insert_job(
        company_id=fresh_company_id, phase="apply", status="downloading_images"
    )
    job_b = await insert_job(
        company_id=fresh_company_id, phase="apply", status="downloading_images"
    )

    async def _add(job_id, status, uploaded_url=None):
        await pg_pool.execute(
            """
            INSERT INTO catalog_import.image_tasks
                (job_id, company_id, source_url, status, uploaded_url)
            VALUES ($1, $2, 'http://x/img.jpg', $3, $4)
            """,
            job_id,
            fresh_company_id,
            status,
            uploaded_url,
        )

    await _add(job_a, "done", "http://cdn/a.jpg")
    await _add(job_a, "pending")
    await _add(job_b, "failed")

    try:
        result = await jobs.image_task_progress_for_jobs(pg_pool, [job_a, job_b])

        assert result[job_a]["total"] == 2
        assert result[job_a]["uploaded"] == 1
        assert result[job_a]["remaining"] == 1
        assert result[job_b]["total"] == 1
        assert result[job_b]["failed"] == 1
        assert result[job_b]["remaining"] == 0
    finally:
        await pg_pool.execute(
            "DELETE FROM catalog_import.image_tasks WHERE job_id = ANY($1::uuid[])",
            [job_a, job_b],
        )
