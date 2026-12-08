from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query, Request, status

from app.database import get_db_pool
from app.models.oauth import CustomerProfileResponse, CustomerProfileUpdate
from app.models.orders import (
    CustomerCheckoutCreate,
    CustomerCheckoutResponse,
    CustomerOrdersListResponse,
    OrderDetailResponse,
)
from app.repositories.companies import CompanyRepository
from app.repositories.oauth_identities import OAuthIdentityRepository
from app.repositories.orders import OrdersRepository
from app.repositories.push_subscriptions import PushSubscriptionRepository
from app.routers.oauth import OAuthServiceDep, get_mobile_session
from app.services.orders import OrdersService
from app.services.push_subscriptions import PushSubscriptionService

router = APIRouter(prefix="/customer", tags=["Customer"])


def get_orders_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> OrdersService:
    return OrdersService(
        OrdersRepository(pool),
        CompanyRepository(pool),
        OAuthIdentityRepository(pool),
        push_service=PushSubscriptionService(PushSubscriptionRepository(pool)),
    )


OrdersServiceDep = Annotated[OrdersService, Depends(get_orders_service)]


@router.get("/profile", response_model=CustomerProfileResponse)
async def get_customer_profile(
    service: OAuthServiceDep,
    session: dict = Depends(get_mobile_session),
):
    profile = await service.get_customer_profile(session["oauth_account_id"])
    return CustomerProfileResponse(**profile)


@router.patch("/profile", response_model=CustomerProfileResponse)
async def update_customer_profile(
    body: CustomerProfileUpdate,
    service: OAuthServiceDep,
    session: dict = Depends(get_mobile_session),
):
    profile = await service.update_customer_profile(
        session["oauth_account_id"],
        full_name=body.full_name,
        phone=body.phone,
        delivery_address=body.delivery_address,
        delivery_latitude=body.delivery_latitude,
        delivery_longitude=body.delivery_longitude,
    )
    return CustomerProfileResponse(**profile)


@router.get("/orders", response_model=CustomerOrdersListResponse)
async def get_customer_orders_list(
    service: OrdersServiceDep,
    current_customer: dict = Depends(get_mobile_session),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return await service.get_customer_orders_list(current_customer, page, page_size)


@router.get("/orders/{order_id}", response_model=OrderDetailResponse)
async def get_customer_order_detail(
    order_id: int,
    service: OrdersServiceDep,
    current_customer: dict = Depends(get_mobile_session),
):
    return await service.get_customer_order_detail(order_id, current_customer)


@router.post(
    "/orders/checkout",
    response_model=CustomerCheckoutResponse,
    status_code=status.HTTP_201_CREATED,
)
async def checkout_orders(
    request: Request,
    body: CustomerCheckoutCreate,
    service: OrdersServiceDep,
    current_customer: dict = Depends(get_mobile_session),
):
    # X-Load-Test (k6) — тот же заголовок, что размечает события аналитики
    # (app/utils/client_meta.py). Здесь чекаут создаёт реальные строки в
    # orders.orders, поэтому помечается не событие, а сам заказ.
    is_load_test = bool(request.headers.get("X-Load-Test"))
    return await service.checkout_customer_orders(body, current_customer, is_load_test=is_load_test)


@router.post(
    "/orders/{order_id}/cancel",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def cancel_order(
    order_id: int,
    service: OrdersServiceDep,
    current_customer: dict = Depends(get_mobile_session),
):
    await service.cancel_customer_order(order_id, current_customer)
