import asyncio
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import UUID

import pytest

from catalog_importer.workers import image_runner
from catalog_importer.workers.errors import ImageSourceError, RetriableError
from catalog_importer.workers.image_runner import (
    _finish_job_if_images_complete,
    _run_completion_actions,
    process_image_message,
)
from catalog_importer.workers.stream_consumer import Message


@pytest.mark.asyncio
async def test_process_image_message_does_not_ack_when_db_lease_is_still_live() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    message = Message(
        id="1-0",
        fields={"image_task_id": "00000000-0000-0000-0000-000000000001"},
    )
    handler = AsyncMock()

    with patch(
        "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
        new_callable=AsyncMock,
    ) as acquire, patch(
        "catalog_importer.workers.image_runner.image_tasks.get_image_task",
        new_callable=AsyncMock,
    ) as get_task:
        acquire.return_value = None
        get_task.return_value = {
            "status": "running",
            "lease_expires_at": datetime.now(UTC) + timedelta(seconds=5),
        }

        await process_image_message(
            deps,
            consumer_id="worker-2",
            message=message,
            handler=handler,
        )

    handler.assert_not_awaited()
    deps.redis.xack.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_image_message_acks_when_unacquired_task_is_terminal() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    message = Message(
        id="1-0",
        fields={"image_task_id": "00000000-0000-0000-0000-000000000001"},
    )
    handler = AsyncMock()

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.get_image_task",
            new_callable=AsyncMock,
            return_value={"status": "done", "lease_expires_at": None},
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
        ) as completion,
    ):
        await process_image_message(
            deps,
            consumer_id="worker-2",
            message=message,
            handler=handler,
        )

    handler.assert_not_awaited()
    completion.assert_awaited_once()
    deps.redis.xack.assert_awaited_once_with(
        "catalog_import:images",
        "catalog-importer-image-workers",
        "1-0",
    )


@pytest.mark.asyncio
async def test_process_image_message_acks_cancelled_task_without_handler() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    message = Message(
        id="1-0",
        fields={"image_task_id": "00000000-0000-0000-0000-000000000001"},
    )
    handler = AsyncMock()

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.get_image_task",
            new_callable=AsyncMock,
            return_value={"status": "cancelled", "lease_expires_at": None},
        ),
    ):
        await process_image_message(
            deps,
            consumer_id="worker-2",
            message=message,
            handler=handler,
        )

    handler.assert_not_awaited()
    deps.redis.xack.assert_awaited_once_with(
        "catalog_import:images",
        "catalog-importer-image-workers",
        "1-0",
    )


@pytest.mark.asyncio
async def test_process_image_message_requeues_completion_for_terminal_done_task() -> None:
    # Доводка упала об недоступный api-server. Сообщение обязано быть
    # подтверждено, а задача — вернуться в хвост очереди: оставленное в
    # pending, оно разбиралось бы раньше новых и держало бы всю очередь.
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api_gate=SimpleNamespace(trip=Mock()),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    message = Message(
        id="1-0",
        fields={"image_task_id": "00000000-0000-0000-0000-000000000001"},
    )

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.get_image_task",
            new_callable=AsyncMock,
            return_value={
                "id": UUID("00000000-0000-0000-0000-000000000001"),
                "job_id": UUID("00000000-0000-0000-0000-000000000002"),
                "company_id": 42,
                "status": "done",
                "lease_expires_at": None,
            },
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
            side_effect=RetriableError("publish unavailable"),
        ),
    ):
        await process_image_message(
            deps,
            consumer_id="worker-2",
            message=message,
            handler=AsyncMock(),
        )

    deps.redis.xack.assert_awaited_once_with(
        "catalog_import:images",
        "catalog-importer-image-workers",
        "1-0",
    )
    deps.redis.xadd.assert_awaited_once()
    deps.api_gate.trip.assert_called_once()


