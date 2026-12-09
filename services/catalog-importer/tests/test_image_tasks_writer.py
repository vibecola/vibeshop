"""Integration tests for write_image_tasks and count_pending_image_tasks."""
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from catalog_importer.importers.xlsx import ProductRow
from catalog_importer.workers.pipeline.image_tasks import (
    acquire_image_task_for_worker,
    bump_completion_attempt,
    cancel_unfinished_image_tasks,
    count_pending_image_tasks,
    insert_image_tasks,
    job_has_unfinished_image_tasks,
    job_image_task_summary,
    list_pending_image_tasks,
    mark_image_task_done,
    mark_product_image_tasks_attached,
    mark_product_image_tasks_publish_requested,
    product_image_task_summary,
    product_image_tasks_complete,
    product_uploaded_images,
    refresh_image_task_lease,
    write_image_tasks,
)


def _row(sku: str, image_urls: tuple[str, ...] = (), **kwargs) -> ProductRow:
    base = dict(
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
    base.update(kwargs)
    return ProductRow(**base)


@pytest.mark.asyncio
async def test_write_image_tasks_creates_one_per_url(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [_row("SKU-1", image_urls=("https://x/1.jpg", "https://x/2.jpg"))]
    upsert_results = {"SKU-1": {"status": "created", "product_id": 1001}}

    count = await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )

    assert count == 2
    pending = await count_pending_image_tasks(pg_pool, job_id)
    assert pending == 2

    # Cleanup
    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_write_image_tasks_skips_rows_without_product_id(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [_row("SKU-1", image_urls=("https://x/1.jpg",))]
    # no product_id in result
    upsert_results = {"SKU-1": {"status": "created"}}

    count = await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )

    assert count == 0

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_write_image_tasks_skips_rows_without_urls(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [_row("SKU-1", image_urls=())]
    upsert_results = {"SKU-1": {"status": "created", "product_id": 2001}}

    count = await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )

    assert count == 0

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_write_image_tasks_idempotent_on_replay(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [_row("SKU-1", image_urls=("https://x/1.jpg",))]
    upsert_results = {"SKU-1": {"status": "created", "product_id": 3001}}

    count1 = await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )
    count2 = await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )

    assert count1 == 1
    assert count2 == 0  # ON CONFLICT DO NOTHING

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_count_pending_image_tasks(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [
        _row("SKU-1", image_urls=("https://x/1.jpg", "https://x/2.jpg")),
        _row("SKU-2", image_urls=("https://x/3.jpg",)),
    ]
    upsert_results = {
        "SKU-1": {"status": "created", "product_id": 4001},
        "SKU-2": {"status": "updated", "product_id": 4002},
    }

    await write_image_tasks(
        pg_pool, job_id=job_id, company_id=company_id, rows=rows,
        upsert_results=upsert_results,
    )

    pending = await count_pending_image_tasks(pg_pool, job_id)
    assert pending == 3

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_insert_image_tasks_returns_inserted_task_ids(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    rows = [_row("SKU-1", image_urls=("https://x/1.jpg",))]

    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=rows,
        upsert_results={"SKU-1": {"status": "created", "product_id": 5001}},
    )

    assert len(tasks) == 1
    assert tasks[0]["job_id"] == job_id
    assert tasks[0]["company_id"] == company_id
    assert tasks[0]["status"] == "pending"

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_list_pending_image_tasks_returns_only_pending(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/1.jpg", "https://x/2.jpg"))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5101}},
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'running' WHERE id = $1",
        tasks[0]["id"],
    )

    pending = await list_pending_image_tasks(pg_pool, job_id)

    assert [task["id"] for task in pending] == [tasks[1]["id"]]

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_product_image_task_summary_counts_statuses_and_publish_flag(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    other_job_id = await insert_job(company_id=company_id)
    product_id = 5401
    other_product_id = 5402
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[
            _row(
                "SKU-1",
                image_urls=(
                    "https://x/summary-1.jpg",
                    "https://x/summary-2.jpg",
                    "https://x/summary-3.jpg",
                    "https://x/summary-4.jpg",
                ),
                is_published=True,
            ),
            _row(
                "SKU-2",
                image_urls=("https://x/summary-other-product.jpg",),
                is_published=True,
            ),
        ],
        upsert_results={
            "SKU-1": {"status": "created", "product_id": product_id},
            "SKU-2": {"status": "created", "product_id": other_product_id},
        },
    )
    await insert_image_tasks(
        pg_pool,
        job_id=other_job_id,
        company_id=company_id,
        rows=[
            _row(
                "SKU-3",
                image_urls=("https://x/summary-other-job.jpg",),
                is_published=True,
            )
        ],
        upsert_results={"SKU-3": {"status": "created", "product_id": product_id}},
    )
    product_task_ids = [
        task["id"] for task in tasks if task["product_id"] == product_id
    ]
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'running' WHERE id = $1",
        product_task_ids[1],
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'done' WHERE id = $1",
        product_task_ids[2],
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'failed' WHERE id = $1",
        product_task_ids[3],
    )

    summary = await product_image_task_summary(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )

    assert summary == {
        "total": 4,
        "pending": 1,
        "running": 1,
        "done": 1,
        "failed": 1,
        "cancelled": 0,
        "uploaded": 0,
        "attached": 0,
        "publish_requested": 0,
        "publish_after_upload": True,
        "product_created": True,
    }
    assert not await product_image_tasks_complete(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = ANY($1::uuid[])",
        [job_id, other_job_id],
    )


