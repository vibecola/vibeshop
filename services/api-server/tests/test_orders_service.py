from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi import HTTPException

from app.models.orders import (
    CompanyOrderCallCreate,
    CompanyOrderStatusUpdate,
    CustomerCheckoutCreate,
    OrderCallResult,
    OrderItemCreate,
    OrderStatus,
    OrderType,
)
from app.services.orders import OrdersService


@pytest.mark.asyncio
async def test_checkout_customer_orders_uses_mobile_oauth_account_id():
    repo = MagicMock()
    repo.checkout_customer_orders = AsyncMock(return_value=[
        {"order_id": 100, "company_id": 5, "items_count": 2, "total_amount": Decimal("120.00")},
        {"order_id": 101, "company_id": 6, "items_count": 1, "total_amount": Decimal("300.00")},
    ])
    oauth_repo = MagicMock()
    oauth_repo.get_profile = AsyncMock(return_value={"full_name": "Ivan Petrov", "phone": "+79991234567"})
    service = OrdersService(repo, company_repo=MagicMock(), oauth_repo=oauth_repo)

    result = await service.checkout_customer_orders(
        CustomerCheckoutCreate(
            checkout_idempotency_key="checkout-1",
            type=OrderType.PICKUP,
            items=[
                OrderItemCreate(product_id=10, quantity=Decimal("1")),
                OrderItemCreate(product_id=12, quantity=Decimal("1")),
            ],
        ),
        current_customer={
            "oauth_account_id": 7,
        },
    )

    assert [order.order_id for order in result.orders] == [100, 101]
    assert repo.checkout_customer_orders.await_args.kwargs["customer_id"] == 7
    assert repo.checkout_customer_orders.await_args.kwargs["customer_name"] == "Ivan Petrov"
    assert (
        repo.checkout_customer_orders.await_args.kwargs["checkout_idempotency_key"]
        == "checkout-1"
    )
    assert repo.checkout_customer_orders.await_args.kwargs["delivery_coordinates"] is None


@pytest.mark.asyncio
async def test_checkout_customer_orders_passes_delivery_coordinates():
    repo = MagicMock()
    repo.checkout_customer_orders = AsyncMock(return_value=[
        {"order_id": 100, "company_id": 5, "items_count": 1, "total_amount": Decimal("120.00")},
    ])
    oauth_repo = MagicMock()
    oauth_repo.get_profile = AsyncMock(return_value={
        "full_name": "Ivan", "phone": "+79991234567",
        "delivery_address": "Samara, Lenina 1",
        "delivery_longitude": 49.9515564,
        "delivery_latitude": 53.0804758,
    })
    service = OrdersService(repo, company_repo=MagicMock(), oauth_repo=oauth_repo)

    await service.checkout_customer_orders(
        CustomerCheckoutCreate(
            checkout_idempotency_key="checkout-1",
            type=OrderType.DELIVERY,
            items=[OrderItemCreate(product_id=10, quantity=Decimal("1"))],
        ),
        current_customer={"oauth_account_id": 7},
    )

    assert repo.checkout_customer_orders.await_args.kwargs["delivery_coordinates"] == (
        49.9515564,
        53.0804758,
    )


@pytest.mark.asyncio
async def test_checkout_customer_orders_maps_unavailable_product_to_400():
    repo = MagicMock()
    repo.checkout_customer_orders = AsyncMock(side_effect=ValueError("unavailable"))
    oauth_repo = MagicMock()
    oauth_repo.get_profile = AsyncMock(return_value={"full_name": None, "phone": "+79991234567"})
    service = OrdersService(repo, company_repo=MagicMock(), oauth_repo=oauth_repo)

    with pytest.raises(HTTPException) as exc:
        await service.checkout_customer_orders(
            CustomerCheckoutCreate(
                checkout_idempotency_key="checkout-1",
                type=OrderType.PICKUP,
                items=[OrderItemCreate(product_id=10, quantity=Decimal("1"))],
            ),
            current_customer={"oauth_account_id": 7},
        )

    assert exc.value.status_code == 400


