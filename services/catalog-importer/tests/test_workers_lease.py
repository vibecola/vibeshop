"""Unit tests for Heartbeat (no PG required — monkeypatched)."""
import asyncio
from unittest.mock import patch

import pytest

from catalog_importer.workers.lease import start_heartbeat


@pytest.mark.asyncio
async def test_heartbeat_calls_refresh_periodically() -> None:
    call_count = 0

    async def fake_refresh(pool, *, job_id, worker_id, lease_ttl_s):
        nonlocal call_count
        call_count += 1

    with patch(
        "catalog_importer.workers.lease.job_repo.refresh_lease",
        side_effect=fake_refresh,
    ):
        heartbeat = start_heartbeat(
            pool=None,
            job_id="test-id",
            worker_id="w1",
            ttl_s=60,
            every_s=0.05,
        )
        await asyncio.sleep(0.18)
        await heartbeat.stop()

    assert call_count >= 2


@pytest.mark.asyncio
async def test_heartbeat_stops_on_stop() -> None:
    call_count = 0

    async def fake_refresh(pool, *, job_id, worker_id, lease_ttl_s):
        nonlocal call_count
        call_count += 1

    with patch(
        "catalog_importer.workers.lease.job_repo.refresh_lease",
        side_effect=fake_refresh,
    ):
        heartbeat = start_heartbeat(
            pool=None,
            job_id="test-id",
            worker_id="w1",
            ttl_s=60,
            every_s=0.05,
        )
        await asyncio.sleep(0.08)
        await heartbeat.stop()
        count_after_stop = call_count

        # Wait more time — counter should NOT grow
        await asyncio.sleep(0.1)
        assert call_count == count_after_stop
