"""Сервис решений по значениям характеристик (NEC-591): что он делает вокруг репозитория.

Само применение решения проверено вживую в `test_attribute_mappings_integration.py`.
Здесь — то, что добавляет сервис: транзакция, ошибки как HTTP-ответы, пересинк
затронутых товаров по компаниям и сброс кэша фильтров.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.attribute_normalization import Decision
from app.services import attribute_normalization as svc_module
from app.services.attribute_normalization import AttributeNormalizationService

pytestmark = pytest.mark.asyncio


def _pool(conn):
    """Пул, чей acquire() и conn.transaction() — асинхронные контекст-менеджеры."""
    acquire = MagicMock()
    acquire.__aenter__ = AsyncMock(return_value=conn)
    acquire.__aexit__ = AsyncMock(return_value=False)
    tx = MagicMock()
    tx.__aenter__ = AsyncMock(return_value=None)
    tx.__aexit__ = AsyncMock(return_value=False)
    conn.transaction = MagicMock(return_value=tx)
    pool = MagicMock()
    pool.acquire = MagicMock(return_value=acquire)
    return pool


async def test_map_reindexes_touched_products_per_company_and_drops_filter_cache():
    conn = MagicMock()
    service = AttributeNormalizationService(_pool(conn), redis=MagicMock())
    with patch.object(svc_module.AttributeMappingRepository, "decide",
                      AsyncMock(return_value=[(7, 101), (7, 102), (9, 201)])) as decide, \
         patch.object(svc_module, "reindex_company_product_ids", AsyncMock()) as reindex, \
         patch.object(svc_module, "invalidate_all_filter_cache", AsyncMock()) as drop_cache:
        result = await service.decide(Decision(value_id=5, action="map", canonical_value_ids=[1]), "ai")
        await svc_module.drain_background()

    assert result == {"products": 3}
    decide.assert_awaited_once_with(conn, 5, "map", [1], "ai")
    calls = sorted((c.args[1], c.args[2]) for c in reindex.await_args_list)
    assert calls == [(7, [101, 102]), (9, [201])]
    drop_cache.assert_awaited_once()


@pytest.mark.parametrize(("error", "status"), [(ValueError("Значение не из канона"), 400), (LookupError("нет"), 404)])
async def test_errors_become_http(error, status):
    service = AttributeNormalizationService(_pool(MagicMock()), redis=MagicMock())
    with patch.object(svc_module.AttributeMappingRepository, "decide", AsyncMock(side_effect=error)):
        with pytest.raises(HTTPException) as exc:
            await service.decide(Decision(value_id=5, action="map", canonical_value_ids=[1]), "human")
    assert exc.value.status_code == status


async def test_canonize_marks_value_and_touches_no_products():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=5)
    service = AttributeNormalizationService(_pool(conn), redis=MagicMock())
    with patch.object(svc_module.AttributeMappingRepository, "decide", AsyncMock()) as decide, \
         patch.object(svc_module, "invalidate_all_filter_cache", AsyncMock()):
        assert await service.decide(Decision(value_id=5, action="canonize"), "human") == {"products": 0}
    decide.assert_not_awaited()
    assert "is_canonical = true" in conn.fetchval.await_args.args[0]


async def test_canonize_unknown_value_is_404():
    conn = MagicMock()
    conn.fetchval = AsyncMock(return_value=None)
    service = AttributeNormalizationService(_pool(conn), redis=MagicMock())
    with pytest.raises(HTTPException) as exc:
        await service.decide(Decision(value_id=5, action="canonize"), "human")
    assert exc.value.status_code == 404
