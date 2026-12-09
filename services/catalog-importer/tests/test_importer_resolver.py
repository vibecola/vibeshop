from unittest.mock import AsyncMock

import pytest

from catalog_importer.services.importer_resolver import resolve_importer_slug


@pytest.mark.asyncio
async def test_requested_slug_wins() -> None:
    pool = AsyncMock()

    slug = await resolve_importer_slug(pool, company_id=1, requested=" custom ")

    assert slug == "custom"
    pool.fetchval.assert_not_awaited()


@pytest.mark.asyncio
async def test_falls_back_to_company_settings() -> None:
    pool = AsyncMock()
    pool.fetchval.return_value = "vendor-xlsx"

    slug = await resolve_importer_slug(pool, company_id=1, requested=None)

    assert slug == "vendor-xlsx"


@pytest.mark.asyncio
async def test_default_is_xlsx() -> None:
    pool = AsyncMock()
    pool.fetchval.return_value = None

    slug = await resolve_importer_slug(pool, company_id=1, requested="  ")

    assert slug == "xlsx"
