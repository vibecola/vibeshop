import inspect
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.oauth_sessions import _SESSION_COLUMNS, OAuthSessionRepository


@pytest.mark.asyncio
async def test_create_oauth_session_returns_id():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=42)
    repo = OAuthSessionRepository(pool)

    result = await repo.create(
        oauth_account_id=5,
        refresh_token_hash="hash",
        device_id="dev-1",
        platform="ios",
        ip="1.2.3.4",
        user_agent="ua",
        expires_at=datetime(2026, 1, 1, tzinfo=UTC),
    )

    assert result == 42
    assert pool.fetchval.await_args.args[-1] is None


@pytest.mark.asyncio
async def test_create_stores_provider_tokens_and_marks_them_own():
    """Новый код пишет FALSE явно: по умолчанию в колонке TRUE — для сессий,
    заведённых старым кодом (миграция 171)."""
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=42)
    repo = OAuthSessionRepository(pool)
    expires = datetime(2026, 1, 2, tzinfo=UTC)

    await repo.create(
        oauth_account_id=5,
        refresh_token_hash="hash",
        device_id="dev-1",
        platform="android",
        ip=None,
        user_agent=None,
        expires_at=datetime(2026, 1, 1, tzinfo=UTC),
        access_token="a",
        refresh_token="r",
        id_token="ey",
        token_expires_at=expires,
        notification_login_generation=17,
    )

    sql, *args = pool.fetchval.await_args.args
    assert "tokens_on_account" in sql
    assert "notification_login_generation" in sql
    assert "$11, FALSE, $12)" in sql
    assert args[-5:] == ["a", "r", "ey", expires, 17]


@pytest.mark.parametrize("method", ["get_by_token_hash", "consume_active_by_token_hash", "get_active_for_account"])
def test_session_reads_return_provider_tokens(method):
    src = inspect.getsource(getattr(OAuthSessionRepository, method))
    assert "_SESSION_COLUMNS" in src
    for column in ("access_token", "refresh_token", "id_token", "token_expires_at", "tokens_on_account"):
        assert column in _SESSION_COLUMNS


@pytest.mark.asyncio
async def test_list_active_provider_tokens_includes_sessions_reading_account():
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=[])
    repo = OAuthSessionRepository(pool)

    await repo.list_active_provider_tokens(5)

    sql, account_id = pool.fetch.await_args.args
    assert account_id == 5
    assert "is_revoked = FALSE" in sql
    assert "tokens_on_account OR access_token IS NOT NULL" in sql


@pytest.mark.asyncio
async def test_get_by_token_hash_found():
    row = {"id": 1, "oauth_account_id": 5}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = OAuthSessionRepository(pool)

    result = await repo.get_by_token_hash("hash")

    assert result == row
    args = pool.fetchrow.await_args.args
    assert args[1] == "hash"


@pytest.mark.asyncio
async def test_get_active_for_account_filters_by_owner_hash_and_active_state():
    row = {"id": 1, "oauth_account_id": 5, "refresh_token_hash": "hash"}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = OAuthSessionRepository(pool)

    result = await repo.get_active_for_account(oauth_account_id=5, refresh_token_hash="hash")

    assert result == row
    query, oauth_account_id, refresh_token_hash = pool.fetchrow.await_args.args
    assert oauth_account_id == 5
    assert refresh_token_hash == "hash"
    assert "is_revoked = FALSE" in query
    assert "expires_at >= NOW()" in query


@pytest.mark.asyncio
async def test_has_active_sessions_checks_non_revoked_and_not_expired():
    pool = MagicMock()
    pool.fetchval = AsyncMock(return_value=1)
    repo = OAuthSessionRepository(pool)

    result = await repo.has_active_sessions(5, exclude_session_id=9)

    assert result is True
    args = pool.fetchval.await_args.args
    assert args[1] == 5
    assert args[2] == 9
