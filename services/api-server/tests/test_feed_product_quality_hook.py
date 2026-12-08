"""Правка карточки пересчитывает заполненность; импорт делает это пакетно."""
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.products import ProductService


def test_every_sync_point_goes_through_one_helper():
    """Шесть мест писали asyncio.create_task(fetch_and_upsert_product) напрямую.
    Новый путь записи обновил бы документ и забыл балл, поэтому точка одна."""
    import inspect

    import app.services.products as module

    source = inspect.getsource(module)
    assert "_schedule_product_sync" in source
    # Прямых create_task с синхронизацией товара больше нет.
    assert "create_task(ts_sync.fetch_and_upsert_product" not in source


@pytest.mark.asyncio
async def test_helper_schedules_both_index_and_quality():
    service = ProductService.__new__(ProductService)
    service.product_repo = MagicMock()
    service.product_repo.pool = MagicMock()
    with patch("app.services.products.ts_sync") as ts, \
         patch("app.services.products.recompute_product_quality", MagicMock()) as quality:
        ts.schedule = MagicMock()
        ts.fetch_and_upsert_product = MagicMock()
        service._schedule_product_sync(7)
    assert ts.schedule.call_count == 2
    quality.assert_called_once_with(service.product_repo.pool, 7)


@pytest.mark.asyncio
async def test_import_finalize_recomputes_the_company_in_one_batch():
    from app.routers import internal as internal_router

    background = MagicMock()
    with patch.object(internal_router, "ProductImportService") as svc, \
         patch.object(internal_router, "ProductRepository", MagicMock()):
        svc.return_value.finalize = AsyncMock(return_value={
            "deleted_products": 0, "deleted_groups": 0, "resync_queued": True, "deleted": [],
        })
        body = MagicMock(company_id=9, all_skus=[], delete_missing=True)
        body.model_dump.return_value = {}
        await internal_router.finalize_import(body, background, pool=MagicMock(), _=None)
    scheduled = [call.args[0].__name__ for call in background.add_task.call_args_list]
    # Обёртка с логом, а не голый проход: ошибка фоновой задачи иначе уходит
    # из ASGI трейсбеком без метки, в отличие от соседних ресинков.
    assert "refresh_company_product_quality_logged" in scheduled
