from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from httpx import ASGITransport, AsyncClient

from app.models.orders import (
    CompanyOrderListResponse,
    CompanyOrdersStats,
    CustomerCheckoutOrderCreated,
    CustomerCheckoutResponse,
    OrderCallResponse,
)
from app.routers import company_orders, customer_orders
from tests.route_list import flat_routes


@pytest.mark.asyncio
async def test_customer_checkout_route_uses_customer_prefix():
    app = FastAPI()
    app.include_router(customer_orders.router, prefix="/api")

    service = MagicMock()
    service.checkout_customer_orders = AsyncMock(return_value=CustomerCheckoutResponse(orders=[
        CustomerCheckoutOrderCreated(
            order_id=100,
            company_id=5,
            items_count=2,
            total_amount=Decimal("120.00"),
        ),
        CustomerCheckoutOrderCreated(
            order_id=101,
            company_id=6,
            items_count=1,
            total_amount=Decimal("300.00"),
        ),
    ]))
    app.dependency_overrides[customer_orders.get_orders_service] = lambda: service
    app.dependency_overrides[customer_orders.get_mobile_session] = lambda: {"oauth_account_id": 7}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/customer/orders/checkout",
            json={
                "checkout_idempotency_key": "checkout-1",
                "type": "pickup",
                "phone": "+79991234567",
                "items": [
                    {"product_id": 10, "quantity": "1"},
                    {"product_id": 12, "quantity": "1"},
                ],
            },
        )

    assert response.status_code == 201
    assert response.json()["orders"][0]["order_id"] == 100
    assert response.json()["orders"][1]["company_id"] == 6


@pytest.mark.asyncio
async def test_checkout_unknown_promo_code_answers_with_machine_code_header():
    """400 «Промокод не найден» доходит до клиента с X-Error-Code в заголовках.

    Через настоящий сервис и роут, а не только исключение сервиса: приложение
    отличает этот ответ от прочих 400 оформления по заголовку.
    """
    from app.services.orders import OrdersService

    app = FastAPI()
    app.include_router(customer_orders.router, prefix="/api")
    oauth_repo = MagicMock()
    oauth_repo.get_profile = AsyncMock(return_value={"full_name": "Покупатель", "phone": "+79991234567"})
    repo = MagicMock()
    repo.checkout_customer_orders = AsyncMock()
    app.dependency_overrides[customer_orders.get_orders_service] = lambda: OrdersService(repo, MagicMock(), oauth_repo)
    app.dependency_overrides[customer_orders.get_mobile_session] = lambda: {"oauth_account_id": 7}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/customer/orders/checkout",
            json={
                "checkout_idempotency_key": "checkout-1",
                "type": "pickup",
                "items": [{"product_id": 10, "quantity": "1"}],
                "promo_code": "SALE",
            },
        )

    assert response.status_code == 400
    assert response.json() == {"detail": "Промокод не найден"}
    assert response.headers["x-error-code"] == "promo_not_found"
    repo.checkout_customer_orders.assert_not_called()


def test_customer_order_rest_views_are_registered():
    """Список и деталка заказов покупателя снова доступны как REST-эндпоинты."""
    paths = {route.path for route in flat_routes(customer_orders.router.routes)}
    assert "/customer/orders" in paths
    assert "/customer/orders/{order_id}" in paths


@pytest.mark.asyncio
async def test_company_status_conflict_returns_409():
    app = FastAPI()
    app.include_router(company_orders.router, prefix="/api")

    service = MagicMock()
    service.update_company_order_status = AsyncMock(
        side_effect=HTTPException(status_code=409, detail="conflict")
    )
    app.dependency_overrides[company_orders.get_orders_service] = lambda: service
    app.dependency_overrides[company_orders.security.get_current_user] = lambda: {
        "id": 9,
        "user_type": "company",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.patch(
            "/api/company/orders/100/status",
            json={
                "current_status": "awaiting_call",
                "status": "in_delivery",
                "comment": "call Friday",
            },
        )

    assert response.status_code == 409


@pytest.mark.asyncio
async def test_company_create_order_call_route():
    now = datetime.now(UTC)
    app = FastAPI()
    app.include_router(company_orders.router, prefix="/api")

    service = MagicMock()
    service.create_company_order_call = AsyncMock(return_value=OrderCallResponse(
        id=1,
        order_id=100,
        called_at=now,
        result="callback_requested",
        callback_at=now,
        note="call in one hour",
        created_at=now,
    ))
    app.dependency_overrides[company_orders.get_orders_service] = lambda: service
    app.dependency_overrides[company_orders.security.get_current_user] = lambda: {
        "id": 9,
        "user_type": "company",
    }

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/company/orders/100/calls",
            json={
                "result": "callback_requested",
                "callback_at": now.isoformat(),
                "note": "call in one hour",
            },
        )

    assert response.status_code == 201
    assert response.json()["result"] == "callback_requested"
    service.create_company_order_call.assert_awaited_once()


