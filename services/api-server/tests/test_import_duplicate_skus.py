"""Один артикул у нескольких товаров батча (GlitchTip #165).

Фид Tilda компании 80 прислал четыре разных плинтуса EVROWOOD с одним SKU.
`bulk_insert_import_products` вставляет батч одним `INSERT ... unnest`, и
второй такой же артикул ронял его на `products_company_sku_unique` — 500 на
весь батч, импортёр повторял его без конца, остальные товары батча не
доезжали тоже.
"""
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.repositories.products import ProductRepository
from app.services.import_products import ProductImportService


def _service():
    repo = MagicMock(spec=ProductRepository)
    conn = MagicMock()

    @asynccontextmanager
    async def _txn():
        yield

    @asynccontextmanager
    async def _acquire():
        yield conn

    conn.transaction = _txn
    repo.pool = MagicMock()
    repo.pool.acquire = _acquire
    repo.adopt_keyless_import_groups = AsyncMock()
    repo.fetch_import_groups = AsyncMock(return_value={})
    repo.upsert_import_group = AsyncMock(return_value=10)
    repo.prefetch_import_product_ids = AsyncMock(return_value={})
    repo.fetch_import_state = AsyncMock(return_value={})
    repo.resolve_attributes_bulk = AsyncMock(return_value={})
    repo.bulk_insert_import_products = AsyncMock(
        side_effect=lambda _conn, items: {it.sku: 100 + i for i, (_, it) in enumerate(items)}
    )
    repo.bulk_update_import_products = AsyncMock()
    repo.replace_product_attributes_bulk = AsyncMock()
    return ProductImportService(repo), repo


def _row(sku, name, price):
    return {"group_key": sku, "sku": sku, "name": name, "category_id": 92, "price": price}


BATCH = [
    _row("A", "Плинтус FINITURA 026", "550"),
    _row("DUP", "Плинтус EVROWOOD PN 160", "983"),
    _row("DUP", "Плинтус EVROWOOD PN 090", "813"),
    _row("B", "Плинтус FINITURA 008", "550"),
]


@pytest.mark.asyncio
async def test_conflicting_sku_is_an_error_and_the_rest_of_batch_is_written():
    service, repo = _service()

    result = await service.apply_batch(80, [dict(r) for r in BATCH])

    inserted = [it.sku for _, it in repo.bulk_insert_import_products.await_args.args[1]]
    assert inserted == ["A", "B"]
    assert result["A"]["status"] == "created"
    assert result["B"]["status"] == "created"
    assert result["DUP"]["status"] == "error"
    assert "2 разных товаров" in result["DUP"]["errors"][0]


@pytest.mark.asyncio
async def test_validate_reports_the_same_conflict():
    service, _ = _service()

    result = await service.validate_batch(80, [dict(r) for r in BATCH])

    assert result["DUP"]["status"] == "error"
    assert result["A"]["status"] == "ok"


@pytest.mark.asyncio
async def test_exact_repeat_of_one_row_is_written_once():
    service, repo = _service()
    row = _row("A", "Плинтус FINITURA 026", "550")

    result = await service.apply_batch(80, [dict(row), dict(row)])

    inserted = [it.sku for _, it in repo.bulk_insert_import_products.await_args.args[1]]
    assert inserted == ["A"]
    assert result["A"]["status"] == "created"
