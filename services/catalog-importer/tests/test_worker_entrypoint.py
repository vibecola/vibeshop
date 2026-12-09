import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

import catalog_importer.workers.import_worker as worker_module


def test_entrypoint_module_importable() -> None:
    assert hasattr(worker_module, "main")
    assert hasattr(worker_module, "run_worker")


@pytest.mark.asyncio
async def test_build_deps_includes_scheduler_fields() -> None:
    with (
        patch.object(worker_module, "create_postgres_pool", AsyncMock(return_value=AsyncMock())),
        patch.object(worker_module, "Redis") as redis_cls,
        patch.object(worker_module, "httpx") as httpx_mod,
        patch.object(worker_module, "ApiServerClient", return_value=AsyncMock()),
    ):
        redis_cls.from_url.return_value = AsyncMock()
        httpx_mod.AsyncClient.return_value = AsyncMock()
        deps = await worker_module.build_deps()

    assert hasattr(deps, "upload_dir")
    assert isinstance(deps.max_upload_mb, int)
    assert isinstance(deps.feed_fetch_timeout_s, int)
    assert isinstance(deps.scheduler_tick_s, int)
    assert isinstance(deps.scheduler_enabled, bool)
    assert hasattr(deps, "google_drive_client")
    assert hasattr(deps, "google_drive_limits")


@pytest.mark.asyncio
async def test_run_worker_exits_on_shutdown_event() -> None:
    # Reset the shutdown_event to not-set state
    worker_module.shutdown_event.clear()

    fake_deps = SimpleNamespace(
        redis=AsyncMock(),
        pool=AsyncMock(),
        api=AsyncMock(),
        stream_name="test:stream",
        consumer_group="grp",
        lease_ttl_s=120,
        heartbeat_s=40,
        reclaim_idle_ms=300_000,
        max_attempts=3,
        batch_size=100,
        parse=lambda path: ([], []),
    )
    fake_deps.pool.close = AsyncMock()
    fake_deps.api.aclose = AsyncMock()
    fake_deps.redis.aclose = AsyncMock()

    async def fake_build_deps():
        return fake_deps

    async def fake_ensure_group(redis, *, stream, group):
        pass

    async def fake_claim_or_read(redis, *, stream, group, consumer, min_idle_ms, block_ms):
        # Block briefly then return None so the loop iterates
        await asyncio.sleep(0.005)
        return None

    async def fake_close_deps(deps):
        pass

    with (
        patch.object(worker_module, "build_deps", fake_build_deps),
        patch.object(worker_module, "ensure_consumer_group", fake_ensure_group),
        patch.object(worker_module, "claim_or_read", fake_claim_or_read),
        patch.object(worker_module, "close_deps", fake_close_deps),
    ):
        task = asyncio.create_task(worker_module.run_worker())
        await asyncio.sleep(0.03)
        worker_module.shutdown_event.set()
        try:
            await asyncio.wait_for(task, timeout=2.0)
        except TimeoutError:
            task.cancel()
            pytest.fail("run_worker did not exit after shutdown_event was set")
        finally:
            worker_module.shutdown_event.clear()
