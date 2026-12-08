"""Когда пересчитывается слой фильтров (NEC-634)."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services import import_products as imp
from app.services import products as prod


@pytest.mark.asyncio
async def test_finalize_recomputes_the_company():
    repo = MagicMock()
    repo.pool = MagicMock()
    repo.delete_empty_groups = AsyncMock(return_value=0)
    service = imp.ProductImportService(repo)
    with patch.object(imp, "schedule_company") as schedule, \
         patch.object(imp, "record_user_activity", AsyncMock()):
        await service.finalize(7, ["a"], delete_missing=False)
    schedule.assert_called_once_with(repo.pool, 7)


def test_product_save_recomputes_the_product():
    service = prod.ProductService.__new__(prod.ProductService)
    service.product_repo = MagicMock()
    with patch.object(prod.ts_sync, "schedule") as ts_schedule, \
         patch.object(prod, "schedule_products") as schedule:
        service._schedule_product_sync(42)
    schedule.assert_called_once_with(service.product_repo.pool, [42])
    assert ts_schedule.call_count == 2
    for call in ts_schedule.call_args_list:
        call.args[0].close()
