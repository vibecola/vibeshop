"""Карточка товара и лента показывают полную цену: скидка компании только в корзине (БЛАГО)."""

import inspect
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from app.models.products import ProductResponse
from app.repositories import feed_products
from app.repositories.products import ProductRepository
from app.services.products_card import build_product_card


def _product(**overrides) -> dict:
    row = {
        "id": 1,
        "group_id": 5,
        "company_id": 7,
        "category_id": 12,
        "name": "Диван",
        "price": Decimal("5000.00"),
        "old_price": None,
        "discount_percent": None,
        "is_published": True,
        "created_at": datetime(2026, 10, 1, tzinfo=UTC),
    }
    row.update(overrides)
    return row


def _card(**overrides) -> ProductResponse:
    card = build_product_card(
        _product(**overrides), images=[], attributes=[], variants=[], company_full=False
    )
    return ProductResponse(**card)


def test_own_sale_fields_are_untouched():
    card = _card(price=Decimal("8000.00"), old_price=Decimal("10000.00"), discount_percent=20)

    assert card.price == Decimal("8000.00")
    assert card.old_price == Decimal("10000.00")
    assert card.discount_percent == 20


def test_card_without_discount_answers_nulls():
    card = _card()

    assert card.price == Decimal("5000.00")
    assert card.price_before_company_discount is None
    assert card.company_discount_percent is None
    assert card.company_discount_ends_at is None


def test_no_read_path_selects_the_discount_column():
    assert "COMPANY_DISCOUNT_SQL" not in inspect.getsource(ProductRepository.get_by_id)
    assert "company_discount" not in feed_products._CARDS_PRODUCTS_SQL


def _service_with_product(row: dict):
    from unittest.mock import AsyncMock, MagicMock

    from app.services.products import ProductService

    service = ProductService.__new__(ProductService)
    service.product_repo = MagicMock()
    service.product_repo.get_by_id = AsyncMock(return_value=row)
    service.product_repo.get_images = AsyncMock(return_value=[])
    service.product_repo.get_attributes = AsyncMock(return_value=[])
    service.product_repo.get_siblings = AsyncMock(return_value=[])
    return service


@pytest.mark.asyncio
async def test_public_and_manage_cards_both_carry_the_price_the_company_set():
    service = _service_with_product(_product(company_is_verified=True, company_user_deleted_at=None))

    public = await service.get_product_by_id(1, public_only=True)
    manage = await service.get_product_by_id(1, active_variants_only=False)

    assert public["price"] == Decimal("5000.00")
    assert manage["price"] == Decimal("5000.00")