@pytest.mark.asyncio
async def test_run_completion_actions_reuses_lock_connection_for_product_queries() -> None:
    class _Transaction:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _Connection:
        def transaction(self):
            return _Transaction()

        async def execute(self, query, *args):
            return "UPDATE 1"

        async def fetchrow(self, query, *args):
            return {
                "total": 1,
                "pending": 0,
                "running": 0,
                "done": 1,
                "failed": 0,
                "uploaded": 1,
                "attached": 0,
                "publish_requested": 0,
                "publish_after_upload": False,
            }

        async def fetch(self, query, *args):
            return [{"uploaded_url": "/static/a.jpg", "thumbnail_url": "/static/a_thumb512.webp"}]

    class _Acquire:
        def __init__(self, pool):
            self.pool = pool

        async def __aenter__(self):
            self.pool.acquire_count += 1
            return self.pool.conn

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _Pool:
        def __init__(self):
            self.acquire_count = 0
            self.conn = _Connection()

        def acquire(self):
            return _Acquire(self)

    pool = _Pool()
    deps = SimpleNamespace(
        pool=pool,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(),
            publish_import_product_if_ready=AsyncMock(),
        ),
    )
    task = {
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }

    with (
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
        # Список на переиндексацию пишется мимо лока, отдельным коммитом.
        patch(
            "catalog_importer.workers.image_runner.job_reindex.remember_changed",
            new_callable=AsyncMock,
        ),
    ):
        await _run_completion_actions(deps, task)

    assert pool.acquire_count == 1
    deps.api.attach_import_images.assert_awaited_once_with(
        company_id=42,
        product_id=99,
        image_urls=["/static/a.jpg"],
        thumbnail_urls=["/static/a_thumb512.webp"],
        source_urls=None,
        publish=False,
        job_id=task["job_id"],
        new_product=False,
    )
    deps.api.publish_import_product_if_ready.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_image_message_marks_done_and_acks_after_handler() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api=SimpleNamespace(publish_import_product_if_ready=AsyncMock()),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})
    handler = AsyncMock(return_value="/static/uploaded.jpg")

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ) as mark_done,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value={
                "total": 1,
                "pending": 0,
                "running": 0,
                "done": 1,
                "failed": 0,
                "uploaded": 0,
                "attached": 0,
                "publish_requested": 0,
                "publish_after_upload": False,
            },
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=handler,
        )

    handler.assert_awaited_once_with(task)
    mark_done.assert_awaited_once_with(
        deps.pool,
        image_task_id=UUID(task["id"]),
        worker_id="worker-1",
        uploaded_url="/static/uploaded.jpg",
        thumbnail_url=None,
    )
    deps.redis.xack.assert_awaited_once_with(
        "catalog_import:images",
        "catalog-importer-image-workers",
        "1-0",
    )
    heartbeat.stop.assert_awaited_once()
    deps.api.publish_import_product_if_ready.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_image_message_does_not_ack_when_mark_done_loses_lease() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api=SimpleNamespace(publish_import_product_if_ready=AsyncMock()),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=False,
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
        ) as completion,
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=AsyncMock(),
        )

    completion.assert_not_awaited()
    deps.redis.xack.assert_not_awaited()
    heartbeat.stop.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_image_message_uses_default_image_handler() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.handle_image_task",
            new_callable=AsyncMock,
            return_value="https://cdn.example/image.jpg",
        ) as handle_task,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value={
                "total": 1,
                "pending": 0,
                "running": 0,
                "done": 1,
                "failed": 0,
                "uploaded": 0,
                "attached": 0,
                "publish_requested": 0,
                "publish_after_upload": False,
            },
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
        )

    handle_task.assert_awaited_once_with(deps, task)
    heartbeat.stop.assert_awaited_once()


@pytest.mark.asyncio
async def test_process_image_message_publishes_when_all_product_images_done() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api=SimpleNamespace(publish_import_product_if_ready=AsyncMock()),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})
    handler = AsyncMock()

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value={
                "total": 2,
                "pending": 0,
                "running": 0,
                "done": 2,
                "failed": 0,
                "uploaded": 2,
                "attached": 2,
                "publish_requested": 0,
                "publish_after_upload": True,
            },
        ) as summary,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_product_image_tasks_publish_requested",
            new_callable=AsyncMock,
            return_value=True,
        ) as mark_publish_requested,
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=handler,
        )

    summary.assert_awaited_once_with(deps.pool, job_id=task["job_id"], product_id=99)
    deps.api.publish_import_product_if_ready.assert_awaited_once_with(
        company_id=42,
        product_id=99,
        publish_after_upload=True,
        job_id=task["job_id"],
        new_product=False,
    )
    mark_publish_requested.assert_awaited_once_with(
        deps.pool,
        job_id=task["job_id"],
        product_id=99,
    )


