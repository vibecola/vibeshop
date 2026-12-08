from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.app_feedback import AppFeedbackRepository


def _conn():
    conn = MagicMock()
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    conn.execute = AsyncMock(return_value="INSERT 0 1")
    conn.fetchrow = AsyncMock(return_value={"id": 11, "created_at": "2026-09-05T00:00:00+00:00"})
    return conn


def _pool(conn):
    pool = MagicMock()
    cm = MagicMock()
    cm.__aenter__ = AsyncMock(return_value=conn)
    cm.__aexit__ = AsyncMock(return_value=False)
    pool.acquire = MagicMock(return_value=cm)
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetchval = AsyncMock(return_value=0)
    return pool


@pytest.mark.asyncio
async def test_create_writes_media_in_one_transaction():
    conn = _conn()
    repo = AppFeedbackRepository(_pool(conn))

    await repo.create(
        fields={"body": "ошибка", "account_id": 5},
        media=[{"url": "u1", "thumbnail_url": "t1"}, {"url": "u2"}],
    )

    conn.transaction.assert_called_once()
    assert conn.execute.await_count == 2
    # sort_order — позиция в присланном списке, а не порядок вставки «как вышло»
    assert [call.args[-1] for call in conn.execute.await_args_list] == [0, 1]


@pytest.mark.asyncio
async def test_list_without_status_has_no_where_clause():
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)

    await repo.list_feedback(status=None, limit=10, offset=0)

    sql = pool.fetch.await_args.args[0]
    assert "WHERE" not in sql
    assert pool.fetch.await_args.args[1:] == (10, 0)


@pytest.mark.asyncio
async def test_list_with_status_binds_it_as_parameter():
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)

    await repo.list_feedback(status="new", limit=10, offset=5)

    sql, *params = pool.fetch.await_args.args
    assert "WHERE status = $1" in sql
    assert params == ["new", 10, 5]


@pytest.mark.asyncio
async def test_list_skips_media_query_on_empty_page():
    """Пустая страница не должна порождать запрос `= ANY('{}')`."""
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)
    await repo.list_feedback(status=None, limit=10, offset=0)
    assert pool.fetch.await_count == 1


@pytest.mark.asyncio
async def test_set_status_clears_resolved_fields_on_return_to_new():
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)

    await repo.set_status(3, status="new", admin_id=1)

    sql = pool.fetchrow.await_args.args[0]
    assert "CASE WHEN $2::text = 'resolved' THEN NOW() END" in sql
    assert "CASE WHEN $2::text = 'resolved' THEN $3::int END" in sql


@pytest.mark.asyncio
async def test_set_status_casts_the_status_parameter():
    """Без `::text` живая база падает с AmbiguousParameterError.

    Тип параметра выводится дважды: из `status = $2` — character varying, из
    `$2 = 'resolved'` — text. Мок-пул проглотит любой SQL, поэтому проверка
    формы запроса здесь единственный сторож до самого прода.
    """
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)

    await repo.set_status(3, status="resolved", admin_id=1)

    sql = pool.fetchrow.await_args.args[0]
    assert "$2::text" in sql
    assert "SET status = $2::text" in sql


@pytest.mark.asyncio
async def test_set_status_returns_none_for_missing_row():
    pool = _pool(_conn())
    repo = AppFeedbackRepository(pool)
    assert await repo.set_status(404, status="resolved", admin_id=1) is None
