from unittest.mock import AsyncMock

import pytest

from app.redis import SafeRedis


@pytest.mark.asyncio
async def test_getdel_returns_value_and_delegates():
    client = AsyncMock()
    client.getdel = AsyncMock(return_value="v")
    r = SafeRedis(client)

    result = await r.getdel("k")

    assert result == "v"
    client.getdel.assert_awaited_once_with("k")


@pytest.mark.asyncio
async def test_getdel_swallows_redis_error():
    from redis.exceptions import RedisError

    client = AsyncMock()
    client.getdel = AsyncMock(side_effect=RedisError("boom"))
    r = SafeRedis(client)

    assert await r.getdel("k") is None