@pytest.mark.asyncio
async def test_process_image_message_attaches_full_product_image_set_when_complete() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api=SimpleNamespace(
            attach_import_images=AsyncMock(),
            publish_import_product_if_ready=AsyncMock(),
        ),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value={
                "total": 2,
                "pending": 0,
                "running": 0,
                "done": 2,
                "failed": 0,
                "uploaded": 2,
                "attached": 0,
                "publish_requested": 0,
                "publish_after_upload": False,
            },
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_uploaded_images",
            new_callable=AsyncMock,
            return_value=[
                {"uploaded_url": "/static/a.jpg", "thumbnail_url": "/static/a_thumb512.webp",
                 "source_url": "https://shop/a.jpg"},
                {"uploaded_url": "/static/b.jpg", "thumbnail_url": None,
                 "source_url": "https://shop/b.jpg"},
            ],
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_product_image_tasks_attached",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=AsyncMock(return_value="/static/b.jpg"),
        )

    deps.api.attach_import_images.assert_awaited_once_with(
        company_id=42,
        product_id=99,
        image_urls=["/static/a.jpg", "/static/b.jpg"],
        thumbnail_urls=["/static/a_thumb512.webp", None],
        source_urls=["https://shop/a.jpg", "https://shop/b.jpg"],
        publish=False,
        job_id=task["job_id"],
        new_product=False,
    )
    deps.api.publish_import_product_if_ready.assert_not_awaited()


@pytest.mark.asyncio
async def test_process_image_message_requeues_when_publish_retry_is_needed() -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api_gate=SimpleNamespace(trip=Mock()),
        api=SimpleNamespace(
            publish_import_product_if_ready=AsyncMock(
                side_effect=RetriableError("publish unavailable")
            )
        ),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value={
                "total": 1,
                "pending": 0,
                "running": 0,
                "done": 1,
                "failed": 0,
                "uploaded": 1,
                "attached": 1,
                "publish_requested": 0,
                "publish_after_upload": True,
            },
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ) as finish_job,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_failed",
            new_callable=AsyncMock,
        ) as mark_failed,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.reset_image_task_lease_on_retry",
            new_callable=AsyncMock,
        ) as reset_retry,
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=AsyncMock(),
        )

    deps.redis.xack.assert_awaited_once()
    deps.redis.xadd.assert_awaited_once()
    deps.api_gate.trip.assert_called_once()
    mark_failed.assert_not_awaited()
    reset_retry.assert_not_awaited()
    finish_job.assert_not_awaited()
    deps.api.publish_import_product_if_ready.assert_awaited_once_with(
        company_id=42,
        product_id=99,
        publish_after_upload=True,
        job_id=task["job_id"],
        new_product=False,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "summary",
    [
        {
            "total": 2,
            "pending": 1,
            "running": 0,
            "done": 1,
            "failed": 0,
            "uploaded": 1,
            "attached": 0,
            "publish_requested": 0,
            "publish_after_upload": True,
        },
        {
            # Все фото товара упали: публиковать нечего, api-server откажет.
            "total": 2,
            "pending": 0,
            "running": 0,
            "done": 0,
            "failed": 2,
            "uploaded": 0,
            "attached": 0,
            "publish_requested": 0,
            "publish_after_upload": True,
        },
        {
            "total": 2,
            "pending": 0,
            "running": 0,
            "done": 2,
            "failed": 0,
            "uploaded": 2,
            "attached": 2,
            "publish_requested": 2,
            "publish_after_upload": True,
        },
        {
            "total": 2,
            "pending": 0,
            "running": 0,
            "done": 2,
            "failed": 0,
            "uploaded": 2,
            "attached": 2,
            "publish_requested": 2,
            "publish_after_upload": False,
        },
    ],
)
async def test_process_image_message_does_not_publish_when_not_ready(summary) -> None:
    deps = SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        api=SimpleNamespace(publish_import_product_if_ready=AsyncMock()),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )
    task = {
        "id": "00000000-0000-0000-0000-000000000001",
        "job_id": "00000000-0000-0000-0000-000000000002",
        "company_id": 42,
        "product_id": 99,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat"
        ) as start_heartbeat,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_done",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value=summary,
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ),
    ):
        heartbeat = AsyncMock()
        start_heartbeat.return_value = heartbeat

        await process_image_message(
            deps,
            consumer_id="worker-1",
            message=message,
            handler=AsyncMock(),
        )

    deps.api.publish_import_product_if_ready.assert_not_awaited()


def _finish_deps() -> SimpleNamespace:
    return SimpleNamespace(pool=object(), api=SimpleNamespace())


