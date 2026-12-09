"""Номер задачи и признак нового товара доходят до api-server.

api-server пишет по ним журнал действий: какой прогон поменял товар, и какие
товары созданы этим прогоном (их фото и публикация поштучно не пишутся, итог
по ним один — отчёт о задаче).
"""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID

import httpx
import pytest

from catalog_importer.clients.api_server import ApiServerClient
from catalog_importer.workers.errors import RetriableError

JOB_ID = UUID("7f1c2d3e-0000-4000-8000-000000000001")
# Источник фида в catalog_import — UUID, как и задача: asyncpg отдаёт объект,
# а не строку, и он обязан дойти до api-server в JSON.
FEED_ID = UUID("3ca989c3-721d-40e8-b94b-c5b228c8fb8f")


def _client(handler) -> ApiServerClient:
    return ApiServerClient(
        httpx.AsyncClient(base_url="http://api", transport=httpx.MockTransport(handler)),
        batch_retry_backoffs=(0, 0),
    )


def _recording(path: str, response: dict | None = None):
    seen: list[dict] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == path
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=response or {})

    return handler, seen


@pytest.mark.asyncio
async def test_upsert_batch_carries_the_job() -> None:
    handler, seen = _recording("/internal/import/products/upsert-batch", {"results": {}})

    await _client(handler).upsert_products_batch(
        1, [{"sku": "A"}], mode="apply", job_id=JOB_ID, feed_source_id=FEED_ID
    )

    assert seen[0]["job_id"] == str(JOB_ID)
    assert seen[0]["feed_source_id"] == str(FEED_ID)


@pytest.mark.asyncio
async def test_upsert_batch_without_job_sends_the_old_body() -> None:
    handler, seen = _recording("/internal/import/products/upsert-batch", {"results": {}})

    await _client(handler).upsert_products_batch(1, [{"sku": "A"}], mode="validate")

    assert seen[0] == {"company_id": 1, "products": [{"sku": "A"}], "mode": "validate"}


@pytest.mark.asyncio
async def test_attach_images_carries_job_and_new_product() -> None:
    handler, seen = _recording("/internal/import/products/images-batch")

    await _client(handler).attach_import_images(
        1, 42, ["a"], publish=False, job_id=JOB_ID, new_product=True
    )

    assert seen[0]["job_id"] == str(JOB_ID)
    assert seen[0]["images"][0]["new_product"] is True


@pytest.mark.asyncio
async def test_publish_if_ready_carries_job_and_new_product() -> None:
    handler, seen = _recording(
        "/internal/import/products/42/publish-if-ready", {"published": True}
    )

    await _client(handler).publish_import_product_if_ready(
        1, 42, publish_after_upload=True, job_id=JOB_ID, new_product=False
    )

    assert seen[0] == {
        "company_id": 1,
        "publish_after_upload": True,
        "job_id": str(JOB_ID),
        "new_product": False,
    }


@pytest.mark.asyncio
async def test_finalize_carries_the_job() -> None:
    handler, seen = _recording("/internal/import/products/finalize")

    await _client(handler).finalize_products(
        1, ["A"], delete_missing=True, job_id=JOB_ID, feed_source_id=FEED_ID
    )

    assert seen[0]["job_id"] == str(JOB_ID)
    assert seen[0]["feed_source_id"] == str(FEED_ID)


@pytest.mark.asyncio
async def test_job_report_is_sent_once_even_when_it_fails() -> None:
    """Отчёт не повторяется: повтор после потерянного ответа дал бы в журнале
    два итога одной задачи, а отчёт — не часть импорта."""
    calls = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content))
        return httpx.Response(502)

    with pytest.raises(RetriableError):
        await _client(handler).report_import_job({"company_id": 1, "job_id": str(JOB_ID)})

    assert len(calls) == 1


# --- Что создано этим прогоном ---------------------------------------------------


def test_image_task_rows_remember_whether_the_product_was_created():
    from catalog_importer.workers.pipeline.image_tasks import _flatten

    rows = [
        SimpleNamespace(sku="NEW", image_urls=("n1",), is_published=True),
        SimpleNamespace(sku="OLD", image_urls=("o1",), is_published=True),
    ]
    results = {
        "NEW": {"status": "created", "product_id": 1},
        "OLD": {"status": "updated", "product_id": 2},
    }

    assert _flatten(rows, results) == [
        (1, "n1", 0, True, True),
        (2, "o1", 0, True, False),
    ]


