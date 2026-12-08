"""Оформление заказа с промокодом БЛАГО: скидка запекается в заказ."""
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException

from app.models.orders import CustomerCheckoutCreate, OrderItemCreate, OrderType
from app.repositories.orders import OrdersRepository
from app.services.orders import OrdersService
from app.utils.blago_promo import PricedLine


def _product(promo=True) -> dict:
    return {
        "id": 1, "company_id": 7, "group_id": 5, "sku": "A1", "name": "Chair",
        "price": Decimal("5000.00"), "old_price": None, "discount_percent": None,
        "description": None, "unit": "шт", "brand": None, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None, "avatar_url": None,
        "quantity": None,
        "promo": {"id": 3, "percent": 10, "ends_at": None, "price": "4500.00", "code": "БЛАГО"} if promo else None,
    }


def _pool(rows):
    conn = AsyncMock()
    conn.fetch.return_value = rows
    conn.fetchval.side_effect = [None, 1]
    conn.fetchrow.return_value = {"id": 100, "company_order_number": 1}
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return pool, conn


async def _checkout(rows, code, quantity=Decimal("2")):
    pool, conn = _pool(rows)
    result = await OrdersRepository(pool).checkout_customer_orders(
        customer_id=7, customer_name="Ivan", checkout_idempotency_key="checkout-1",
        order_type="pickup", delivery_address=None, delivery_coordinates=None,
        phone="+79991234567", customer_comment=None,
        items=[{"product_id": 1, "quantity": quantity}], promo_code=code,
    )
    return result, conn


@pytest.mark.asyncio
async def test_checkout_with_code_bakes_promo_into_snapshot():
    result, conn = await _checkout([_product()], "БЛАГО")

    item = conn.executemany.await_args.args[1][0]
    snapshot = item[5]
    assert snapshot["promo_code"] == "БЛАГО"
    assert snapshot["promo_percent"] == 10
    assert snapshot["promo_discount_id"] == 3
    assert snapshot["price_before_promo"] == "5000.00"
    assert snapshot["price"] == "4500.00"
    assert item[3] == Decimal("4500.00")
    assert result[0]["total_amount"] == Decimal("9000.00")
    assert result[0]["promo_discount"] == Decimal("1000.00")
    assert conn.fetchrow.await_args.args[-1] == "БЛАГО"


@pytest.mark.asyncio
async def test_checkout_without_code_full_price():
    result, conn = await _checkout([_product()], None)

    item = conn.executemany.await_args.args[1][0]
    assert item[3] == Decimal("5000.00")
    assert not [k for k in item[5] if k.startswith("promo_") or k == "price_before_promo"]
    assert result[0]["promo_discount"] is None
    assert result[0]["total_amount"] == Decimal("10000.00")


@pytest.mark.asyncio
async def test_checkout_known_code_not_applicable_full_price():
    result, conn = await _checkout([_product(promo=False)], "благо")

    item = conn.executemany.await_args.args[1][0]
    assert item[3] == Decimal("5000.00")
    assert "promo_code" not in item[5]
    assert result[0]["promo_discount"] is None
    assert "БЛАГО" in conn.fetchrow.await_args.args


@pytest.mark.asyncio
async def test_checkout_unknown_code_400():
    repo = AsyncMock()
    oauth = AsyncMock()
    oauth.get_profile.return_value = {"full_name": "I", "phone": "+7999"}
    service = OrdersService(repo, AsyncMock(), oauth)
    body = CustomerCheckoutCreate(
        checkout_idempotency_key="checkout-12345", type=OrderType.PICKUP,
        items=[OrderItemCreate(product_id=1, quantity=1)], promo_code="СКИДКА",
    )

    with pytest.raises(HTTPException) as exc:
        await service.checkout_customer_orders(body, {"oauth_account_id": 7})

    assert exc.value.status_code == 400
    assert exc.value.detail == "Промокод не найден"
    assert exc.value.headers == {"X-Error-Code": "promo_not_found"}
    repo.checkout_customer_orders.assert_not_called()


def test_snapshot_no_longer_writes_company_discount_keys():
    row = _product()
    line = PricedLine(1, 7, Decimal("1"), None, Decimal("5000.00"), None, row["promo"])
    snapshot = OrdersRepository(None)._snapshot_product(row, line)

    assert not [k for k in snapshot if k.startswith("company_discount") or k == "price_before_company_discount"]


@pytest.mark.asyncio
async def test_checkout_null_price_line_succeeds():
    null_row = {**_product(promo=False), "id": 2, "price": None}
    pool, conn = _pool([_product(promo=False), null_row])
    result = await OrdersRepository(pool).checkout_customer_orders(
        customer_id=7, customer_name="Ivan", checkout_idempotency_key="checkout-1",
        order_type="pickup", delivery_address=None, delivery_coordinates=None,
        phone="+79991234567", customer_comment=None,
        items=[{"product_id": 1, "quantity": Decimal("1")}, {"product_id": 2, "quantity": Decimal("1")}],
        promo_code="БЛАГО",
    )
    rows = conn.executemany.await_args.args[1]
    assert [r[4] for r in rows] == [Decimal("5000.00"), None]
    assert result[0]["total_amount"] == Decimal("5000.00")


@pytest.mark.asyncio
async def test_checkout_stores_only_known_code():
    _, conn = await _checkout([_product(promo=False)], "СКИДКА")
    assert conn.fetchrow.await_args.args[-1] is None


@pytest.mark.asyncio
async def test_checkout_fractional_quantity_answers_whole_kopecks():
    # 1.33333 × 4500 = 5999.985 и скидка 1.33333 × 500 = 666.665: ответ 201
    # должен совпасть с тем, что прочтёт база, — до копеек, половина вверх.
    result, _ = await _checkout([_product()], "БЛАГО", quantity=Decimal("1.33333"))

    assert result[0]["total_amount"] == Decimal("5999.99")
    assert result[0]["promo_discount"] == Decimal("666.67")