@pytest.mark.asyncio
async def test_finish_job_if_images_complete_closes_downloading_job() -> None:
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000002", "company_id": 7}
    summary = {"total": 2, "pending": 0, "running": 0, "done": 2, "failed": 0}
    job = {
        "status": "downloading_images",
        "feed_source_id": 3,
        "stats": {"error_count": 0, "image_tasks": {"inserted": 2}},
    }

    p_summary, p_job, p_finish, p_reindex = _finish_patches(summary, job=job)
    with p_summary, p_job, p_finish as finish_job, p_reindex as reindex:
        await _finish_job_if_images_complete(deps, task)

    finish_job.assert_awaited_once_with(
        deps.pool,
        job_id=task["job_id"],
        expected_status="downloading_images",
        status="done",
        stats={
            "error_count": 0,
            "image_tasks": {
                "inserted": 2,
                "total": 2,
                "pending": 0,
                "running": 0,
                "done": 2,
                "failed": 0,
            },
        },
        progress=100,
    )
    # Фото докачались и опубликовались уже после записи товаров: задача
    # закончилась только сейчас, и поиск обновляется один раз — здесь.
    reindex.assert_awaited_once_with(
        deps.pool, deps.api, job_id=task["job_id"], company_id=7, feed_source_id=3
    )


@pytest.mark.asyncio
async def test_finish_job_if_images_complete_skips_resync_when_job_not_downloading() -> None:
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000003", "company_id": 7}
    summary = {"total": 2, "pending": 0, "running": 0, "done": 2, "failed": 0}

    p_summary, p_job, p_finish, p_reindex = _finish_patches(
        summary, job={"status": "done", "stats": {}}
    )
    with p_summary, p_job, p_finish as finish_job, p_reindex as reindex:
        await _finish_job_if_images_complete(deps, task)

    finish_job.assert_not_awaited()
    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_job_if_images_complete_resync_failure_is_swallowed() -> None:
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000004", "company_id": 7}
    summary = {"total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0}

    p_summary, p_job, p_finish, p_reindex = _finish_patches(summary)
    with p_summary, p_job, p_finish, p_reindex as reindex:
        reindex.side_effect = RuntimeError("api down")
        # Провал переиндексации не должен ронять обработку картинок.
        await _finish_job_if_images_complete(deps, task)

    reindex.assert_awaited_once()


@contextmanager
def _summary_patches(summary):
    """Дешёвая проверка «есть ли незаконченные» согласована со сводкой."""
    unfinished = summary["pending"] > 0 or summary["running"] > 0
    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.job_has_unfinished_image_tasks",
            new_callable=AsyncMock,
            return_value=unfinished,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.job_image_task_summary",
            new_callable=AsyncMock,
            return_value=summary,
        ) as full,
    ):
        yield full


def _finish_patches(summary, *, job=None, transitioned=True):
    return (
        _summary_patches(summary),
        patch(
            "catalog_importer.workers.image_runner.job_repo.get_job",
            new_callable=AsyncMock,
            return_value=job or {"status": "downloading_images", "stats": {}},
        ),
        patch(
            "catalog_importer.workers.image_runner.job_repo.finish_job_from",
            new_callable=AsyncMock,
            return_value=transitioned,
        ),
        patch(
            "catalog_importer.workers.image_runner.job_reindex.reindex_job",
            new_callable=AsyncMock,
        ),
    )


