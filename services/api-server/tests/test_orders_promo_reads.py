"""Заказ показывает промокод БЛАГО, а менеджер докидывает товар по тем же правилам."""

from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.models.orders import OrderDetailResponse, OrderItemResponse
from app.repositories.orders import PROMO_DISCOUNT_SQL, OrdersRepository
from app.services import mail

NOW = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)


def _order_row(**extra) -> dict:
    row = {
        "id": 98, "company_order_number": 3, "customer_id": 7, "company_id": 62, "status": "new",
        "type": "pickup", "customer_name": "Иван", "delivery_address": None, "delivery_geo": None,
        "delivery_date": None, "phone": "+79990000000", "customer_comment": None, "manager_comment": None,
        "total_amount": Decimal("9000"), "callback_scheduled_at": None, "created_at": NOW, "updated_at": NOW,
        "promo_code": "БЛАГО", "promo_discount": Decimal("1000"),
    }
    row.update(extra)
    return row


def _item(snapshot: dict, **extra) -> dict:
    row = {
        "id": 1, "product_id": 10, "quantity": Decimal("2"), "unit_price": Decimal("4500"),
        "line_total": Decimal("9000"), "product_snapshot": snapshot, "created_at": NOW,
    }
    row.update(extra)
    return row


async def _detail(order: dict, items: list[dict]) -> OrderDetailResponse:
    pool = MagicMock()
    pool.fetchrow = AsyncMock(return_value=order)
    repo = OrdersRepository(pool)

    async def hydrate(o):
        o["items"] = items
        return o

    repo._hydrate_order_detail = hydrate
    result = await repo.get_customer_order_detail(order_id=98, customer_id=7)
    sql = pool.fetchrow.await_args.args[0]
    assert PROMO_DISCOUNT_SQL in sql and "o.promo_code" in sql
    return OrderDetailResponse(**result)


@pytest.mark.asyncio
async def test_order_detail_exposes_promo():
    snapshot = {
        "name": "Стул", "promo_code": "БЛАГО", "promo_percent": 10,
        "promo_discount_id": 5, "price_before_promo": "5000",
    }
    detail = await _detail(_order_row(), [_item(snapshot)])
    assert detail.promo_code == "БЛАГО"
    assert detail.promo_discount == 1000
    assert detail.items[0].price_before_promo == 5000
    assert detail.items[0].promo_code == "БЛАГО"


def test_old_snapshot_keys_read_as_price_before_promo():
    item = OrderItemResponse(**_item({
        "name": "Стул", "company_discount_id": 3, "company_discount_percent": 10,
        "price_before_company_discount": "5000",
    }))
    assert item.price_before_promo == 5000
    assert item.promo_code is None


def test_item_without_discount_has_no_promo_fields():
    item = OrderItemResponse(**_item({"name": "Стул"}))
    assert item.price_before_promo is None
    assert item.promo_code is None


# --- менеджер докидывает товар ---------------------------------------------

def _repo_for_add(order_promo_code: str | None, promo: dict | None):
    conn = AsyncMock()
    conn.fetchval.return_value = "awaiting_call"
    product = {
        "id": 10, "company_id": 5, "group_id": 110, "sku": "S", "name": "Chair",
        "price": Decimal("5000"), "old_price": None, "discount_percent": None, "description": None,
        "unit": "шт", "brand": None, "about_product": None, "equipment": None, "warranty": None,
        "extra_info": None, "quantity": None, "avatar_url": None,
        "promo": promo, "order_promo_code": order_promo_code,
    }
    inserted = {}

    async def fetchrow(sql, *args):
        if "INSERT INTO orders.order_items" in sql:
            inserted["args"] = args
            return {
                "id": 1, "product_id": 10, "quantity": args[2], "unit_price": args[3],
                "line_total": args[4], "product_snapshot": args[5], "created_at": NOW,
            }
        inserted["product_sql"] = sql
        return product

    conn.fetchrow.side_effect = fetchrow
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return OrdersRepository(pool), inserted


_PROMO = {"id": 5, "percent": 10, "price": "4500", "code": "БЛАГО"}


