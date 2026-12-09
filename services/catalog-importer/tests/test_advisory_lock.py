"""Integration tests for company_advisory_lock — skipped if PG is unavailable."""
import asyncio

import pytest

from catalog_importer.workers.advisory_lock import company_advisory_lock


@pytest.mark.asyncio
async def test_lock_serializes_same_company(pg_pool) -> None:
    order: list[str] = []

    async def task_a():
        async with company_advisory_lock(pg_pool, company_id=999_001):
            order.append("A-enter")
            await asyncio.sleep(0.05)
            order.append("A-exit")

    async def task_b():
        # Small delay so A enters the lock first
        await asyncio.sleep(0.01)
        async with company_advisory_lock(pg_pool, company_id=999_001):
            order.append("B-enter")
            order.append("B-exit")

    await asyncio.gather(task_a(), task_b())

    # B must wait for A to release
    assert order.index("B-enter") > order.index("A-exit")


@pytest.mark.asyncio
async def test_lock_does_not_block_different_companies(pg_pool) -> None:
    order: list[str] = []

    async def task_a():
        async with company_advisory_lock(pg_pool, company_id=999_002):
            order.append("A-enter")
            await asyncio.sleep(0.1)
            order.append("A-exit")

    async def task_b():
        await asyncio.sleep(0.01)
        async with company_advisory_lock(pg_pool, company_id=999_003):
            order.append("B-enter")
            order.append("B-exit")

    await asyncio.gather(task_a(), task_b())

    # B should enter before A exits (different companies → no contention)
    assert order.index("B-enter") < order.index("A-exit")