@pytest.mark.asyncio
async def test_finish_job_if_images_complete_skips_resync_when_another_worker_finished() -> None:
    """Статус прочитан как `downloading_images`, но переход выиграл сосед.

    Ресинк уже попросил он; второй запрос — полный переиндекс компании зря.
    """
    deps = SimpleNamespace(pool=object(), api=SimpleNamespace(resync_products=AsyncMock()))
    task = {"job_id": "00000000-0000-0000-0000-000000000005", "company_id": 7}
    summary = {"total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0}

    p_summary, p_job, p_finish, p_reindex = _finish_patches(summary, transitioned=False)
    with p_summary, p_job, p_finish, p_reindex as reindex:
        await _finish_job_if_images_complete(deps, task)

    reindex.assert_not_awaited()


@pytest.mark.asyncio
async def test_finish_job_if_every_photo_failed_still_reindexes_once() -> None:
    """Ни одно фото не скачалось — все товары пройдены, индекс обновляется как есть."""
    deps = SimpleNamespace(pool=object(), api=SimpleNamespace(resync_products=AsyncMock()))
    task = {"job_id": "00000000-0000-0000-0000-000000000006", "company_id": 7}
    summary = {"total": 3, "pending": 0, "running": 0, "done": 0, "failed": 3}

    p_summary, p_job, p_finish, p_reindex = _finish_patches(summary)
    with p_summary, p_job, p_finish as finish_job, p_reindex as reindex:
        await _finish_job_if_images_complete(deps, task)

    assert finish_job.await_args.kwargs["status"] == "done_with_warnings"
    reindex.assert_awaited_once_with(
        deps.pool, deps.api, job_id=task["job_id"], company_id=7, feed_source_id=None
    )


@pytest.mark.asyncio
async def test_finish_job_waits_while_a_photo_is_still_pending() -> None:
    """Пока хоть одно фото в работе — ни закрытия, ни ресинка: на каждое фото его не шлём."""
    deps = SimpleNamespace(pool=object(), api=SimpleNamespace(resync_products=AsyncMock()))
    task = {"job_id": "00000000-0000-0000-0000-000000000007", "company_id": 7}
    summary = {"total": 3, "pending": 1, "running": 0, "done": 1, "failed": 1}

    p_summary, p_job, p_finish, p_reindex = _finish_patches(summary)
    with p_summary, p_job, p_finish as finish_job, p_reindex as reindex:
        await _finish_job_if_images_complete(deps, task)

    finish_job.assert_not_awaited()
    reindex.assert_not_awaited()


# ── Фотографии Transistor: сессия и перелогин ─────────────────────────────


@pytest.mark.asyncio
async def test_image_task_carries_the_session_cookie(monkeypatch) -> None:
    """Куки берутся по хосту: парсера у image-воркера нет вовсе."""
    seen: dict = {}

    async def fake_cookie(redis, url, *, login, password, refresh=False, client=None):
        seen["url"] = url
        seen["refresh"] = refresh
        return "authToken=tok-42"

    async def fake_download(http, url, *, timeout_s, max_bytes, cookie=None):
        seen["cookie"] = cookie
        return SimpleNamespace(content=b"jpeg", content_type="image/jpeg", filename="a.jpg")

    monkeypatch.setattr(image_runner.transistor_auth, "cookie_for_url", fake_cookie)
    monkeypatch.setattr(image_runner, "download_image", fake_download)

    storage = AsyncMock()
    storage.upload_image = AsyncMock(
        return_value={"public_url": "https://s3/x.jpg", "variants": {}}
    )
    deps = SimpleNamespace(
        redis=AsyncMock(),
        image_http=AsyncMock(),
        image_download_timeout_s=10,
        image_download_max_bytes=1000,
        image_upload_bucket="products/imports",
        storage=storage,
        transistor_login="dealer@example.com",
        transistor_password="s3cret",
    )

    await image_runner.handle_image_task(
        deps,
        {"source_url": "https://assets.transistor.ru/files/v3/sites/file.file?id=A"},
    )

    assert seen["cookie"] == "authToken=tok-42"
    assert seen["refresh"] is False


@pytest.mark.asyncio
async def test_a_stale_session_is_refreshed_once_and_the_photo_retried(monkeypatch) -> None:
    """Сессия живёт полчаса, а картинок десятки тысяч — она протухнет посреди.

    Один перелогин и повтор дешевле, чем неудачная картинка в каждой задаче до
    конца импорта.
    """
    calls = {"cookie": [], "download": 0}

    async def fake_cookie(redis, url, *, login, password, refresh=False, client=None):
        calls["cookie"].append(refresh)
        return "authToken=fresh" if refresh else "authToken=stale"

    async def fake_download(http, url, *, timeout_s, max_bytes, cookie=None):
        calls["download"] += 1
        if cookie == "authToken=stale":
            raise RetriableError("image download returned 403 с сессией")
        return SimpleNamespace(content=b"jpeg", content_type="image/jpeg", filename="a.jpg")

    monkeypatch.setattr(image_runner.transistor_auth, "cookie_for_url", fake_cookie)
    monkeypatch.setattr(image_runner, "download_image", fake_download)

    storage = AsyncMock()
    storage.upload_image = AsyncMock(
        return_value={"public_url": "https://s3/x.jpg", "variants": {}}
    )
    deps = SimpleNamespace(
        redis=AsyncMock(),
        image_http=AsyncMock(),
        image_download_timeout_s=10,
        image_download_max_bytes=1000,
        image_upload_bucket="products/imports",
        storage=storage,
        transistor_login="dealer@example.com",
        transistor_password="s3cret",
    )

    url, _ = await image_runner.handle_image_task(
        deps,
        {"source_url": "https://assets.transistor.ru/files/v3/sites/file.file?id=A"},
    )

    assert url == "https://s3/x.jpg"
    assert calls["cookie"] == [False, True], "перелогин ровно один"
    assert calls["download"] == 2


def _failure_deps() -> SimpleNamespace:
    return SimpleNamespace(
        pool=None,
        redis=AsyncMock(),
        image_stream_name="catalog_import:images",
        image_consumer_group="catalog-importer-image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        max_attempts=3,
    )


@pytest.mark.asyncio
async def test_failed_image_runs_completion_actions() -> None:
    # Ссылка на страницу облака вместо картинки: задача падает окончательно,
    # и если она последняя, импорт не должен остаться в downloading_images.
    deps = _failure_deps()
    task = {
        "id": UUID("00000000-0000-0000-0000-000000000001"),
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
        "company_id": 22,
        "product_id": 7,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})
    handler = AsyncMock(side_effect=ValueError("image download response must be an image"))

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat",
            return_value=SimpleNamespace(stop=AsyncMock()),
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_failed",
            new_callable=AsyncMock,
            return_value=True,
        ) as mark_failed,
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
        ) as completion,
    ):
        await process_image_message(deps, consumer_id="w", message=message, handler=handler)

    mark_failed.assert_awaited_once()
    completion.assert_awaited_once_with(deps, task)
    deps.redis.xack.assert_awaited_once()


