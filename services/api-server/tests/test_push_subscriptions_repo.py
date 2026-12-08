"""SQL репозитория подписок на уведомления о заказах (NEC-456)."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.push_subscriptions import PushSubscriptionRepository


@pytest.fixture
def pool():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=None)
    pool.fetch = AsyncMock(return_value=[])
    pool.fetchval = AsyncMock(return_value=None)
    pool.execute = AsyncMock(return_value="UPDATE 1")
    return pool


async def _upsert(repo: PushSubscriptionRepository, **overrides):
    kwargs = {
        "user_id": 7,
        "endpoint": "https://push.example/1",
        "p256dh": "p",
        "auth": "a",
        "user_agent": "UA",
        "device_model": None,
        "platform_version": None,
        "is_touch": False,
        "limit": 20,
    }
    kwargs.update(overrides)
    return await repo.upsert(**kwargs)


@pytest.mark.asyncio
async def test_upsert_keys_on_browser_and_login(pool):
    pool.fetchrow.return_value = {"id": 1}
    row = await _upsert(PushSubscriptionRepository(pool))

    sql, *args = pool.fetchrow.await_args.args
    assert "ON CONFLICT (endpoint, user_id) DO UPDATE" in sql
    # Повторная подписка обновляет ключи, но не переносит строку на другой логин.
    assert "user_id = EXCLUDED" not in sql
    assert args == [7, "https://push.example/1", "p", "a", "UA", None, None, False, 20]
    assert row == {"id": 1}


@pytest.mark.asyncio
async def test_upsert_limit_does_not_block_resubscribing_known_device(pool):
    result = await _upsert(PushSubscriptionRepository(pool))

    sql = pool.fetchrow.await_args.args[0]
    assert "WHERE user_id = $1 AND endpoint = $2" in sql
    assert "< $9" in sql
    assert result is None


@pytest.mark.asyncio
async def test_list_for_user_filters_by_login(pool):
    pool.fetch.return_value = [{"id": 1}]
    rows = await PushSubscriptionRepository(pool).list_for_user(7)

    sql, *args = pool.fetch.await_args.args
    assert "WHERE user_id = $1" in sql
    assert args == [7]
    assert rows == [{"id": 1}]


@pytest.mark.asyncio
async def test_get_for_user_checks_owner(pool):
    await PushSubscriptionRepository(pool).get_for_user(7, 3)

    sql, *args = pool.fetchrow.await_args.args
    assert "WHERE id = $1 AND user_id = $2" in sql
    assert args == [3, 7]


@pytest.mark.asyncio
async def test_delete_for_user_reports_whether_row_was_own(pool):
    repo = PushSubscriptionRepository(pool)

    pool.fetchval.return_value = 3
    assert await repo.delete_for_user(7, 3) is True
    sql, *args = pool.fetchval.await_args.args
    assert "WHERE id = $1 AND user_id = $2" in sql
    assert args == [3, 7]

    pool.fetchval.return_value = None
    assert await repo.delete_for_user(7, 4) is False


@pytest.mark.asyncio
async def test_delete_and_mark_success(pool):
    repo = PushSubscriptionRepository(pool)

    await repo.delete(5)
    assert pool.execute.await_args.args == ("DELETE FROM mydb.push_subscriptions WHERE id = $1", 5)

    await repo.mark_success(5)
    sql, subscription_id = pool.execute.await_args.args
    assert "SET last_success_at = now()" in sql
    assert subscription_id == 5
