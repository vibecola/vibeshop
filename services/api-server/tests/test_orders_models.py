from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.models.orders import (
    CompanyOrderCallCreate,
    CompanyOrderStatusUpdate,
    CustomerCheckoutCreate,
    OrderCallResult,
    OrderDetailResponse,
    OrderItemCreate,
    OrderListItem,
    OrderStatus,
    OrderType,
)
from app.services.oauth import OAuthService
from app.utils.order_number import order_number


def test_checkout_requires_items():
    with pytest.raises(ValidationError):
        CustomerCheckoutCreate(
            checkout_idempotency_key="checkout-1",
            type=OrderType.PICKUP,
            phone="+79991234567",
            items=[],
        )


def test_checkout_requires_idempotency_key():
    with pytest.raises(ValidationError):
        CustomerCheckoutCreate(
            type=OrderType.PICKUP,
            phone="+79991234567",
            items=[OrderItemCreate(product_id=10, quantity="2")],
        )


def test_delivery_checkout_does_not_require_address():
    """Адрес/гео больше не передаются при чекауте — доставка согласуется позже."""
    body = CustomerCheckoutCreate(
        checkout_idempotency_key="checkout-1",
        type=OrderType.DELIVERY,
        items=[OrderItemCreate(product_id=10, quantity="2")],
    )

    assert body.type == OrderType.DELIVERY
    assert not hasattr(body, "delivery_geo")


def test_status_update_requires_current_status():
    body = CompanyOrderStatusUpdate(
        current_status=OrderStatus.AWAITING_CALL,
        status=OrderStatus.IN_DELIVERY,
        comment="sent to delivery",
    )

    assert body.current_status == OrderStatus.AWAITING_CALL
    assert body.status == OrderStatus.IN_DELIVERY


def test_callback_requested_allows_missing_callback_at():
    """callback_at перестал быть обязательным для callback_requested."""
    body = CompanyOrderCallCreate(result=OrderCallResult.CALLBACK_REQUESTED)
    assert body.callback_at is None


def test_callback_at_allowed_only_for_callback_requested():
    with pytest.raises(ValidationError):
        CompanyOrderCallCreate(
            result=OrderCallResult.NO_ANSWER,
            callback_at="2026-05-14T10:00:00Z",
        )


def test_needs_clarification_is_not_a_valid_call_result():
    with pytest.raises(ValidationError):
        CompanyOrderCallCreate(result="needs_clarification")


def _list_item(customer_id: int) -> OrderListItem:
    return OrderListItem(
        id=1,
        customer_id=customer_id,
        company_id=7,
        status=OrderStatus.READY_FOR_PICKUP,
        type=OrderType.PICKUP,
        phone="+79991234567",
        created_at=datetime(2026, 9, 1, tzinfo=UTC),
        updated_at=datetime(2026, 9, 1, tzinfo=UTC),
    )


def test_order_carries_the_same_code_the_app_puts_in_the_qr():
    """Сканер компании находит заказ ровно по тому, что показывает приложение.

    Приложение рисует QR из `qr_code` профиля (`OAuthService._qr_code`), а
    `orders.customer_id` — тот же id аккаунта. Разойдись формулы, скан
    перестал бы находить заказы, и ни одна проверка кроме этой не упала бы.
    """
    item = _list_item(customer_id=42)

    assert item.customer_qr_code == OAuthService._qr_code(42)
    assert item.model_dump()["customer_qr_code"] == OAuthService._qr_code(42)


def test_order_number_is_company_local_and_independent_of_id():
    """Показывается номер у компании, а адресуется заказ по-прежнему id."""
    item = OrderListItem(**{**_list_item(customer_id=42).model_dump(), "id": 41287,
                            "company_order_number": 1})

    assert item.id == 41287
    assert item.company_order_number == 1
    assert order_number(item.model_dump()) == "№1"


def test_order_without_number_falls_back_to_id():
    """Заказ старше миграции 181 (или из окна деплоя) называется ключом.

    Пустой номер не должен быть побочным эффектом неприменённой миграции:
    поле необязательное, а показ подставляет id с решёткой, чтобы его нельзя
    было принять за соседа по нумерации компании.
    """
    item = _list_item(customer_id=42)

    assert item.company_order_number is None
    assert order_number(item.model_dump()) == "#1"


def test_order_detail_carries_customer_qr_code_too():
    detail = OrderDetailResponse(**_list_item(customer_id=42).model_dump())
    assert detail.customer_qr_code == OAuthService._qr_code(42)


def test_status_update_cancelled_is_not_a_valid_target():
    """Отмена через PATCH /status запрещена — только через POST /calls."""
    with pytest.raises(ValidationError):
        CompanyOrderStatusUpdate(
            current_status=OrderStatus.AWAITING_CALL,
            status=OrderStatus.CANCELLED,
        )