@pytest.mark.parametrize(
    ("error", "method"),
    [
        # Битая ссылка поставщика — warning: в GlitchTip не идёт.
        (ImageSourceError("image download returned 404"), "warning"),
        # Прочее — по-прежнему exception со стеком: это уже сбой импортёра.
        (RuntimeError("boom"), "exception"),
    ],
)
@pytest.mark.asyncio
async def test_failed_image_log_level_follows_the_cause(error, method) -> None:
    deps = _failure_deps()
    task = {
        "id": UUID("00000000-0000-0000-0000-000000000001"),
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
        "company_id": 22,
        "product_id": 7,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        # Логгер патчится целиком: настройка логов проекта снимает propagate,
        # и caplog его записей не видит.
        patch("catalog_importer.workers.image_runner.log") as log,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat",
            return_value=SimpleNamespace(stop=AsyncMock()),
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_failed",
            new_callable=AsyncMock,
            return_value=True,
        ) as mark_failed,
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
        ),
    ):
        await process_image_message(
            deps, consumer_id="w", message=message, handler=AsyncMock(side_effect=error)
        )

    mark_failed.assert_awaited_once()
    other = "exception" if method == "warning" else "warning"
    assert any(error in call.args for call in getattr(log, method).call_args_list)
    assert not any(error in call.args for call in getattr(log, other).call_args_list)


@pytest.mark.asyncio
async def test_completion_error_after_failed_image_still_acks() -> None:
    deps = _failure_deps()
    task = {
        "id": UUID("00000000-0000-0000-0000-000000000001"),
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
        "company_id": 22,
        "product_id": 7,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat",
            return_value=SimpleNamespace(stop=AsyncMock()),
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_failed",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
            side_effect=RuntimeError("db down"),
        ),
    ):
        await process_image_message(
            deps, consumer_id="w", message=message, handler=AsyncMock(side_effect=ValueError("x"))
        )

    deps.redis.xack.assert_awaited_once()


@pytest.mark.asyncio
async def test_attempts_exhausted_image_runs_completion_actions() -> None:
    # acquire сам помечает задачу failed, когда попытки кончились, и не отдаёт её.
    deps = _failure_deps()
    current = {
        "status": "failed",
        "lease_expires_at": None,
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
    }
    message = Message(id="1-0", fields={"image_task_id": "00000000-0000-0000-0000-000000000001"})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=None,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.get_image_task",
            new_callable=AsyncMock,
            return_value=current,
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
        ) as completion,
    ):
        await process_image_message(deps, consumer_id="w", message=message, handler=AsyncMock())

    completion.assert_awaited_once_with(deps, current)
    deps.redis.xack.assert_awaited_once()


