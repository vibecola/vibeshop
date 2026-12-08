# tests/test_session_repository.py
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.sessions import SessionRepository


@pytest.fixture
def pool():
    p = MagicMock()
    p.fetchval = AsyncMock()
    p.fetchrow = AsyncMock()
    p.execute = AsyncMock()
    p.fetch = AsyncMock()
    return p


@pytest.mark.asyncio
async def test_create_returns_id(pool):
    pool.fetchval.return_value = 42
    repo = SessionRepository(pool)
    expires = datetime.now(UTC) + timedelta(days=30)

    result = await repo.create(1, "hash123", "127.0.0.1", "Mozilla", expires, "fam-1")

    assert result == 42
    pool.fetchval.assert_called_once()


@pytest.mark.asyncio
async def test_get_by_token_hash_found(pool):
    pool.fetchrow.return_value = {"id": 1, "user_id": 5, "is_revoked": False}
    repo = SessionRepository(pool)

    result = await repo.get_by_token_hash("hash123")

    assert result["user_id"] == 5


@pytest.mark.asyncio
async def test_get_by_token_hash_not_found(pool):
    pool.fetchrow.return_value = None
    repo = SessionRepository(pool)

    assert await repo.get_by_token_hash("missing") is None


@pytest.mark.asyncio
async def test_revoke(pool):
    repo = SessionRepository(pool)
    await repo.revoke(session_id=1)
    pool.execute.assert_called_once()


@pytest.mark.asyncio
async def test_revoke_family_touches_one_family_not_one_person(pool):
    """Отзыв ограничен цепочкой: у человека остаются другие его устройства."""
    repo = SessionRepository(pool)
    await repo.revoke_family(family_id="fam-1")

    sql, arg = pool.execute.call_args[0]
    assert "family_id = $1" in sql
    assert "user_id" not in sql
    assert arg == "fam-1"


@pytest.mark.asyncio
async def test_revoke_family_clears_rotation_stamp(pool):
    """Уцелевшая отметка ротации дала бы вору новую пару по окну снисхождения."""
    repo = SessionRepository(pool)
    await repo.revoke_family(family_id="fam-1")

    sql = pool.execute.call_args[0][0]
    assert "rotated_at = NULL" in sql


@pytest.mark.asyncio
async def test_create_stores_family_id(pool):
    """Без цепочки в строке отзывать при краже было бы нечего."""
    pool.fetchval.return_value = 7
    repo = SessionRepository(pool)
    expires = datetime.now(UTC) + timedelta(days=30)

    await repo.create(1, "hash123", "127.0.0.1", "Mozilla", expires, "fam-1")

    assert "fam-1" in pool.fetchval.call_args[0]
