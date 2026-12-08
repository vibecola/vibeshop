from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from app.services import mail


def _order(**overrides) -> dict:
    order = {
        "id": 1234,
        # Номер заказа у компании: письмо называет заказ им, а не сквозным id.
        "company_order_number": 7,
        "status": "new",
        "type": "delivery",
        "customer_name": "Иван Петров",
        "delivery_address": "Москва, ул. Ленина, 1",
        "delivery_date": None,
        "customer_comment": "Позвонить после 18:00",
        "total_amount": Decimal("45600.50"),
        "created_at": datetime(2026, 8, 9, 11, 32, tzinfo=UTC),
        "company_id": 7,
        "company_name": "СтройДом",
        "recipient_email": "company@example.com",
        "items": [
            {
                "name": "Плитка керамическая",
                "sku": "ART-001",
                "unit": "м²",
                "quantity": "12.500",
                "unit_price": "3200.00",
                "line_total": "40000.00",
            },
            {
                "name": "Клей плиточный",
                "sku": None,
                "unit": "шт",
                "quantity": "2.000",
                "unit_price": "2800.25",
                "line_total": "5600.50",
            },
        ],
    }
    order.update(overrides)
    return order


# --- форматирующие фильтры -------------------------------------------------

def test_money_groups_thousands_and_keeps_kopecks():
    assert mail.money(Decimal("45600.50")) == "45 600,50 ₽"
    assert mail.money("3200") == "3 200,00 ₽"
    assert mail.money(None) == "не указано"


def test_qty_strips_trailing_zeros():
    assert mail.qty("2.000") == "2"
    assert mail.qty("12.500") == "12,5"
    assert mail.qty(None) == "не указано"


def test_moscow_datetime_shifts_to_moscow():
    # 11:32 UTC → 14:32 МСК
    assert mail.moscow_datetime(_order()["created_at"]) == "9 августа, 14:32"


# --- рендер ----------------------------------------------------------------

def test_render_contains_order_contents():
    html = mail.render(
        "company_new_order.html",
        order=_order(),
        items=_order()["items"],
        items_count=2,
        type_label="Доставка",
        order_number="№7",
        orders_url="https://erablaga.ru/orders",
        settings_url="https://erablaga.ru/account",
    )
    assert "№7" in html
    assert "1234" not in html
    assert "Плитка керамическая" in html
    assert "Клей плиточный" in html
    assert "45 600,50 ₽" in html          # итог
    assert "12,5" in html                  # количество без хвостовых нулей
    # Телефон покупателя в письмо не попадает — он остаётся за авторизацией кабинета
    assert "+79991234567" not in html
    assert "tel:" not in html
    assert "Москва, ул. Ленина, 1" in html
    assert "Позвонить после 18:00" in html
    assert "https://erablaga.ru/orders" in html


# --- отправка --------------------------------------------------------------

@pytest.mark.asyncio
async def test_send_company_new_order_calls_transport():
    with patch("app.services.mail.send_email", new=AsyncMock()) as send:
        await mail.send_company_new_order(_order())
    send.assert_awaited_once()
    kwargs = send.await_args.kwargs
    assert kwargs["to"] == "company@example.com"
    # В теме — номер заказа у компании; сквозного id в письме нет нигде,
    # кроме ссылки на карточку заказа в кабинете.
    assert "Новый заказ №7" in kwargs["subject"]
    assert "1234" not in kwargs["subject"]
    assert "?order=1234" in kwargs["text"]
    assert "45 600,50 ₽" in kwargs["subject"]
    # текстовая версия несёт тот же состав, что и HTML
    assert "Плитка керамическая" in kwargs["text"]
    assert "Плитка керамическая" in kwargs["html"]
    # телефона нет ни в одной из версий и ни в теме
    assert "+79991234567" not in kwargs["text"]
    assert "+79991234567" not in kwargs["html"]
    assert "+79991234567" not in kwargs["subject"]
    # Тире в тексте письма не используется — ни в вёрстке, ни в текстовой версии
    assert "—" not in kwargs["html"]
    assert "—" not in kwargs["text"]
    assert "—" not in kwargs["subject"]
    # Диплинк на конкретный заказ, а не просто на раздел заказов
    assert "/orders?order=1234" in kwargs["html"]
    assert "/orders?order=1234" in kwargs["text"]
    # Выключатель живёт в аккаунте, а не в профиле компании
    assert "/account" in kwargs["html"]
    assert "/account" in kwargs["text"]
    assert "/profile" not in kwargs["html"]


@pytest.mark.asyncio
async def test_send_company_new_order_skips_without_email():
    with patch("app.services.mail.send_email", new=AsyncMock()) as send:
        await mail.send_company_new_order(_order(recipient_email=None))
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_send_company_new_order_pickup_without_address():
    order = _order(type="pickup", delivery_address=None, customer_comment=None)
    with patch("app.services.mail.send_email", new=AsyncMock()) as send:
        await mail.send_company_new_order(order)
    kwargs = send.await_args.kwargs
    assert "Самовывоз" in kwargs["text"]
    assert "Адрес доставки" not in kwargs["text"]
