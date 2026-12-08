from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from asyncpg import UniqueViolationError

from app.repositories.orders import OrdersRepository


def _product(product_id: int, company_id: int, price: str = "100.00") -> dict:
    return {
        "id": product_id,
        "company_id": company_id,
        "group_id": product_id + 100,
        "sku": f"SKU-{product_id}",
        "name": f"Product {product_id}",
        "price": Decimal(price),
        "old_price": None,
        "discount_percent": None,
        "description": "Description",
        "unit": "pcs",
        "brand": "Brand",
        "about_product": None,
        "equipment": None,
        "warranty": None,
        "extra_info": None,
        "avatar_url": f"/static/products/{product_id}.jpg",
        "quantity": Decimal("10"),
    }


@pytest.mark.asyncio
async def test_checkout_splits_items_by_company_and_writes_history():
    conn = AsyncMock()
    conn.fetch.return_value = [
        _product(10, 5, "100.00"),
        _product(11, 5, "20.00"),
        _product(12, 6, "300.00"),
    ]
    # fetchval: проверка идемпотентности, затем счётчик номера по каждой компании.
    conn.fetchval.side_effect = [None, 1, 1]
    conn.fetchrow.side_effect = [
        {"id": 100, "company_order_number": 1},
        {"id": 101, "company_order_number": 1},
    ]
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    result = await repo.checkout_customer_orders(
        customer_id=7,
        customer_name="Ivan Petrov",
        checkout_idempotency_key="checkout-1",
        order_type="pickup",
        delivery_address=None,
        delivery_coordinates=None,
        phone="+79991234567",
        customer_comment="call me",
        items=[
            {"product_id": 10, "quantity": Decimal("3")},
            {"product_id": 11, "quantity": Decimal("1")},
            {"product_id": 12, "quantity": Decimal("1")},
        ],
    )

    assert [item["order_id"] for item in result] == [100, 101]
    # Нумерация у каждой компании своя: первый заказ обеих — №1.
    assert [item["company_order_number"] for item in result] == [1, 1]
    assert [item["company_id"] for item in result] == [5, 6]
    assert [item["items_count"] for item in result] == [2, 1]
    assert conn.fetchrow.await_count == 2
    assert conn.executemany.await_count == 2
    # 2 INSERT INTO order_status_history (остатки заказами не списываются)
    assert conn.execute.await_count == 2
    counter_sql = conn.fetchval.await_args_list[1].args[0]
    assert "orders.company_order_counters" in counter_sql
    assert "last_number = company_order_counters.last_number + 1" in counter_sql
    insert_sql = conn.fetchrow.await_args_list[0].args[0]
    assert "company_order_number" in insert_sql
    assert "customer_name" in insert_sql
    assert "checkout_idempotency_key" in insert_sql
    assert "delivery_geo" in insert_sql
    assert "ST_MakePoint" in insert_sql
    product_sql = conn.fetch.await_args.args[0]
    assert "JOIN mydb.productgroup" in product_sql
    assert "JOIN mydb.companies" in product_sql
    assert "FROM mydb.product_images" in product_sql
    assert "COALESCE(pi.thumbnail_url, pi.image_url)" in product_sql
    assert "pg.deleted_at IS NULL" in product_sql
    assert "pg.category_id IS NOT NULL" in product_sql
    assert "c.is_published = TRUE" in product_sql
    first_order_items = conn.executemany.await_args_list[0].args[1]
    first_snapshot = first_order_items[0][5]
    assert first_snapshot["avatar_url"] == "/static/products/10.jpg"


@pytest.mark.asyncio
async def test_checkout_writes_delivery_geo_from_coordinates():
    conn = AsyncMock()
    conn.fetch.return_value = [_product(10, 5, "100.00")]
    conn.fetchval.side_effect = [None, 1]
    conn.fetchrow.return_value = {"id": 100, "company_order_number": 1}
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    await repo.checkout_customer_orders(
        customer_id=7,
        customer_name="Ivan Petrov",
        checkout_idempotency_key="checkout-1",
        order_type="delivery",
        delivery_address="Samara, Lenina 1",
        delivery_coordinates=(49.9515564, 53.0804758),
        phone="+79991234567",
        customer_comment=None,
        items=[{"product_id": 10, "quantity": Decimal("1")}],
    )

    args = conn.fetchrow.await_args.args
    assert "ST_SetSRID(" in args[0]
    assert "ST_MakePoint" in args[0]
    assert args[7] == 49.9515564
    assert args[8] == 53.0804758


