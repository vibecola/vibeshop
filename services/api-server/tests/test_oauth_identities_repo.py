import inspect
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.oauth_identities import OAuthIdentityRepository


@pytest.mark.asyncio
async def test_get_by_provider_found():
    row = {"id": 1, "provider": "vk", "provider_user_id": "99"}
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = OAuthIdentityRepository(pool)

    result = await repo.get_by_provider("vk", "99")

    assert result == row
    sql, *args = pool.fetchrow.await_args.args
    assert args == ["vk", "99"]
    assert "WHERE provider = $1 AND provider_user_id = $2" in sql


@pytest.mark.asyncio
async def test_upsert_conflicts_on_person_not_platform():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={"id": 7})
    repo = OAuthIdentityRepository(pool)

    result = await repo.upsert(provider="vk", provider_user_id="99")

    assert result["id"] == 7
    sql, *args = pool.fetchrow.await_args.args
    assert "ON CONFLICT (provider, provider_user_id)" in sql
    assert args == ["vk", "99"]


def test_repository_never_touches_account_platform():
    """NEC-415: платформа — у сессии. Колонки в аккаунте нет с миграции 196,
    и запрос, который её упомянет, упадёт на живой базе."""
    assert "platform" not in inspect.getsource(OAuthIdentityRepository)


@pytest.mark.asyncio
async def test_update_and_clear_tokens_address_account_by_id():
    pool = MagicMock()
    pool.execute = AsyncMock()
    repo = OAuthIdentityRepository(pool)

    await repo.update_tokens(
        7, access_token="a", refresh_token="r", id_token="ey",
        token_expires_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    await repo.clear_tokens(7)

    update_sql, *update_args = pool.execute.await_args_list[0].args
    clear_sql, *clear_args = pool.execute.await_args_list[1].args
    assert "WHERE id = $1" in update_sql and update_args[0] == 7
    assert "WHERE id = $1" in clear_sql and clear_args == [7]


@pytest.mark.asyncio
async def test_get_profile_returns_delivery_fields():
    row = {
        "id": 1, "full_name": "Иван", "phone": "+7999",
        "delivery_address": "ул. Ленина, 1",
        "delivery_latitude": 55.75, "delivery_longitude": 37.62,
    }
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=row)
    repo = OAuthIdentityRepository(pool)

    result = await repo.get_profile(1)

    sql = pool.fetchrow.await_args.args[0]
    assert "delivery_address" in sql
    assert "delivery_latitude" in sql
    assert result["delivery_address"] == "ул. Ленина, 1"
    assert result["delivery_latitude"] == 55.75
    assert result["delivery_longitude"] == 37.62


@pytest.mark.asyncio
async def test_update_profile_passes_geo_params():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={
        "id": 1, "full_name": "Иван", "phone": None,
        "delivery_address": "ул. Ленина, 1",
        "delivery_latitude": 55.75, "delivery_longitude": 37.62,
    })
    repo = OAuthIdentityRepository(pool)

    await repo.update_profile(
        1, full_name=None, phone=None,
        delivery_address="ул. Ленина, 1",
        delivery_latitude=55.75, delivery_longitude=37.62,
    )

    args = pool.fetchrow.await_args.args
    # args: [sql, oauth_account_id, full_name, phone, delivery_address, longitude, latitude]
    # longitude идёт первым в ST_MakePoint(lon, lat)
    assert args[5] == 37.62  # longitude ($5 → ST_MakePoint(lon, lat))
    assert args[6] == 55.75  # latitude ($6)


@pytest.mark.asyncio
async def test_get_local_by_email_normalizes_and_queries():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={"id": 5, "provider": "local", "email": "a@b.com"})
    repo = OAuthIdentityRepository(pool)

    row = await repo.get_local_by_email("A@B.com")

    assert row["id"] == 5
    sql = pool.fetchrow.await_args.args[0]
    assert "lower(email) = lower($1)" in sql
    assert pool.fetchrow.await_args.args[1] == "A@B.com"


@pytest.mark.asyncio
async def test_create_local_email_inserts_lowercased_email_as_identity():
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value={
        "id": 9, "provider": "local", "provider_user_id": "a@b.com",
        "email": "a@b.com",
        "full_name": None, "phone": None,
    })
    repo = OAuthIdentityRepository(pool)

    row = await repo.create_local_email("A@B.com")

    assert row["provider_user_id"] == "a@b.com"
    assert pool.fetchrow.await_args.args[1] == "A@B.com"
