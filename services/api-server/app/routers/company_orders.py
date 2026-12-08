from typing import Annotated

import asyncpg
from fastapi import APIRouter, Body, Depends, Query

from app.database import get_db_pool
from app.models.orders import (
    CompanyOrderCallCreate,
    CompanyOrderItemAdd,
    CompanyOrderItemDelete,
    CompanyOrderItemUpdate,
    CompanyOrderListResponse,
    CompanyOrderStatusUpdate,
    CompanyOrderUpdate,
    CustomerOrdersSearchResponse,
    OrderCallResponse,
    OrderDetailResponse,
    OrderItemResponse,
    OrderStatus,
    OrderStatusUpdateResponse,
)
from app.repositories.companies import CompanyRepository
from app.repositories.orders import OrdersRepository
from app.services.orders import OrdersService
from app.utils import security

router = APIRouter(prefix="/company/orders", tags=["Company Orders"])


def get_orders_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> OrdersService:
    return OrdersService(OrdersRepository(pool), CompanyRepository(pool))


OrdersServiceDep = Annotated[OrdersService, Depends(get_orders_service)]


@router.get("", response_model=CompanyOrderListResponse)
async def get_orders_list(
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
    q: str | None = Query(None, max_length=200),
    status: OrderStatus | None = Query(None),
    has_callback: bool | None = Query(None),
    # Только незавершённые: всё, кроме выполненных и отменённых. Этим списком
    # сайт решает, чьи карточки держать на телефоне без связи.
    active: bool | None = Query(None),
    page: int = Query(1, ge=1),
    # 300 — потолок офлайн-копии сайта: незавершённые забираются одной страницей.
    page_size: int = Query(20, ge=1, le=300),
):
    query = q.strip() if q else None
    return await service.get_company_orders_list(
        current_user=current_user,
        q=query or None,
        status=status.value if status else None,
        has_callback=has_callback,
        active=active,
        page=page,
        page_size=page_size,
    )


@router.get("/{order_id}", response_model=OrderDetailResponse)
async def get_order(
    order_id: int,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.get_company_order_detail(order_id, current_user)


@router.get("/{order_id}/customer-orders", response_model=CustomerOrdersSearchResponse)
async def search_customer_orders(
    order_id: int,
    service: OrdersServiceDep,
    q: str | None = Query(None, max_length=200),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: dict = Depends(security.get_current_user),
):
    """Поиск всех заказов того же клиента в этой компании.

    Если q передан — ищет по артикулу (sku) и названию товара
    в составах заказов клиента (product_snapshot, ILIKE %q%).
    """
    query = q.strip() if q else None
    return await service.search_customer_orders(
        order_id=order_id,
        q=query or None,
        limit=limit,
        offset=offset,
        current_user=current_user,
    )


@router.patch("/{order_id}", response_model=OrderDetailResponse)
async def update_order(
    order_id: int,
    body: CompanyOrderUpdate,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.update_company_order(order_id, body, current_user)


@router.patch("/{order_id}/status", response_model=OrderStatusUpdateResponse)
async def update_status(
    order_id: int,
    body: CompanyOrderStatusUpdate,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.update_company_order_status(order_id, body, current_user)


@router.post("/{order_id}/accept", response_model=OrderDetailResponse)
async def accept_order(
    order_id: int,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.accept_company_order(order_id, current_user)


@router.post("/{order_id}/calls", response_model=OrderCallResponse, status_code=201)
async def create_order_call(
    order_id: int,
    body: CompanyOrderCallCreate,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.create_company_order_call(order_id, body, current_user)


@router.post("/{order_id}/items", response_model=OrderItemResponse, status_code=201)
async def add_order_item(
    order_id: int,
    body: CompanyOrderItemAdd,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.add_company_order_item(order_id, body, current_user)


@router.patch("/{order_id}/items/{item_id}", response_model=OrderItemResponse)
async def update_order_item(
    order_id: int,
    item_id: int,
    body: CompanyOrderItemUpdate,
    service: OrdersServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    return await service.update_company_order_item(order_id, item_id, body, current_user)


@router.delete("/{order_id}/items/{item_id}", status_code=204)
async def delete_order_item(
    order_id: int,
    item_id: int,
    service: OrdersServiceDep,
    body: CompanyOrderItemDelete = Body(default_factory=CompanyOrderItemDelete),
    current_user: dict = Depends(security.get_current_user),
):
    await service.delete_company_order_item(order_id, item_id, body, current_user)
