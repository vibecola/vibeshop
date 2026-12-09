from unittest.mock import AsyncMock

import pytest

from catalog_importer.services import company_settings


@pytest.mark.asyncio
async def test_get_custom_importer_slug_reads_company_settings() -> None:
    pool = AsyncMock()
    pool.fetchval.return_value = "lighttech"

    result = await company_settings.get_custom_importer_slug(pool, 42)

    assert result == "lighttech"
    pool.fetchval.assert_awaited_once()
    assert pool.fetchval.await_args.args[1] == 42


@pytest.mark.asyncio
async def test_set_custom_importer_slug_upserts_company_settings() -> None:
    pool = AsyncMock()

    await company_settings.set_custom_importer_slug(
        pool,
        company_id=42,
        importer_slug="lighttech",
    )

    pool.execute.assert_awaited_once()
    assert pool.execute.await_args.args[1:] == (42, "lighttech")


@pytest.mark.asyncio
async def test_delete_custom_importer_slug_removes_company_settings() -> None:
    pool = AsyncMock()

    await company_settings.delete_custom_importer_slug(pool, 42)

    pool.execute.assert_awaited_once()
    assert pool.execute.await_args.args[1] == 42


@pytest.mark.asyncio
async def test_list_importer_access_returns_all_company_slugs() -> None:
    pool = AsyncMock()
    pool.fetch.return_value = [
        {"importer_slug": "apphome_commerceml"},
        {"importer_slug": "lighttech"},
    ]

    result = await company_settings.list_importer_access(pool, 42)

    assert result == ["apphome_commerceml", "lighttech"]


@pytest.mark.asyncio
async def test_grant_and_revoke_importer_access_are_scoped_to_company() -> None:
    pool = AsyncMock()

    await company_settings.grant_importer_access(
        pool,
        company_id=42,
        importer_slug="apphome_commerceml",
    )
    assert pool.execute.await_args.args[1:] == (42, "apphome_commerceml")

    await company_settings.revoke_importer_access(
        pool,
        company_id=42,
        importer_slug="apphome_commerceml",
    )
    assert pool.execute.await_args.args[1:] == (42, "apphome_commerceml")
