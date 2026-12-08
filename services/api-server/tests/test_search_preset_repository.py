"""Тесты репозитория пресетов (app/repositories/search_presets.py)."""
from unittest.mock import AsyncMock

import pytest

from app.repositories.search_presets import SearchPresetRepository


def _pool_with(fetch=None, fetchrow=None, execute=None):
    pool = AsyncMock()
    pool.fetch = AsyncMock(return_value=fetch or [])
    pool.fetchrow = AsyncMock(return_value=fetchrow)
    pool.execute = AsyncMock(return_value=execute or "DELETE 1")
    return pool


@pytest.mark.asyncio
async def test_list_all_returns_dicts():
    pool = _pool_with(fetch=[{"name": "p1", "value": {"collection": "products"}}])
    repo = SearchPresetRepository(pool)
    rows = await repo.list_all()
    assert rows == [{"name": "p1", "value": {"collection": "products"}}]
    pool.fetch.assert_awaited_once()


@pytest.mark.asyncio
async def test_get_returns_none_when_absent():
    repo = SearchPresetRepository(_pool_with(fetchrow=None))
    assert await repo.get("nope") is None


@pytest.mark.asyncio
async def test_upsert_passes_dict_value_and_returns_row():
    row = {"name": "p1", "value": {"collection": "products"}}
    pool = _pool_with(fetchrow=row)
    repo = SearchPresetRepository(pool)
    out = await repo.upsert("p1", {"collection": "products"}, updated_by=42)
    assert out == row
    args = pool.fetchrow.await_args.args
    # value уходит как dict (jsonb-кодек сам сериализует), не как строка
    assert args[2] == {"collection": "products"}
    assert args[3] == 42


@pytest.mark.asyncio
async def test_delete_returns_true_when_row_removed():
    repo = SearchPresetRepository(_pool_with(execute="DELETE 1"))
    assert await repo.delete("p1") is True


@pytest.mark.asyncio
async def test_delete_returns_false_when_nothing_removed():
    repo = SearchPresetRepository(_pool_with(execute="DELETE 0"))
    assert await repo.delete("p1") is False