@pytest.mark.asyncio
async def test_checkout_raises_when_product_is_unavailable():
    conn = AsyncMock()
    conn.fetch.return_value = [_product(10, 5)]
    conn.fetchval.return_value = None
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)

    with pytest.raises(ValueError):
        await repo.checkout_customer_orders(
            customer_id=7,
            customer_name=None,
            checkout_idempotency_key="checkout-1",
            order_type="pickup",
            delivery_address=None,
            delivery_coordinates=None,
            phone="+79991234567",
            customer_comment=None,
            items=[
                {"product_id": 10, "quantity": Decimal("1")},
                {"product_id": 99, "quantity": Decimal("1")},
            ],
        )


@pytest.mark.asyncio
async def test_checkout_rejects_product_without_category_like_unpublished():
    """Товар несопоставленной папки отсекается тем же запросом, что и неопубликованный:
    строки нет в выборке → «Товары недоступны для заказа», заказ не пишется."""
    conn = AsyncMock()
    conn.fetch.return_value = []  # БД отфильтровала товар по pg.category_id IS NOT NULL
    conn.fetchval.return_value = None
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    with pytest.raises(ValueError, match="недоступны для заказа"):
        await OrdersRepository(pool).checkout_customer_orders(
            customer_id=7,
            customer_name=None,
            checkout_idempotency_key="checkout-no-category",
            order_type="pickup",
            delivery_address=None,
            delivery_coordinates=None,
            phone="+79991234567",
            customer_comment=None,
            items=[{"product_id": 10, "quantity": Decimal("1")}],
        )

    product_sql = conn.fetch.await_args.args[0]
    assert "pg.category_id IS NOT NULL" in product_sql
    conn.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_checkout_raises_when_stock_is_insufficient():
    conn = AsyncMock()
    product = _product(10, 5)
    product["quantity"] = Decimal("1")
    conn.fetch.return_value = [product]
    conn.fetchval.return_value = None
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)

    with pytest.raises(ValueError):
        await repo.checkout_customer_orders(
            customer_id=7,
            customer_name=None,
            checkout_idempotency_key="checkout-1",
            order_type="pickup",
            delivery_address=None,
            delivery_coordinates=None,
            phone="+79991234567",
            customer_comment=None,
            items=[{"product_id": 10, "quantity": Decimal("2")}],
        )


@pytest.mark.asyncio
async def test_checkout_raises_when_idempotency_key_was_used():
    conn = AsyncMock()
    conn.fetchval.return_value = 100
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)

    with pytest.raises(ValueError, match="идемпотентности"):
        await repo.checkout_customer_orders(
            customer_id=7,
            customer_name=None,
            checkout_idempotency_key="checkout-1",
            order_type="pickup",
            delivery_address=None,
            delivery_coordinates=None,
            phone="+79991234567",
            customer_comment=None,
            items=[{"product_id": 10, "quantity": Decimal("1")}],
        )

    conn.fetch.assert_not_awaited()
    conn.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_checkout_maps_unique_violation_to_idempotency_error():
    conn = AsyncMock()
    conn.fetch.return_value = [_product(10, 5, "100.00")]
    conn.fetchval.return_value = None
    conn.fetchrow.side_effect = UniqueViolationError("duplicate key")
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)

    with patch.object(
        UniqueViolationError,
        "constraint_name",
        "idx_orders_customer_checkout_company_idempotency_key",
    ):
        with pytest.raises(ValueError, match="идемпотентности"):
            await repo.checkout_customer_orders(
                customer_id=7,
                customer_name=None,
                checkout_idempotency_key="checkout-1",
                order_type="pickup",
                delivery_address=None,
                delivery_coordinates=None,
                phone="+79991234567",
                customer_comment=None,
                items=[{"product_id": 10, "quantity": Decimal("1")}],
            )


@pytest.mark.asyncio
async def test_update_status_uses_optimistic_lock_and_comment():
    now = datetime.now(UTC)
    order_row = {
        "id": 100,
        "customer_id": 7,
        "company_id": 5,
        "status": "in_delivery",
        "type": "pickup",
        "customer_name": "Ivan Petrov",
        "delivery_address": None,
        "delivery_geo": None,
        "delivery_date": None,
        "phone": "+79991234567",
        "customer_comment": None,
        "manager_comment": "client will call Friday",
        "total_amount": Decimal("100.00"),
        "created_at": now,
        "updated_at": now,
    }
    history_row = {
        "id": 1,
        "order_id": 100,
        "from_status": "awaiting_call",
        "to_status": "in_delivery",
        "changed_by_role": "company",
        "changed_by_company_user_id": 9,
        "changed_by_customer_id": None,
        "comment": "client will call Friday",
        "created_at": now,
    }
    conn = AsyncMock()
    conn.fetchrow.side_effect = [order_row, history_row]
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    result = await repo.update_company_order_status(
        order_id=100,
        company_id=5,
        company_user_id=9,
        current_status="awaiting_call",
        new_status="in_delivery",
        comment="client will call Friday",
    )

    assert result["order"]["status"] == "in_delivery"
    assert result["history_entry"]["from_status"] == "awaiting_call"
    update_sql = conn.fetchrow.await_args_list[0].args[0]
    assert "status = $4" in update_sql
    assert "company_id = $2" in update_sql
    assert "status = $3" in update_sql
    assert "manager_comment = COALESCE($5, manager_comment)" in update_sql