def _company_orders_app(service):
    app = FastAPI()
    app.include_router(company_orders.router, prefix="/api")
    app.dependency_overrides[company_orders.get_orders_service] = lambda: service
    app.dependency_overrides[company_orders.security.get_current_user] = lambda: {
        "id": 9,
        "user_type": "company",
    }
    return app


def _empty_company_orders_page() -> CompanyOrderListResponse:
    return CompanyOrderListResponse(
        items=[],
        total=0,
        page=1,
        page_size=20,
        pages=0,
        stats=CompanyOrdersStats(
            new=0,
            awaiting_call=0,
            callback=0,
            in_work=0,
            completed=0,
            total_active=0,
        ),
    )


@pytest.mark.asyncio
async def test_company_list_passes_filters_to_service():
    """Фильтры доезжают до сервиса, а status — строкой, а не enum'ом.

    Роутер объявляет status как OrderStatus (это и даёт 422 на мусор), но в
    сервис отдаёт `.value`: ниже лежит сырой SQL, которому enum не нужен.
    """
    service = MagicMock()
    service.get_company_orders_list = AsyncMock(return_value=_empty_company_orders_page())
    app = _company_orders_app(service)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get(
            "/api/company/orders",
            params={
                "q": "  стол  ",
                "status": "awaiting_call",
                "has_callback": "true",
                "page": 2,
                "page_size": 50,
            },
        )

    assert response.status_code == 200
    service.get_company_orders_list.assert_awaited_once()
    kwargs = service.get_company_orders_list.await_args.kwargs
    # Поиск приходит из формы вместе с пробелами по краям — в LIKE они значимы.
    assert kwargs["q"] == "стол"
    assert kwargs["status"] == "awaiting_call"
    assert kwargs["has_callback"] is True
    assert kwargs["page"] == 2
    assert kwargs["page_size"] == 50


@pytest.mark.asyncio
async def test_company_list_blank_query_is_not_a_filter():
    """Пустая строка поиска — это отсутствие фильтра, а не поиск по пустоте."""
    service = MagicMock()
    service.get_company_orders_list = AsyncMock(return_value=_empty_company_orders_page())
    app = _company_orders_app(service)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/company/orders", params={"q": "   "})

    assert response.status_code == 200
    kwargs = service.get_company_orders_list.await_args.kwargs
    assert kwargs["q"] is None
    assert kwargs["status"] is None
    assert kwargs["has_callback"] is None
    assert kwargs["active"] is None


@pytest.mark.asyncio
async def test_company_list_active_takes_three_hundred():
    """Офлайн-копия сайта забирает незавершённые заказы одной страницей до 300."""
    service = MagicMock()
    service.get_company_orders_list = AsyncMock(return_value=_empty_company_orders_page())
    app = _company_orders_app(service)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/company/orders", params={"active": "true", "page_size": 300})
        too_big = await client.get("/api/company/orders", params={"page_size": 301})

    assert response.status_code == 200
    kwargs = service.get_company_orders_list.await_args.kwargs
    assert kwargs["active"] is True
    assert kwargs["page_size"] == 300
    assert too_big.status_code == 422


@pytest.mark.asyncio
async def test_company_list_rejects_unknown_status():
    """Неизвестный статус — 422 до сервиса, а не пустая выдача из БД."""
    service = MagicMock()
    service.get_company_orders_list = AsyncMock(return_value=_empty_company_orders_page())
    app = _company_orders_app(service)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/company/orders", params={"status": "нет-такого"})

    assert response.status_code == 422
    service.get_company_orders_list.assert_not_awaited()
