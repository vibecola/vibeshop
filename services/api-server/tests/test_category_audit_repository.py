from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.categories import CategoryRepository


@pytest.mark.asyncio
async def test_log_audit_inserts_row_on_conn():
    conn = MagicMock()
    conn.execute = AsyncMock()
    repo = CategoryRepository(MagicMock())

    await repo._log_audit(
        conn, action="merge", category_id=3, category_name="Краски",
        actor="ai", details={"target_id": 7},
    )

    conn.execute.assert_awaited_once()
    sql = conn.execute.await_args.args[0]
    assert "category_audit_log" in sql
    # action должен пробрасываться как параметр
    assert "merge" in conn.execute.await_args.args


@pytest.mark.asyncio
async def test_list_audit_applies_actor_filter():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    repo = CategoryRepository(pool)

    await repo.list_audit(actor="ai", category_id=None, limit=50)

    pool.fetch.assert_awaited_once()
    args = pool.fetch.await_args.args
    assert "ai" in args