@pytest.mark.asyncio
@pytest.mark.parametrize(("is_load_test", "notified"), [(True, []), (False, [100, 101])])
async def test_checkout_notifies_companies_except_load_test(is_load_test, notified):
    # Заказ нагрузочного прогона создан k6: ни письма, ни уведомления на сайте.
    repo = MagicMock()
    repo.checkout_customer_orders = AsyncMock(return_value=[
        {"order_id": 100, "company_id": 5, "items_count": 1, "total_amount": Decimal("120.00")},
        {"order_id": 101, "company_id": 6, "items_count": 1, "total_amount": Decimal("300.00")},
    ])
    oauth_repo = MagicMock()
    oauth_repo.get_profile = AsyncMock(return_value={"full_name": "Ivan", "phone": "+79991234567"})
    service = OrdersService(repo, company_repo=MagicMock(), oauth_repo=oauth_repo, push_service=MagicMock())

    with patch.object(OrdersService, "_notify_company_new_order", new=AsyncMock()) as notify:
        await service.checkout_customer_orders(
            CustomerCheckoutCreate(
                checkout_idempotency_key="checkout-1",
                type=OrderType.PICKUP,
                items=[OrderItemCreate(product_id=10, quantity=Decimal("1"))],
            ),
            current_customer={"oauth_account_id": 7},
            is_load_test=is_load_test,
        )

    assert [call.args[0] for call in notify.call_args_list] == notified
    assert repo.checkout_customer_orders.await_args.kwargs["is_load_test"] is is_load_test


@pytest.mark.asyncio
async def test_company_status_conflict_returns_409():
    repo = MagicMock()
    repo.get_order_meta = AsyncMock(return_value={"customer_id": 7, "type": OrderType.DELIVERY})
    repo.update_company_order_status = AsyncMock(return_value=None)
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    with pytest.raises(HTTPException) as exc:
        await service.update_company_order_status(
            order_id=100,
            body=CompanyOrderStatusUpdate(
                current_status=OrderStatus.PREPARING,
                status=OrderStatus.IN_DELIVERY,
                comment="call Friday",
            ),
            current_user={"id": 9, "user_type": "company"},
        )

    assert exc.value.status_code == 409


@pytest.mark.asyncio
async def test_company_status_update_rejects_invalid_transition():
    repo = MagicMock()
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    with pytest.raises(HTTPException) as exc:
        await service.update_company_order_status(
            order_id=100,
            body=CompanyOrderStatusUpdate(
                current_status=OrderStatus.COMPLETED,
                status=OrderStatus.AWAITING_CALL,
                comment="reopen",
            ),
            current_user={"id": 9, "user_type": "company"},
        )

    assert exc.value.status_code == 400
    repo.update_company_order_status.assert_not_called()


@pytest.mark.asyncio
async def test_create_company_order_call_passes_company_and_user_id():
    now = datetime.now(UTC)
    repo = MagicMock()
    repo.create_company_order_call = AsyncMock(return_value={
        "id": 1,
        "order_id": 100,
        "company_user_id": 9,
        "called_at": now,
        "result": "callback_requested",
        "callback_at": now,
        "note": "call in one hour",
        "created_at": now,
    })
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    response = await service.create_company_order_call(
        order_id=100,
        body=CompanyOrderCallCreate(
            result=OrderCallResult.CALLBACK_REQUESTED,
            callback_at=now,
            note="call in one hour",
        ),
        current_user={"id": 9, "user_type": "company"},
    )

    assert response.result == OrderCallResult.CALLBACK_REQUESTED
    repo.create_company_order_call.assert_awaited_once_with(
        order_id=100,
        company_id=5,
        company_user_id=9,
        result="callback_requested",
        callback_at=now,
        note="call in one hour",
        new_status="callback_scheduled",
        allowed_current_statuses=["awaiting_call", "callback_scheduled"],
    )


@pytest.mark.asyncio
async def test_create_call_blocked_on_completed_order():
    repo = MagicMock()
    repo.create_company_order_call = AsyncMock(
        side_effect=ValueError("Заказ завершён, звонки больше не пишутся")
    )
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    with pytest.raises(HTTPException) as exc:
        await service.create_company_order_call(
            order_id=100,
            body=CompanyOrderCallCreate(result=OrderCallResult.NO_ANSWER),
            current_user={"id": 9, "user_type": "company"},
        )

    assert exc.value.status_code == 400


@pytest.mark.asyncio
async def test_update_status_order_not_found_returns_404():
    """Если заказ не существует — 404, а не 409."""
    repo = MagicMock()
    repo.get_order_meta = AsyncMock(return_value=None)
    repo.update_company_order_status = AsyncMock(return_value=None)
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    with pytest.raises(HTTPException) as exc:
        await service.update_company_order_status(
            order_id=999,
            body=CompanyOrderStatusUpdate(
                current_status=OrderStatus.AWAITING_CALL,
                status=OrderStatus.PREPARING,
            ),
            current_user={"id": 9, "user_type": "company"},
        )

    assert exc.value.status_code == 404


