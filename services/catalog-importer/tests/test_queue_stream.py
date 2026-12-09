from unittest.mock import AsyncMock

import pytest

from catalog_importer.queue.stream import (
    delete_image_entries_by_job_id,
    delete_import_entries_by_job_id,
    enqueue_image_task,
    enqueue_image_tasks,
    enqueue_import,
)


@pytest.mark.asyncio
async def test_enqueue_import_calls_xadd_with_expected_payload() -> None:
    redis = AsyncMock()

    await enqueue_import(
        redis,
        stream="catalog_import:imports",
        job_id="abc",
        phase="validate",
        company_id=42,
    )

    redis.xadd.assert_awaited_once()
    args, kwargs = redis.xadd.call_args
    assert args[0] == "catalog_import:imports"
    assert args[1] == {"job_id": "abc", "phase": "validate", "company_id": "42"}
    assert kwargs == {"maxlen": 10_000, "approximate": True}


@pytest.mark.asyncio
async def test_enqueue_image_task_calls_xadd_with_task_pointer() -> None:
    redis = AsyncMock()

    await enqueue_image_task(
        redis,
        stream="catalog_import:images",
        image_task_id="task-1",
        job_id="job-1",
        company_id=42,
    )

    redis.xadd.assert_awaited_once()
    args, kwargs = redis.xadd.call_args
    assert args[0] == "catalog_import:images"
    assert args[1] == {
        "image_task_id": "task-1",
        "job_id": "job-1",
        "company_id": "42",
    }
    assert kwargs == {"maxlen": 100_000, "approximate": True}


@pytest.mark.asyncio
async def test_enqueue_image_tasks_enqueues_each_task() -> None:
    redis = AsyncMock()

    count = await enqueue_image_tasks(
        redis,
        stream="catalog_import:images",
        tasks=[
            {"id": "task-1", "job_id": "job-1", "company_id": 42},
            {"id": "task-2", "job_id": "job-1", "company_id": 42},
        ],
    )

    assert count == 2
    assert redis.xadd.await_count == 2


@pytest.mark.asyncio
async def test_delete_import_entries_by_job_id_scans_and_xdel_matches() -> None:
    redis = AsyncMock()
    redis.xrange.return_value = [
        ("1-0", {"job_id": "skip"}),
        ("2-0", {"job_id": "target"}),
        ("3-0", {b"job_id": b"target"}),
    ]
    redis.xdel.return_value = 2

    deleted = await delete_import_entries_by_job_id(
        redis,
        stream="catalog_import:imports",
        job_id="target",
    )

    assert deleted == 2
    redis.xrange.assert_awaited_once_with(
        "catalog_import:imports",
        min="-",
        max="+",
        count=500,
    )
    redis.xdel.assert_awaited_once_with("catalog_import:imports", "2-0", "3-0")


@pytest.mark.asyncio
async def test_delete_import_entries_by_job_id_returns_zero_when_not_found() -> None:
    redis = AsyncMock()
    redis.xrange.return_value = [("1-0", {"job_id": "other"})]

    deleted = await delete_import_entries_by_job_id(
        redis,
        stream="catalog_import:imports",
        job_id="target",
    )

    assert deleted == 0
    redis.xdel.assert_not_awaited()


@pytest.mark.asyncio
async def test_delete_image_entries_by_job_id_scans_image_stream() -> None:
    redis = AsyncMock()
    redis.xrange.return_value = [
        ("1-0", {"job_id": "target", "image_task_id": "image-1"}),
        ("2-0", {"job_id": "other", "image_task_id": "image-2"}),
    ]
    redis.xdel.return_value = 1

    deleted = await delete_image_entries_by_job_id(
        redis,
        stream="catalog_import:images",
        job_id="target",
    )

    assert deleted == 1
    redis.xrange.assert_awaited_once_with(
        "catalog_import:images",
        min="-",
        max="+",
        count=500,
    )
    redis.xdel.assert_awaited_once_with("catalog_import:images", "1-0")
