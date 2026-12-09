import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import catalog_importer.workers.image_worker as worker_module
from catalog_importer.workers.stream_consumer import Message


def test_entrypoint_module_importable() -> None:
    assert hasattr(worker_module, "main")
    assert hasattr(worker_module, "run_worker")
    assert hasattr(worker_module, "build_deps")


@pytest.mark.parametrize("concurrency", [1, 4, 8])
def test_pool_leaves_room_beyond_every_task_holding_a_lock(concurrency) -> None:
    # Каждая задача может держать лок и свой heartbeat разом, и главному
    # циклу всё равно должно остаться соединение.
    assert worker_module._pool_size(concurrency) > 2 * concurrency


@pytest.mark.asyncio
async def test_run_worker_exits_on_shutdown_and_limits_concurrency() -> None:
    worker_module.shutdown_event.clear()

    fake_deps = SimpleNamespace(
        redis=AsyncMock(),
        pool=AsyncMock(),
        api=AsyncMock(),
        image_http=AsyncMock(),
        storage=AsyncMock(),
        image_stream_name="test:images",
        image_consumer_group="image-workers",
        image_task_lease_ttl_s=10,
        image_task_heartbeat_s=3,
        reclaim_idle_ms=10_000,
        max_attempts=3,
        image_worker_concurrency=2,
        image_download_timeout_s=20.0,
        image_download_max_bytes=20 * 1024 * 1024,
        image_upload_bucket="products/imports",
        claim_every=20,
        reconcile_every_s=0,
        reconcile_stale_s=120,
        reconcile_batch=2000,
        api_gate=SimpleNamespace(
            is_open=True,
            ensure_ready=AsyncMock(),
            aclose=AsyncMock(),
        ),
    )

    messages = [
        Message(id="1-0", fields={"image_task_id": "task-1"}),
        Message(id="2-0", fields={"image_task_id": "task-2"}),
        Message(id="3-0", fields={"image_task_id": "task-3"}),
        Message(id="4-0", fields={"image_task_id": "task-4"}),
    ]
    claim_order: list[bool] = []
    reconcile_calls = 0
    active = 0
    max_active = 0
    processed = 0
    close_active_count = None
    ensure_calls = []

    async def fake_requeue_orphaned(deps):
        nonlocal reconcile_calls
        assert deps is fake_deps
        reconcile_calls += 1
        return 0

    async def fake_build_deps():
        return fake_deps

    async def fake_ensure_group(redis, *, stream, group):
        ensure_calls.append((redis, stream, group))

    async def fake_claim_or_read(
        redis,
        *,
        stream,
        group,
        consumer,
        min_idle_ms,
        block_ms,
        claim_first=True,
    ):
        assert redis is fake_deps.redis
        assert stream == "test:images"
        assert group == "image-workers"
        assert consumer
        assert min_idle_ms == 10_000
        assert block_ms == 2000
        claim_order.append(claim_first)
        await asyncio.sleep(0)
        if messages:
            return messages.pop(0)
        worker_module.shutdown_event.set()
        return None

    async def fake_process_image_message(deps, *, consumer_id, message):
        nonlocal active, max_active, processed
        assert deps is fake_deps
        assert consumer_id
        assert message.id
        active += 1
        max_active = max(max_active, active)
        try:
            await asyncio.sleep(0.02)
            processed += 1
        finally:
            active -= 1

    async def fake_close_deps(deps):
        nonlocal close_active_count
        assert deps is fake_deps
        close_active_count = active

    with (
        patch.object(worker_module, "build_deps", fake_build_deps),
        patch.object(worker_module, "ensure_consumer_group", fake_ensure_group),
        patch.object(worker_module, "claim_or_read", fake_claim_or_read),
        patch.object(
            worker_module,
            "process_image_message",
            fake_process_image_message,
        ),
        patch.object(worker_module, "close_deps", fake_close_deps),
        patch.object(
            worker_module, "requeue_orphaned_image_tasks", fake_requeue_orphaned
        ),
    ):
        try:
            await asyncio.wait_for(worker_module.run_worker(), timeout=2.0)
        finally:
            worker_module.shutdown_event.clear()

    assert ensure_calls == [(fake_deps.redis, "test:images", "image-workers")]
    assert processed == 4
    assert max_active == 2
    assert close_active_count == 0
    fake_deps.api_gate.ensure_ready.assert_awaited_once()
    # Сверка — только на простое: четыре сообщения подряд её не трогают,
    # зовётся она один раз, когда очередь отдала None.
    assert reconcile_calls == 1
    # Разбор pending — только на первом круге из двадцати: сообщение, которое
    # не удаётся подтвердить, иначе не пускало бы воркера к новым вовсе.
    assert claim_order[0] is True
    assert claim_order[1:] == [False] * (len(claim_order) - 1)