@pytest.mark.asyncio
async def test_job_image_task_summary_counts_all_products_for_job(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    other_job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[
            _row("SKU-1", image_urls=("https://x/job-1.jpg", "https://x/job-2.jpg")),
            _row("SKU-2", image_urls=("https://x/job-3.jpg",)),
        ],
        upsert_results={
            "SKU-1": {"status": "created", "product_id": 5451},
            "SKU-2": {"status": "created", "product_id": 5452},
        },
    )
    await insert_image_tasks(
        pg_pool,
        job_id=other_job_id,
        company_id=company_id,
        rows=[_row("SKU-3", image_urls=("https://x/other-job.jpg",))],
        upsert_results={"SKU-3": {"status": "created", "product_id": 5453}},
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'running' WHERE id = $1",
        tasks[0]["id"],
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'done' WHERE id = $1",
        tasks[1]["id"],
    )
    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'failed' WHERE id = $1",
        tasks[2]["id"],
    )

    summary = await job_image_task_summary(pg_pool, job_id=job_id)

    assert summary == {
        "total": 3,
        "pending": 0,
        "running": 1,
        "done": 1,
        "failed": 1,
        "cancelled": 0,
        "uploaded": 0,
        "attached": 0,
        "publish_requested": 0,
    }

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = ANY($1::uuid[])",
        [job_id, other_job_id],
    )