@pytest.mark.asyncio
async def test_completion_retry_after_failed_image_requeues_task() -> None:
    deps = _failure_deps()
    deps.api_gate = SimpleNamespace(trip=Mock())
    task = {
        "id": UUID("00000000-0000-0000-0000-000000000001"),
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
        "company_id": 22,
        "product_id": 7,
    }
    message = Message(id="1-0", fields={"image_task_id": str(task["id"])})

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.acquire_image_task_for_worker",
            new_callable=AsyncMock,
            return_value=task,
        ),
        patch(
            "catalog_importer.workers.image_runner.start_image_task_heartbeat",
            return_value=SimpleNamespace(stop=AsyncMock()),
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_image_task_failed",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner._run_completion_actions",
            new_callable=AsyncMock,
            side_effect=RetriableError("api down"),
        ),
    ):
        await process_image_message(
            deps, consumer_id="w", message=message, handler=AsyncMock(side_effect=ValueError("x"))
        )

    deps.redis.xack.assert_awaited_once()
    deps.redis.xadd.assert_awaited_once()
    deps.api_gate.trip.assert_called_once()


@pytest.mark.asyncio
async def test_partial_image_set_is_attached_and_published() -> None:
    # Одна битая ссылка из трёх больше не держит две скачанные фотографии.
    task = {
        "job_id": UUID("00000000-0000-0000-0000-000000000002"),
        "company_id": 22,
        "product_id": 7,
    }
    summary = {
        "total": 3,
        "pending": 0,
        "running": 0,
        "done": 2,
        "failed": 1,
        "cancelled": 0,
        "uploaded": 2,
        "attached": 0,
        "publish_requested": 0,
        "publish_after_upload": True,
    }
    images = [
        {"uploaded_url": "https://s3/a.jpg", "thumbnail_url": "https://s3/a_t.webp"},
        {"uploaded_url": "https://s3/b.jpg", "thumbnail_url": None},
    ]
    deps = SimpleNamespace(
        pool=None,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(),
            publish_import_product_if_ready=AsyncMock(),
        ),
    )

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_image_task_summary",
            new_callable=AsyncMock,
            return_value=dict(summary),
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.product_uploaded_images",
            new_callable=AsyncMock,
            return_value=images,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_product_image_tasks_attached",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner.image_tasks.mark_product_image_tasks_publish_requested",
            new_callable=AsyncMock,
            return_value=True,
        ),
        patch(
            "catalog_importer.workers.image_runner._finish_job_if_images_complete",
            new_callable=AsyncMock,
        ) as finish,
    ):
        await _run_completion_actions(deps, task)

    deps.api.attach_import_images.assert_awaited_once_with(
        company_id=22,
        product_id=7,
        image_urls=["https://s3/a.jpg", "https://s3/b.jpg"],
        thumbnail_urls=["https://s3/a_t.webp", None],
        source_urls=None,
        publish=False,
        job_id=task["job_id"],
        new_product=False,
    )
    deps.api.publish_import_product_if_ready.assert_awaited_once()
    finish.assert_awaited_once()



@pytest.mark.asyncio
async def test_late_worker_sends_what_it_added_after_the_job_was_closed() -> None:
    """Сосед закрыл задачу, пока этот воркер прикреплял фото своего товара.

    Товар дописан в список уже после отправки — остаток уходит отсюда.
    """
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000008", "company_id": 7}
    summary = {"total": 2, "pending": 0, "running": 0, "done": 2, "failed": 0}
    job = {"id": task["job_id"], "phase": "apply", "status": "done", "stats": {}}

    p_summary, p_job, p_finish, _ = _finish_patches(summary, job=job)
    with (
        p_summary, p_job, p_finish as finish_job,
        patch(
            "catalog_importer.workers.image_runner.job_reindex.reindex_if_finished",
            new_callable=AsyncMock,
        ) as leftovers,
    ):
        await _finish_job_if_images_complete(deps, task)

    finish_job.assert_not_awaited()
    leftovers.assert_awaited_once_with(deps.pool, deps.api, job)