@pytest.mark.asyncio
async def test_create_company_order_call_updates_status_for_confirmed_call():
    now = datetime.now(UTC)
    conn = AsyncMock()
    conn.fetchval.return_value = "awaiting_call"
    conn.fetchrow.return_value = {
        "id": 1,
        "order_id": 100,
        "company_user_id": 9,
        "called_at": now,
        "result": "confirmed",
        "callback_at": None,
        "note": None,
        "created_at": now,
    }
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    row = await repo.create_company_order_call(
        order_id=100,
        company_id=5,
        company_user_id=9,
        result="confirmed",
        callback_at=None,
        note=None,
        new_status="preparing",
        allowed_current_statuses=["awaiting_call", "callback_scheduled"],
    )

    assert row["result"] == "confirmed"
    # 3 execute: сброс callback_scheduled_at, смена статуса, запись в историю
    assert conn.execute.await_count == 3
    select_sql = conn.fetchval.await_args.args[0]
    assert "FOR UPDATE" in select_sql
    insert_sql = conn.fetchrow.await_args.args[0]
    assert "company_user_id" in insert_sql
    assert "callback_scheduled_at = NULL" in conn.execute.await_args_list[0].args[0]
    assert "UPDATE orders.orders" in conn.execute.await_args_list[1].args[0]
    assert "status = $3" in conn.execute.await_args_list[1].args[0]
    assert "INSERT INTO orders.order_status_history" in conn.execute.await_args_list[2].args[0]


@pytest.mark.asyncio
async def test_create_company_order_call_keeps_status_for_callback_requested():
    callback_at = datetime.now(UTC)
    conn = AsyncMock()
    conn.fetchval.return_value = "awaiting_call"
    conn.fetchrow.return_value = {
        "id": 1,
        "order_id": 100,
        "company_user_id": 9,
        "called_at": callback_at,
        "result": "callback_requested",
        "callback_at": callback_at,
        "note": None,
        "created_at": callback_at,
    }
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    row = await repo.create_company_order_call(
        order_id=100,
        company_id=5,
        company_user_id=9,
        result="callback_requested",
        callback_at=callback_at,
        note=None,
        new_status=None,
        allowed_current_statuses=None,
    )

    assert row["result"] == "callback_requested"
    # Статус не меняется, но время перезвона сохраняется в заказе
    conn.execute.assert_awaited_once()
    assert "callback_scheduled_at = $1" in conn.execute.await_args.args[0]


@pytest.mark.asyncio
async def test_create_company_order_call_updates_status_for_needs_clarification():
    now = datetime.now(UTC)
    conn = AsyncMock()
    conn.fetchval.return_value = "awaiting_call"
    conn.fetchrow.return_value = {
        "id": 1,
        "order_id": 100,
        "company_user_id": 9,
        "called_at": now,
        "result": "needs_clarification",
        "callback_at": None,
        "note": "need dimensions",
        "created_at": now,
    }
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    row = await repo.create_company_order_call(
        order_id=100,
        company_id=5,
        company_user_id=9,
        result="needs_clarification",
        callback_at=None,
        note="need dimensions",
        new_status="clarifying",
        allowed_current_statuses=["awaiting_call"],
    )

    assert row["company_user_id"] == 9
    assert conn.execute.await_count == 2
    assert conn.execute.await_args_list[0].args[4] == "clarifying"


