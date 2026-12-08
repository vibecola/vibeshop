"""POST /customer/cart/quote: расчёт корзины и промокод БЛАГО."""
from contextlib import asynccontextmanager
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.database import get_db_pool
from app.main import app
from app.models.cart import CartQuoteRequest
from app.models.orders import OrderItemCreate
from app.services.cart import CartService


def _promo(price):
    return {"id": 1, "percent": 10, "ends_at": None, "price": str(price)}


def _row(pid, company, price, promo_price=None, stock=None):
    return {
        "id": pid, "company_id": company, "price": Decimal(price), "quantity": stock,
        "promo": _promo(promo_price) if promo_price is not None else None,
    }


def _pool():
    conn = MagicMock()

    @asynccontextmanager
    async def acquire():
        yield conn

    pool = MagicMock()
    pool.acquire = acquire
    return pool


def _req(items, code=None):
    return CartQuoteRequest(
        items=[OrderItemCreate(product_id=p, quantity=q) for p, q in items], promo_code=code
    )


async def _quote(rows, items, code=None):
    with patch("app.services.cart.fetch_orderable_products", AsyncMock(return_value=rows)):
        return await CartService(_pool()).quote(_req(items, code))


MIXED = [_row(1, 62, "5000", "4500"), _row(2, 87, "1200")]


@pytest.mark.asyncio
async def test_two_companies_promo_only_for_one():
    r = await _quote(MIXED, [(1, 1), (2, 1)], "благо")
    assert [(p.code, p.company_ids) for p in r.available_promos] == [("БЛАГО", [62])]
    assert r.promo_applied is True
    by = {c.company_id: c for c in r.companies}
    assert by[62].promo is not None and by[62].promo.percent == 10
    assert by[87].promo is None and by[87].promo_discount == 0
    assert [c.company_id for c in r.companies] == [62, 87]


@pytest.mark.asyncio
async def test_without_code_lists_promo_but_full_prices():
    r = await _quote(MIXED, [(1, 1), (2, 1)])
    assert r.promo_applied is False
    assert all(i.price_before_promo is None for c in r.companies for i in c.items)
    assert r.available_promos and r.available_promos[0].code == "БЛАГО"
    assert all(c.promo is None for c in r.companies)


@pytest.mark.asyncio
async def test_no_eligible_items_no_available_promo():
    r = await _quote([_row(1, 62, "100"), _row(2, 87, "200")], [(1, 1), (2, 1)], "БЛАГО")
    assert r.available_promos == []
    assert r.promo_applied is False


@pytest.mark.asyncio
async def test_unavailable_products_listed():
    r = await _quote([_row(1, 62, "100")], [(1, 1), (9, 1)])
    assert r.unavailable == [9]
    assert len(r.companies) == 1


@pytest.mark.asyncio
async def test_duplicate_items_summed():
    r = await _quote([_row(1, 62, "100")], [(1, 2), (1, 3)])
    assert r.companies[0].items[0].quantity == Decimal(5)
    assert len(r.companies[0].items) == 1


@pytest.mark.asyncio
async def test_totals():
    rows = [_row(1, 62, "5000", "4500"), _row(2, 62, "1200")]
    r = await _quote(rows, [(1, 2), (2, 1)], "БЛАГО")
    c = r.companies[0]
    assert (c.subtotal, c.promo_discount, c.total) == (Decimal(11200), Decimal(1000), Decimal(10200))
    assert r.total == Decimal(10200)


def test_route_works_without_session():
    pool = _pool()
    app.dependency_overrides[get_db_pool] = lambda: pool
    try:
        with patch("app.main.connect_db", AsyncMock(return_value=pool)), \
             patch("app.main.create_redis_pool", AsyncMock(return_value=AsyncMock())), \
             patch("app.services.cart.fetch_orderable_products", AsyncMock(return_value=MIXED)), \
             TestClient(app) as c:
            body = {"items": [{"product_id": 1, "quantity": 1}, {"product_id": 2, "quantity": 1}]}
            r = c.post("/api/customer/cart/quote", json=body)
        assert r.status_code == 200, r.text
        assert r.json()["available_promos"][0]["company_ids"] == [62]
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
async def test_null_price_line_is_skipped_in_sums():
    rows = [_row(1, 62, "5000", "4500"), {**_row(2, 62, "1"), "price": None}]
    r = await _quote(rows, [(1, 1), (2, 1)], "БЛАГО")
    c = r.companies[0]
    assert [i.price for i in c.items] == [Decimal("4500"), None]
    assert c.total == Decimal("4500") and c.subtotal == Decimal("5000")


@pytest.mark.asyncio
async def test_fractional_quantity_sums_are_whole_kopecks():
    # 1.335 м² по 100.00 → 89.99: доли копейки не должны уходить клиенту.
    rows = [_row(1, 62, "100.00", "89.99"), _row(2, 62, "33.33")]
    r = await _quote(rows, [(1, Decimal("1.335")), (2, Decimal("0.5"))], "БЛАГО")
    c = r.companies[0]
    # Итог 120.13665 + 16.665 = 136.80165 → 136.80, скидка 10.01 × 1.335 =
    # 13.36335 → 13.36 — ровно как их прочтёт заказ. Сумма до скидки — их
    # сумма, а не округлённые порознь 150.165 → 150.17: иначе разошлось бы.
    assert (c.total, c.promo_discount) == (Decimal("136.80"), Decimal("13.36"))
    assert c.subtotal == c.total + c.promo_discount == Decimal("150.16")
    assert r.total == Decimal("136.80")
    for amount in (c.subtotal, c.promo_discount, c.total, r.total):
        assert amount.as_tuple().exponent == -2