@pytest.mark.asyncio
async def test_image_completion_tells_api_server_which_products_are_new():
    from catalog_importer.workers import image_runner

    summary = {
        "total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0,
        "uploaded": 1, "attached": 0, "publish_requested": 0,
        "publish_after_upload": True, "product_created": True,
    }
    deps = SimpleNamespace(
        pool=None,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(),
            publish_import_product_if_ready=AsyncMock(),
        ),
    )
    task = {"job_id": JOB_ID, "company_id": 1, "product_id": 42}

    with (
        patch.object(
            image_runner.image_tasks, "product_image_task_summary",
            AsyncMock(return_value=dict(summary)),
        ),
        patch.object(
            image_runner.image_tasks, "product_uploaded_images",
            AsyncMock(return_value=[{"uploaded_url": "u", "thumbnail_url": None}]),
        ),
        patch.object(
            image_runner.image_tasks, "mark_product_image_tasks_attached",
            AsyncMock(return_value=True),
        ),
        patch.object(
            image_runner.image_tasks, "mark_product_image_tasks_publish_requested",
            AsyncMock(return_value=True),
        ),
        patch.object(image_runner, "_finish_job_if_images_complete", AsyncMock()),
    ):
        await image_runner._run_completion_actions(deps, task)

    attach = deps.api.attach_import_images.await_args.kwargs
    assert attach["job_id"] == JOB_ID
    assert attach["new_product"] is True
    publish = deps.api.publish_import_product_if_ready.await_args.kwargs
    assert publish["job_id"] == JOB_ID
    assert publish["new_product"] is True


# --- Отчёт о задаче --------------------------------------------------------------


def _job(**stats):
    return {
        "id": JOB_ID,
        "company_id": 1,
        "feed_source_id": FEED_ID,
        "status": "done_with_warnings",
        "stats": stats,
    }


@pytest.mark.asyncio
async def test_job_report_is_built_from_the_finished_job():
    from catalog_importer.workers.pipeline import apply

    api = SimpleNamespace(report_import_job=AsyncMock())
    deps = SimpleNamespace(pool=object(), api=api)
    stats = {
        "created": 5,
        "updated": 3,
        "error_count": 1,
        "skipped_pending_category": 2,
        "finalize": {"deleted_products": 4},
    }

    with patch.object(apply.job_repo, "get_job", AsyncMock(return_value=_job(**stats))):
        await apply._report_job(deps, {"id": JOB_ID})

    api.report_import_job.assert_awaited_once_with({
        "company_id": 1,
        "job_id": str(JOB_ID),
        "feed_source_id": str(FEED_ID),
        "status": "done_with_warnings",
        "created": 5,
        "processed_existing": 3,
        "deleted": 4,
        "errors": 1,
        "pending_category": 2,
    })


@pytest.mark.asyncio
async def test_job_report_of_a_failed_parse_has_zero_counts():
    from catalog_importer.workers.pipeline import apply

    api = SimpleNamespace(report_import_job=AsyncMock())
    deps = SimpleNamespace(pool=object(), api=api)
    job = {**_job(parse_errors=["x"]), "status": "failed"}

    with patch.object(apply.job_repo, "get_job", AsyncMock(return_value=job)):
        await apply._report_job(deps, {"id": JOB_ID})

    payload = api.report_import_job.await_args.args[0]
    assert payload["status"] == "failed"
    assert payload["created"] == payload["deleted"] == payload["errors"] == 0


@pytest.mark.asyncio
async def test_job_report_failure_does_not_break_the_job():
    from catalog_importer.workers.pipeline import apply

    api = SimpleNamespace(report_import_job=AsyncMock(side_effect=RetriableError("down")))
    deps = SimpleNamespace(pool=object(), api=api)

    with patch.object(apply.job_repo, "get_job", AsyncMock(return_value=_job())):
        await apply._report_job(deps, {"id": JOB_ID})


@pytest.mark.asyncio
async def test_old_client_without_report_is_tolerated():
    """Тестовые и старые заглушки клиента отчёта не знают — это не повод падать."""
    from catalog_importer.workers.pipeline import apply

    deps = SimpleNamespace(pool=object(), api=SimpleNamespace())

    with patch.object(apply.job_repo, "get_job", AsyncMock(return_value=_job())):
        await apply._report_job(deps, {"id": JOB_ID})


# --- Схема ---------------------------------------------------------------------


@pytest.mark.asyncio
async def test_image_task_stores_the_created_flag(pg_pool, insert_job, fresh_company_id):
    from catalog_importer.workers.pipeline.image_tasks import (
        insert_image_tasks,
        product_image_task_summary,
    )

    job_id = await insert_job(company_id=fresh_company_id)
    rows = [SimpleNamespace(sku="NEW", image_urls=("n1",), is_published=True)]

    inserted = await insert_image_tasks(
        pg_pool,
        job_id=job_id,
        company_id=fresh_company_id,
        rows=rows,
        upsert_results={"NEW": {"status": "created", "product_id": 77}},
    )
    summary = await product_image_task_summary(pg_pool, job_id=job_id, product_id=77)

    assert inserted[0]["product_created"] is True
    assert summary["product_created"] is True
