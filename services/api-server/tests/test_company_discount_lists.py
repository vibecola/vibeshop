"""Избранное, товары проекта и статьи показывают полную цену: скидка компании только в корзине (БЛАГО)."""

import inspect
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.favorites import FavoriteProductItem
from app.models.projects import ProjectProductItem
from app.repositories.articles import ArticleRepository
from app.repositories.favorites import FavoritesRepository
from app.repositories.projects import ProjectRepository


def _pool(rows: list[dict]) -> MagicMock:
    pool = MagicMock()
    pool.fetch = AsyncMock(return_value=rows)
    return pool


@pytest.mark.asyncio
async def test_project_products_show_the_full_price():
    pool = _pool([{
        "id": 1, "name": "Диван", "sku": None, "price": Decimal("5000.00"), "old_price": None,
        "discount_percent": None, "unit": "шт", "thumbnail_url": None,
    }])

    rows = await ProjectRepository(pool)._get_products(9)

    assert "company_discount" not in pool.fetch.await_args.args[0]
    item = ProjectProductItem(**rows[0])
    assert item.price == 5000.0
    assert item.price_before_company_discount is None
    assert item.company_discount_percent is None
    assert item.company_discount_ends_at is None


@pytest.mark.asyncio
async def test_article_product_brief_shows_the_full_price():
    pool = _pool([{
        "id": 1, "name": "Диван", "price": Decimal("5000.00"), "company_name": "Магазин",
        "photo": "",
    }])

    briefs = await ArticleRepository(pool).get_product_briefs([1])

    assert "company_discount" not in pool.fetch.await_args.args[0]
    assert briefs[1]["price"] == Decimal("5000.00")
    assert briefs[1]["company_discount_percent"] is None


def test_favorite_item_accepts_discount_fields():
    item = FavoriteProductItem(
        id=1, name="Диван", price=Decimal("4500.00"), product_group_id=5,
        added_at=datetime(2026, 10, 1, tzinfo=UTC),
        price_before_company_discount=Decimal("5000.00"),
        company_discount_percent=10,
        company_discount_ends_at=datetime.fromtimestamp(1792530000, UTC),
    )
    assert item.company_discount_percent == 10
    assert item.price_before_company_discount == Decimal("5000.00")


def test_favorites_query_does_not_select_the_discount():
    source = inspect.getsource(FavoritesRepository)
    assert "COMPANY_DISCOUNT_SQL" not in source
    assert "apply_company_discount" in source