@pytest.mark.asyncio
async def test_product_image_tasks_complete_requires_all_done_and_at_least_one_task(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    product_id = 5501
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[
            _row(
                "SKU-1",
                image_urls=("https://x/complete-1.jpg", "https://x/complete-2.jpg"),
            )
        ],
        upsert_results={"SKU-1": {"status": "created", "product_id": product_id}},
    )

    assert not await product_image_tasks_complete(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )
    assert not await product_image_tasks_complete(
        pg_pool,
        job_id=job_id,
        product_id=999_999,
    )

    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'done' WHERE id = ANY($1::uuid[])",
        [task["id"] for task in tasks],
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET uploaded_url = '/static/' || source_url
         WHERE id = ANY($1::uuid[])
        """,
        [task["id"] for task in tasks],
    )

    summary = await product_image_task_summary(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )

    assert summary == {
        "total": 2,
        "pending": 0,
        "running": 0,
        "done": 2,
        "failed": 0,
        "cancelled": 0,
        "uploaded": 2,
        "attached": 0,
        "publish_requested": 0,
        "publish_after_upload": False,
        "product_created": True,
    }
    assert await product_image_tasks_complete(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )

    assert await mark_product_image_tasks_attached(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )
    assert await mark_product_image_tasks_publish_requested(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )
    images = await product_uploaded_images(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )
    assert [image["uploaded_url"] for image in images] == [
        "/static/https://x/complete-1.jpg",
        "/static/https://x/complete-2.jpg",
    ]

    await pg_pool.execute(
        "UPDATE catalog_import.image_tasks SET status = 'failed' WHERE id = $1",
        tasks[0]["id"],
    )

    assert not await product_image_tasks_complete(
        pg_pool,
        job_id=job_id,
        product_id=product_id,
    )

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_acquire_image_task_sets_10_second_lease_and_refreshes(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/1.jpg",))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5201}},
    )
    task_id = tasks[0]["id"]

    task = await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-1",
        lease_ttl_s=10,
        max_attempts=3,
    )

    assert task is not None
    assert task["status"] == "running"
    assert task["worker_id"] == "worker-1"
    assert task["attempt"] == 1
    assert task["lease_expires_at"] > datetime.now(UTC)
    assert task["lease_expires_at"] <= datetime.now(UTC) + timedelta(seconds=11)

    assert await refresh_image_task_lease(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-1",
        lease_ttl_s=10,
    )
    assert await mark_image_task_done(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-1",
        uploaded_url="/static/uploaded.jpg",
        thumbnail_url="/static/uploaded_thumb512.webp",
    )
    stored = await pg_pool.fetchrow(
        "SELECT uploaded_url, thumbnail_url FROM catalog_import.image_tasks WHERE id = $1",
        task_id,
    )
    assert stored["uploaded_url"] == "/static/uploaded.jpg"
    assert stored["thumbnail_url"] == "/static/uploaded_thumb512.webp"

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_acquire_image_task_reclaims_expired_running_task(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/1.jpg",))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5301}},
    )
    task_id = tasks[0]["id"]
    await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=task_id,
        worker_id="dead-worker",
        lease_ttl_s=10,
        max_attempts=3,
    )
    await pg_pool.execute(
        """
        UPDATE catalog_import.image_tasks
           SET lease_expires_at = now() - interval '1 second'
         WHERE id = $1
        """,
        task_id,
    )

    task = await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-2",
        lease_ttl_s=10,
        max_attempts=3,
    )

    assert task is not None
    assert task["worker_id"] == "worker-2"
    assert task["attempt"] == 2

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_cancel_unfinished_image_tasks_marks_pending_and_running(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/a.jpg", "https://x/b.jpg"))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5303}},
    )
    await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=tasks[0]["id"],
        worker_id="worker-1",
        lease_ttl_s=10,
        max_attempts=3,
    )

    cancelled = await cancel_unfinished_image_tasks(pg_pool, job_id=job_id)

    assert cancelled == 2
    rows = await pg_pool.fetch(
        """
        SELECT status, worker_id, lease_expires_at, error_text
          FROM catalog_import.image_tasks
         WHERE job_id = $1
         ORDER BY sort_order
        """,
        job_id,
    )
    assert [row["status"] for row in rows] == ["cancelled", "cancelled"]
    assert all(row["worker_id"] is None for row in rows)
    assert all(row["lease_expires_at"] is None for row in rows)
    assert all(row["error_text"] == "cancelled by user" for row in rows)

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_acquire_image_task_does_not_reenter_live_same_worker_task(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/live.jpg",))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5302}},
    )
    task_id = tasks[0]["id"]
    first = await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-1",
        lease_ttl_s=10,
        max_attempts=3,
    )

    second = await acquire_image_task_for_worker(
        pg_pool,
        image_task_id=task_id,
        worker_id="worker-1",
        lease_ttl_s=10,
        max_attempts=3,
    )

    assert first is not None
    assert second is None
    attempt = await pg_pool.fetchval(
        "SELECT attempt FROM catalog_import.image_tasks WHERE id = $1",
        task_id,
    )
    assert attempt == 1

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_pending_image_tasks_are_queued_product_by_product(
    pg_pool, insert_job, fresh_company_id
) -> None:
    """Порядок очереди — товар целиком, а не первое фото всех товаров.

    Все задачи прогона пишутся одной транзакцией, поэтому `created_at` у них
    совпадает, и раньше главным ключом сортировки оказывался `sort_order`.
    Воркер качал первые фото всего каталога, потом вторые: товар с четырьмя
    фото ждал четырёх полных проходов, а прикрепляются фото только когда
    готовы все. Один прогон так оставил 16 494 файла в S3 непривязанными.
    """
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[
            _row("SKU-1", image_urls=("https://x/a1.jpg", "https://x/a2.jpg")),
            _row("SKU-2", image_urls=("https://x/b1.jpg", "https://x/b2.jpg")),
        ],
        upsert_results={
            "SKU-1": {"status": "created", "product_id": 5201},
            "SKU-2": {"status": "created", "product_id": 5202},
        },
    )

    pending = await list_pending_image_tasks(pg_pool, job_id)

    assert [(task["product_id"], task["sort_order"]) for task in pending] == [
        (5201, 0),
        (5201, 1),
        (5202, 0),
        (5202, 1),
    ]

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_bump_completion_attempt_counts_separately_from_downloads(
    pg_pool, insert_job, fresh_company_id
) -> None:
    # Доводка падает по своим причинам (выкат api-server), и её попытки не
    # должны делать вид, что фото плохо скачивается.
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/1.jpg",))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5301}},
    )
    task_id = tasks[0]["id"]

    assert await bump_completion_attempt(
        pg_pool, image_task_id=task_id, error_text="api down"
    ) == 1
    assert await bump_completion_attempt(
        pg_pool, image_task_id=task_id, error_text="api down"
    ) == 2

    row = await pg_pool.fetchrow(
        "SELECT attempt, completion_attempt, error_text"
        "  FROM catalog_import.image_tasks WHERE id = $1",
        task_id,
    )
    assert row["attempt"] == 0
    assert row["completion_attempt"] == 2
    assert row["error_text"] == "api down"

    await pg_pool.execute(
        "DELETE FROM catalog_import.image_tasks WHERE job_id = $1", job_id
    )


@pytest.mark.asyncio
async def test_job_has_unfinished_image_tasks_sees_only_pending_and_running(
    pg_pool, insert_job, fresh_company_id
) -> None:
    company_id = fresh_company_id
    job_id = await insert_job(company_id=company_id)
    other_job_id = await insert_job(company_id=company_id)
    tasks = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=company_id,
        rows=[_row("SKU-1", image_urls=("https://x/u-1.jpg", "https://x/u-2.jpg"))],
        upsert_results={"SKU-1": {"status": "created", "product_id": 5461}},
    )
    # Незаконченное фото соседнего прогона не держит этот.
    await insert_image_tasks(
        pg_pool,
        job_id=other_job_id,
        company_id=company_id,
        rows=[_row("SKU-2", image_urls=("https://x/u-other.jpg",))],
        upsert_results={"SKU-2": {"status": "created", "product_id": 5462}},
    )
    set_status = "UPDATE catalog_import.image_tasks SET status = $2 WHERE id = $1"

    assert await job_has_unfinished_image_tasks(pg_pool, job_id=job_id) is True

    await pg_pool.execute(set_status, tasks[0]["id"], "done")
    await pg_pool.execute(set_status, tasks[1]["id"], "running")
    assert await job_has_unfinished_image_tasks(pg_pool, job_id=job_id) is True

    await pg_pool.execute(set_status, tasks[1]["id"], "failed")
    assert await job_has_unfinished_image_tasks(pg_pool, job_id=job_id) is False

    await pg_pool.execute(set_status, tasks[1]["id"], "cancelled")
    assert await job_has_unfinished_image_tasks(pg_pool, job_id=job_id) is False