@pytest.mark.asyncio
async def test_create_company_order_call_rejects_invalid_transition_after_lock():
    now = datetime.now(UTC)
    conn = AsyncMock()
    conn.fetchval.return_value = "completed"
    conn.fetchrow.return_value = {
        "id": 1,
        "order_id": 100,
        "company_user_id": 9,
        "called_at": now,
        "result": "confirmed",
        "callback_at": None,
        "note": None,
        "created_at": now,
    }
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock()
    conn.transaction.return_value.__aexit__.return_value = False

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock()
    pool.acquire.return_value.__aexit__.return_value = False

    repo = OrdersRepository(pool)
    with pytest.raises(ValueError):
        await repo.create_company_order_call(
            order_id=100,
            company_id=5,
            company_user_id=9,
            result="confirmed",
            callback_at=None,
            note=None,
            new_status="preparing",
            allowed_current_statuses=["awaiting_call", "callback_scheduled"],
        )

    conn.fetchrow.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancel_customer_order_blocked_from_confirmed():
    """cancel_customer_order не разрешает отмену из confirmed — только new/awaiting_call."""
    conn = AsyncMock()
    conn.fetchval.return_value = None  # WHERE status IN ('new', 'awaiting_call') вернул NULL
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    repo = OrdersRepository(pool)
    result = await repo.cancel_customer_order(order_id=100, customer_id=7)

    assert result is None  # не нашли подходящую строку — отмена не прошла


@pytest.mark.asyncio
async def test_create_call_raises_on_completed_status():
    conn = AsyncMock()
    conn.fetchval.return_value = "completed"
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)

    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    repo = OrdersRepository(pool)
    with pytest.raises(ValueError, match="Заказ завершён"):
        await repo.create_company_order_call(
            order_id=100, company_id=5, company_user_id=9,
            result="no_answer", callback_at=None, note=None,
            new_status=None, allowed_current_statuses=None,
        )


@pytest.mark.asyncio
async def test_add_order_item_logs_item_change():
    """add_company_order_item should insert a record into order_item_changes."""
    conn = AsyncMock()
    conn.fetchval.return_value = "awaiting_call"  # _lock_order_for_edit
    product_row = {
        "id": 10, "company_id": 5, "group_id": 110, "sku": "SKU-10",
        "name": "Chair", "price": Decimal("500.00"), "old_price": None,
        "discount_percent": None, "description": None, "unit": "pcs",
        "brand": None, "about_product": None, "equipment": None,
        "warranty": None, "extra_info": None, "quantity": Decimal("10"),
        "avatar_url": None, "promo": None, "order_promo_code": None,
    }
    conn.fetchrow.side_effect = [
        product_row,  # product lookup
        {  # INSERT order_items RETURNING
            "id": 1, "product_id": 10, "quantity": Decimal("2"),
            "unit_price": Decimal("500.00"), "line_total": Decimal("1000.00"),
            "product_snapshot": {"name": "Chair"}, "created_at": datetime.now(UTC),
        },
    ]
    conn.transaction = MagicMock()
    conn.transaction.return_value.__aenter__ = AsyncMock()
    conn.transaction.return_value.__aexit__ = AsyncMock(return_value=False)
    pool = MagicMock()
    pool.acquire.return_value.__aenter__ = AsyncMock(return_value=conn)
    pool.acquire.return_value.__aexit__ = AsyncMock(return_value=False)

    repo = OrdersRepository(pool)
    await repo.add_company_order_item(
        order_id=100, product_id=10, quantity=Decimal("2"),
        company_id=5, company_user_id=9,
        editable_statuses=["awaiting_call"],
        comment="добавили по просьбе клиента",
    )

    # Verify INSERT into order_item_changes was called
    execute_calls = [str(call) for call in conn.execute.await_args_list]
    assert any("order_item_changes" in c for c in execute_calls)


@pytest.mark.asyncio
async def test_cancel_company_active_orders_cancels_only_unfinished_and_logs_company():
    pool = MagicMock()
    pool.execute = AsyncMock(return_value="INSERT 0 6")
    repo = OrdersRepository(pool)

    assert await repo.cancel_company_active_orders(company_id=17, user_id=36) == 6

    sql, company_id, user_id = pool.execute.await_args.args
    assert (company_id, user_id) == (17, 36)
    assert "status NOT IN ('completed', 'cancelled')" in sql
    assert "deleted_at IS NULL" in sql
    assert "'cancelled', 'company', $2" in sql


def _order_product_row(**extra) -> dict:
    row = {
        "id": 1, "company_id": 7, "group_id": 5, "sku": "A1", "name": "Chair",
        "price": Decimal("5000.00"), "old_price": None, "discount_percent": None,
        "description": None, "unit": "шт", "brand": None, "about_product": None,
        "equipment": None, "warranty": None, "extra_info": None, "avatar_url": None,
    }
    row.update(extra)
    return row


def test_snapshot_without_discount_has_no_discount_keys():
    snapshot = OrdersRepository(None)._snapshot_product(_order_product_row())

    assert "promo_code" not in snapshot
    assert "price_before_promo" not in snapshot