@pytest.mark.asyncio
async def test_lost_transition_still_sends_the_leftovers() -> None:
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000009", "company_id": 7}
    summary = {"total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0}
    closed = {"id": task["job_id"], "phase": "apply", "status": "done", "stats": {}}

    p_summary, _, p_finish, p_reindex = _finish_patches(summary, transitioned=False)
    with (
        p_summary, p_finish, p_reindex as reindex,
        patch(
            "catalog_importer.workers.image_runner.job_repo.get_job",
            new_callable=AsyncMock,
            side_effect=[{"status": "downloading_images", "stats": {}}, closed],
        ),
        patch(
            "catalog_importer.workers.image_runner.job_reindex.reindex_if_finished",
            new_callable=AsyncMock,
        ) as leftovers,
    ):
        await _finish_job_if_images_complete(deps, task)

    reindex.assert_not_awaited()
    leftovers.assert_awaited_once_with(deps.pool, deps.api, closed)


class _BoundedPool:
    """Пул на `size` соединений, который ждёт свободное, как asyncpg: без
    таймаута. Этого хватает, чтобы блокировка ждала вечно, а не падала."""

    class _Tx:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

    class _Conn:
        def __init__(self, pool):
            self._pool = pool

        def transaction(self):
            return _BoundedPool._Tx()

        async def execute(self, query, *args):
            return "UPDATE 1"

        async def fetchrow(self, query, *args):
            return {
                "total": 1, "pending": 0, "running": 0, "done": 1, "failed": 0,
                "uploaded": 1, "attached": 0, "publish_requested": 0,
                "publish_after_upload": False,
            }

        async def fetch(self, query, *args):
            return [{"uploaded_url": "u", "thumbnail_url": None}]

    class _Acquire:
        def __init__(self, pool):
            self._pool = pool

        async def __aenter__(self):
            await self._pool.slots.acquire()
            return _BoundedPool._Conn(self._pool)

        async def __aexit__(self, exc_type, exc, tb):
            self._pool.slots.release()
            return False

    def __init__(self, size: int):
        self.slots = asyncio.Semaphore(size)
        self.remembered: list[int] = []

    def acquire(self):
        return _BoundedPool._Acquire(self)

    async def execute(self, query, *args):
        async with self.acquire():
            if "job_changed_products" in query:
                self.remembered.extend(args[1])
            return "INSERT 0 1"


@pytest.mark.asyncio
async def test_completions_do_not_deadlock_when_every_connection_holds_a_lock() -> None:
    """20 сентября 2026 очередь фото встала у всех компаний: четыре доводки
    одновременно держали лок товара на всех четырёх соединениях пула и ждали
    пятое — записать товар в список на переиндексацию. Ожидание в asyncpg без
    таймаута, так что воркер висел молча, в статусе «жив»."""
    concurrency = 4
    pool = _BoundedPool(concurrency)
    inside = 0
    all_inside = asyncio.Event()

    async def attach(**kwargs):
        # Все четыре доводки должны оказаться под локом разом — как на проде.
        nonlocal inside
        inside += 1
        if inside == concurrency:
            all_inside.set()
        await all_inside.wait()
        return {"changed_product_ids": [kwargs["product_id"]]}

    deps = SimpleNamespace(
        pool=pool,
        api=SimpleNamespace(
            attach_import_images=AsyncMock(side_effect=attach),
            publish_import_product_if_ready=AsyncMock(),
        ),
    )
    job_id = "00000000-0000-0000-0000-00000000000d"
    tasks = [
        {"job_id": job_id, "company_id": 78, "product_id": pid}
        for pid in range(1, concurrency + 1)
    ]

    with patch(
        "catalog_importer.workers.image_runner._finish_job_if_images_complete",
        new_callable=AsyncMock,
    ):
        await asyncio.wait_for(
            asyncio.gather(*(_run_completion_actions(deps, t) for t in tasks)),
            timeout=5,
        )

    assert sorted(pool.remembered) == [1, 2, 3, 4]


@pytest.mark.asyncio
async def test_finish_job_does_not_count_the_whole_job_while_photos_remain() -> None:
    """Сводка по прогону — 62 тысячи строк, и считалась она после КАЖДОГО фото:
    это +0,36 ядра Postgres на всё время загрузки. Пока в прогоне есть
    незаконченные фото, закрывать нечего, и хватает одной дешёвой проверки."""
    deps = _finish_deps()
    task = {"job_id": "00000000-0000-0000-0000-000000000008", "company_id": 7}

    with (
        patch(
            "catalog_importer.workers.image_runner.image_tasks.job_has_unfinished_image_tasks",
            new_callable=AsyncMock,
            return_value=True,
        ) as unfinished,
        patch(
            "catalog_importer.workers.image_runner.image_tasks.job_image_task_summary",
            new_callable=AsyncMock,
        ) as full,
        patch(
            "catalog_importer.workers.image_runner.job_repo.finish_job_from",
            new_callable=AsyncMock,
        ) as finish_job,
    ):
        await _finish_job_if_images_complete(deps, task)

    unfinished.assert_awaited_once_with(deps.pool, job_id=task["job_id"])
    full.assert_not_awaited()
    finish_job.assert_not_awaited()
