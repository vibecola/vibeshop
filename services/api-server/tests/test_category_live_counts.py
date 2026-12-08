"""Узел дерева несёт два числа: витрину и то, что её держит.

`product_count` считает опубликованные товары — это витрина, и на экране
категории она правильная. Но удаление категории держит другой набор: все живые
строки, включая снятые с публикации. Из-за этого «Постеры» показывали «0 тов.»
и отказывались удаляться.

Число в отказе сервер теперь называет сам (`test_category_name_conflict.py`),
но узнаёт о нём человек только после нажатия. Второе число в дереве говорит то
же самое заранее.

Здесь проверяется проводка: что дерево несёт оба числа и не путает их местами.
Что именно считает каждый запрос, проверяет живая база в
`test_category_integrity_integration.py`: на моках это была бы проверка мока.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.services.categories import CategoryService


def _service(published: dict[int, int], live: dict[int, int], rows: list[dict]) -> CategoryService:
    repo = MagicMock()
    repo.get_all = AsyncMock(return_value=rows)
    repo.get_product_counts = AsyncMock(return_value=published)
    repo.get_live_product_counts = AsyncMock(return_value=live)

    redis = MagicMock()
    redis.pipeline = AsyncMock(return_value=None)

    return CategoryService(repo, redis)


@pytest.mark.asyncio
async def test_tree_node_carries_both_counts():
    """Витрина и живые товары приезжают разными числами, а не одним."""
    service = _service(
        published={5: 1},
        live={5: 3},
        rows=[{"id": 5, "name": "Постеры", "parent_id": None, "sort_order": 0}],
    )

    roots, _ = await service._build_catalog_cache()

    assert roots[0]["product_count"] == 1
    assert roots[0]["live_product_count"] == 3


@pytest.mark.asyncio
async def test_node_without_products_reports_zero_in_both():
    """Пустая категория обязана остаться пустой в обоих числах.

    Подставить сюда витринное число значило бы вернуть ту же ложь наоборот.
    """
    service = _service(
        published={},
        live={},
        rows=[{"id": 9, "name": "Пустая", "parent_id": None, "sort_order": 0}],
    )

    roots, _ = await service._build_catalog_cache()

    assert roots[0]["product_count"] == 0
    assert roots[0]["live_product_count"] == 0


@pytest.mark.asyncio
async def test_children_keep_their_own_counts():
    """Числа принадлежат узлу, а не ветке: сумму считает экран."""
    service = _service(
        published={1: 0, 2: 4},
        live={1: 0, 2: 6},
        rows=[
            {"id": 1, "name": "Освещение", "parent_id": None, "sort_order": 0},
            {"id": 2, "name": "Лампочки", "parent_id": 1, "sort_order": 0},
        ],
    )

    _, categories_map = await service._build_catalog_cache()

    assert categories_map[1]["live_product_count"] == 0
    assert categories_map[2]["live_product_count"] == 6
    assert categories_map[2]["product_count"] == 4
