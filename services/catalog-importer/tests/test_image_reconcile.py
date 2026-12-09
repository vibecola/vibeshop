"""Сверка очереди с базой — интеграционные, пропускаются без Postgres."""
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.workers.image_reconcile import requeue_orphaned_image_tasks
from catalog_importer.workers.pipeline.image_tasks import (
    insert_image_tasks,
    list_orphaned_image_tasks,
    mark_image_tasks_requeued,
)


def _row(sku: str, image_urls: tuple[str, ...]) -> ProductRow:
    return ProductRow(
        row_number=1,
        sku=sku,
        name="Товар",
        price=Decimal("100"),
        old_price=None,
        quantity=None,
        unit=None,
        group_key=None,
        category_source=None,
        brand=None,
        image_urls=image_urls,
        about_product=None,
        equipment=None,
        warranty=None,
        extra_info=None,
        description=None,
        is_custom=False,
        is_published=False,
        characteristics=(),
    )


def _deps(pg_pool) -> SimpleNamespace:
    return SimpleNamespace(
        pool=pg_pool,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        reconcile_stale_s=0,
        reconcile_batch=2000,
    )


async def _seed(pg_pool, insert_job, company_id: int, status: str = "downloading_images"):
    job_id = await insert_job(company_id=company_id)
    await pg_pool.execute(
        "UPDATE catalog_import.jobs SET status = $2, phase = 'apply' WHERE id = $1",
        job_id,
        status,
    )
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", ("https://x/1.jpg", "https://x/2.jpg"))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 7001}},
    )
    return job_id, tasks


@pytest.mark.asyncio
async def test_pending_tasks_of_a_downloading_job_are_seen_as_orphaned(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Стрим пуст, а задачи ждут: значит записи вытеснил maxlen.
    job_id, tasks = await _seed(pg_pool, insert_job, fresh_company_id)

    orphaned = await list_orphaned_image_tasks(pg_pool, stale_seconds=0, limit=100)

    assert {task["id"] for task in tasks} <= {row["id"] for row in orphaned}

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_finished_and_cancelled_work_is_never_requeued(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id, tasks = await _seed(pg_pool, insert_job, fresh_company_id)
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'done' WHERE id = $1",
        tasks[0]["id"],
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'cancelled' WHERE id = $1",
        tasks[1]["id"],
    )

    orphaned = await list_orphaned_image_tasks(pg_pool, stale_seconds=0, limit=100)

    assert {task["id"] for task in tasks}.isdisjoint({row["id"] for row in orphaned})

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_tasks_of_a_cancelled_job_are_not_resurrected(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Прогон закрыли через cancel-images: его задачи возвращать некуда.
    job_id, tasks = await _seed(
        pg_pool, insert_job, fresh_company_id, status="images_cancelled"
    )

    orphaned = await list_orphaned_image_tasks(pg_pool, stale_seconds=0, limit=100)

    assert {task["id"] for task in tasks}.isdisjoint({row["id"] for row in orphaned})

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_fresh_tasks_are_left_alone(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Окно на гонку между выдачей сообщения и взятием аренды.
    job_id, tasks = await _seed(pg_pool, insert_job, fresh_company_id)

    orphaned = await list_orphaned_image_tasks(pg_pool, stale_seconds=3600, limit=100)

    assert {task["id"] for task in tasks}.isdisjoint({row["id"] for row in orphaned})

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_requeue_puts_tasks_back_and_does_not_repeat_itself(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id, tasks = await _seed(pg_pool, insert_job, fresh_company_id)
    deps = _deps(pg_pool)

    assert await requeue_orphaned_image_tasks(deps) >= len(tasks)
    assert deps.redis.xadd.await_count >= len(tasks)

    # Отметка о постановке: второй круг не должен собрать то же самое.
    deps.reconcile_stale_s = 3600
    deps.redis.xadd.reset_mock()
    assert await requeue_orphaned_image_tasks(deps) == 0
    deps.redis.xadd.assert_not_awaited()

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_mark_requeued_touches_only_pending(
    pg_pool, insert_job, fresh_company_id
) -> None:
    job_id, tasks = await _seed(pg_pool, insert_job, fresh_company_id)
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'done' WHERE id = $1",
        tasks[0]["id"],
    )

    touched = await mark_image_tasks_requeued(
        pg_pool, [task["id"] for task in tasks]
    )

    assert touched == 1

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_empty_requeue_touches_nothing(pg_pool) -> None:
    assert await mark_image_tasks_requeued(pg_pool, []) == 0