async def _add(repo):
    return await repo.add_company_order_item(
        order_id=100, product_id=10, quantity=Decimal("2"), company_id=5, company_user_id=9,
        editable_statuses=["awaiting_call"],
    )


@pytest.mark.asyncio
async def test_company_add_item_with_promo_order():
    repo, seen = _repo_for_add("БЛАГО", _PROMO)
    row = await _add(repo)
    assert "product_blago_promo" in seen["product_sql"]
    assert row["unit_price"] == Decimal("4500")
    assert row["line_total"] == Decimal("9000")
    snapshot = row["product_snapshot"]
    assert snapshot["promo_code"] == "БЛАГО"
    assert snapshot["promo_percent"] == 10
    assert snapshot["price_before_promo"] == "5000"


@pytest.mark.asyncio
async def test_company_add_item_without_promo_order_full_price():
    repo, _ = _repo_for_add(None, _PROMO)
    row = await _add(repo)
    assert row["unit_price"] == Decimal("5000")
    assert "price_before_promo" not in row["product_snapshot"]


@pytest.mark.asyncio
async def test_company_add_item_promo_order_but_promo_inactive_full_price():
    repo, _ = _repo_for_add("БЛАГО", None)
    row = await _add(repo)
    assert row["unit_price"] == Decimal("5000")
    assert "promo_code" not in row["product_snapshot"]


# --- письмо ------------------------------------------------------------------

@pytest.mark.asyncio
async def test_new_order_email_shows_promo_line(monkeypatch):
    sent = {}

    async def fake_send(**kw):
        sent.update(kw)

    order = {
        "id": 98, "company_order_number": 3, "type": "pickup", "customer_name": "Иван",
        "total_amount": Decimal("9000"), "created_at": NOW, "company_id": 62,
        "recipient_email": "c@example.com", "promo_code": "БЛАГО", "promo_discount": Decimal("1000"),
        "items": [{
            "name": "Стул", "sku": "S", "unit": "шт", "quantity": "2", "unit_price": "4500",
            "line_total": "9000", "price_before_promo": "5000", "promo_percent": "10",
        }],
    }
    monkeypatch.setattr(mail, "send_email", fake_send)
    await mail.send_company_new_order(order)
    discount = f"Промокод БЛАГО −10%: −{mail.money(Decimal('1000'))}"
    assert discount in sent["html"]
    assert "line-through" in sent["html"]
    assert discount in sent["text"]


# --- ответы accept / смены статуса / отмены тоже несут промокод -----------------

def _conn_pool():
    conn = AsyncMock()
    conn.fetchval.return_value = "new"
    conn.fetchrow.side_effect = lambda *a, **k: {"id": 98}
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)
    return conn, OrdersRepository(pool)


def _passthrough_hydrate(repo):
    async def hydrate(o):
        return o

    repo._hydrate_order_detail = hydrate


def _returning_sql(conn) -> str:
    sql = conn.fetchrow.await_args_list[0].args[0]
    assert "RETURNING" in sql
    return sql


@pytest.mark.asyncio
async def test_accept_returns_promo_fields():
    conn, repo = _conn_pool()
    _passthrough_hydrate(repo)
    await repo.accept_company_order(order_id=98, company_id=62, company_user_id=1)
    sql = _returning_sql(conn)
    assert PROMO_DISCOUNT_SQL in sql and "o.promo_code" in sql


@pytest.mark.asyncio
async def test_status_change_returns_promo_fields():
    conn, repo = _conn_pool()
    await repo.update_company_order_status(
        order_id=98, company_id=62, company_user_id=1, current_status="awaiting_call",
        new_status="preparing", comment=None,
    )
    sql = _returning_sql(conn)
    assert PROMO_DISCOUNT_SQL in sql and "o.promo_code" in sql


@pytest.mark.asyncio
async def test_customer_cancel_returns_promo_fields():
    conn, repo = _conn_pool()
    _passthrough_hydrate(repo)
    await repo.cancel_customer_order(order_id=98, customer_id=7)
    sql = _returning_sql(conn)
    assert PROMO_DISCOUNT_SQL in sql and "o.promo_code" in sql