@pytest.mark.asyncio
async def test_update_status_returns_order_and_history_entry():
    now = datetime.now(UTC)
    order_row = {
        "id": 100, "customer_id": 7, "company_id": 5,
        "status": "preparing", "type": "pickup",
        "customer_name": None, "delivery_address": None,
        "delivery_geo": None, "delivery_date": None,
        "phone": "+79991234567", "customer_comment": None,
        "manager_comment": None, "total_amount": None,
        "created_at": now, "updated_at": now,
    }
    history_row = {
        "id": 1, "order_id": 100, "from_status": "awaiting_call",
        "to_status": "preparing", "changed_by_role": "company",
        "changed_by_company_user_id": 9, "changed_by_customer_id": None,
        "comment": None, "created_at": now,
    }
    repo = MagicMock()
    repo.get_order_meta = AsyncMock(return_value={"type": "pickup", "customer_id": 7})
    repo.update_company_order_status = AsyncMock(
        return_value={"order": order_row, "history_entry": history_row}
    )
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    result = await service.update_company_order_status(
        order_id=100,
        body=CompanyOrderStatusUpdate(
            current_status=OrderStatus.AWAITING_CALL,
            status=OrderStatus.PREPARING,
        ),
        current_user={"id": 9, "user_type": "company"},
    )

    assert result.order.status == OrderStatus.PREPARING
    assert result.history_entry.from_status == OrderStatus.AWAITING_CALL
    assert result.history_entry.to_status == OrderStatus.PREPARING


@pytest.mark.asyncio
async def test_callback_requested_allowed_from_callback_scheduled():
    now = datetime.now(UTC)
    repo = MagicMock()
    repo.create_company_order_call = AsyncMock(return_value={
        "id": 1, "order_id": 100, "company_user_id": 9,
        "called_at": now, "result": "callback_requested",
        "callback_at": now, "note": None, "created_at": now,
    })
    company_repo = MagicMock()
    company_repo.get_id_by_user_id = AsyncMock(return_value=5)
    service = OrdersService(repo, company_repo=company_repo)

    await service.create_company_order_call(
        order_id=100,
        body=CompanyOrderCallCreate(
            result=OrderCallResult.CALLBACK_REQUESTED,
            callback_at=now,
        ),
        current_user={"id": 9, "user_type": "company"},
    )

    allowed = repo.create_company_order_call.await_args.kwargs["allowed_current_statuses"]
    assert "callback_scheduled" in allowed
    assert "awaiting_call" in allowed


@pytest.fixture
def orders_service():
    repo = MagicMock()
    company_repo = MagicMock()
    oauth_repo = MagicMock()
    return OrdersService(repo, company_repo, oauth_repo)


@pytest.mark.asyncio
async def test_checkout_uses_profile_address(orders_service):
    """Адрес доставки берётся из профиля клиента."""
    orders_service.oauth_repo.get_profile = AsyncMock(return_value={
        "full_name": "Иван", "phone": "+7999",
        "delivery_address": "ул. Профиля, 5",
        "delivery_latitude": 55.0, "delivery_longitude": 37.0,
    })
    orders_service.repo.checkout_customer_orders = AsyncMock(return_value=[
        {"order_id": 1, "company_id": 2, "items_count": 1, "total_amount": None}
    ])

    body = CustomerCheckoutCreate(
        checkout_idempotency_key="x" * 8,
        type=OrderType.DELIVERY,
        items=[{"product_id": 1, "quantity": 1}],
    )
    customer = {"oauth_account_id": 42}
    await orders_service.checkout_customer_orders(body, customer)

    call_kwargs = orders_service.repo.checkout_customer_orders.call_args.kwargs
    assert call_kwargs["delivery_address"] == "ул. Профиля, 5"


@pytest.mark.asyncio
async def test_checkout_raises_if_delivery_and_no_address_in_profile(orders_service):
    """Если тип delivery и адрес не сохранён в профиле — 400."""
    orders_service.oauth_repo.get_profile = AsyncMock(return_value={
        "full_name": "Иван", "phone": "+7999",
        "delivery_address": None,
        "delivery_latitude": None, "delivery_longitude": None,
    })

    body = CustomerCheckoutCreate(
        checkout_idempotency_key="x" * 8,
        type=OrderType.DELIVERY,
        items=[{"product_id": 1, "quantity": 1}],
    )
    customer = {"oauth_account_id": 42}
    with pytest.raises(HTTPException) as exc_info:
        await orders_service.checkout_customer_orders(body, customer)
    assert exc_info.value.status_code == 400


# --- Уведомление компании о новом заказе -----------------------------------

def _notification_row(**overrides) -> dict:
    row = {
        "id": 100,
        "company_id": 5,
        "company_name": "СтройДом",
        "notifications_enabled": True,
        "recipient_email": "company@example.com",
        "type": "pickup",
        "customer_name": "Иван",
        "delivery_address": None,
        "delivery_date": None,
        "customer_comment": None,
        "total_amount": Decimal("120.00"),
        "created_at": datetime(2026, 8, 9, 11, 32, tzinfo=UTC),
        "items": [],
    }
    row.update(overrides)
    return row


@pytest.mark.asyncio
async def test_notify_company_new_order_sends_mail():
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(return_value=_notification_row())
    service = OrdersService(repo, company_repo=MagicMock())

    with patch("app.services.orders.mail.send_company_new_order", new=AsyncMock()) as send:
        await service._notify_company_new_order(100)

    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_company_new_order_respects_company_switch():
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(
        return_value=_notification_row(notifications_enabled=False)
    )
    service = OrdersService(repo, company_repo=MagicMock())

    with patch("app.services.orders.mail.send_company_new_order", new=AsyncMock()) as send:
        await service._notify_company_new_order(100)

    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_notify_company_new_order_defaults_to_enabled_without_column():
    """Миграция 153 не применена — молчание не должно быть её побочным эффектом."""
    row = _notification_row()
    row.pop("notifications_enabled")
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(return_value=row)
    service = OrdersService(repo, company_repo=MagicMock())

    with patch("app.services.orders.mail.send_company_new_order", new=AsyncMock()) as send:
        await service._notify_company_new_order(100)

    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_company_new_order_swallows_errors():
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(side_effect=RuntimeError("SMTP down"))
    service = OrdersService(repo, company_repo=MagicMock())

    # Не должно бросить: checkout уже успешен, письмо его не отменяет.
    await service._notify_company_new_order(100)


@pytest.mark.asyncio
async def test_notify_company_new_order_pushes_even_when_email_is_off():
    """Письма и уведомления на сайте — независимые каналы (NEC-456)."""
    row = _notification_row(notifications_enabled=False)
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(return_value=row)
    push_service = MagicMock()
    push_service.notify_new_order = AsyncMock()
    service = OrdersService(repo, company_repo=MagicMock(), push_service=push_service)

    with patch("app.services.orders.mail.send_company_new_order", new=AsyncMock()) as send:
        await service._notify_company_new_order(100)

    send.assert_not_awaited()
    push_service.notify_new_order.assert_awaited_once_with(row)


@pytest.mark.asyncio
async def test_notify_company_new_order_push_failure_does_not_block_email():
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(return_value=_notification_row())
    push_service = MagicMock()
    push_service.notify_new_order = AsyncMock(side_effect=RuntimeError("push down"))
    service = OrdersService(repo, company_repo=MagicMock(), push_service=push_service)

    with patch("app.services.orders.mail.send_company_new_order", new=AsyncMock()) as send:
        await service._notify_company_new_order(100)

    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_company_new_order_email_failure_does_not_block_push():
    repo = MagicMock()
    repo.get_order_notification = AsyncMock(return_value=_notification_row())
    push_service = MagicMock()
    push_service.notify_new_order = AsyncMock()
    service = OrdersService(repo, company_repo=MagicMock(), push_service=push_service)

    with patch(
        "app.services.orders.mail.send_company_new_order", new=AsyncMock(side_effect=RuntimeError("SMTP down"))
    ):
        await service._notify_company_new_order(100)

    push_service.notify_new_order.assert_awaited_once()


def test_order_notification_query_selects_company_owner():
    import inspect

    from app.repositories.orders import OrdersRepository

    source = inspect.getsource(OrdersRepository.get_order_notification)
    assert "c.user_id AS owner_user_id" in source


def test_customer_checkout_service_is_wired_with_push():
    from app.routers.customer_orders import get_orders_service
    from app.services.push_subscriptions import PushSubscriptionService

    service = get_orders_service(MagicMock())
    assert isinstance(service.push_service, PushSubscriptionService)
