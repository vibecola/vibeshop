from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query, Request, status

from app.clients.payment_registry import build_payment_clients
from app.database import get_db_pool
from app.models.payments import TopupCreate, TopupListResponse, TopupResponse
from app.repositories.payments import PaymentsRepository
from app.routers.oauth import get_mobile_session
from app.services.payments import PaymentsService
from app.utils.rate_limit import limiter

router = APIRouter(prefix="/customer/balance", tags=["Customer Balance"])


def get_payments_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> PaymentsService:
    return PaymentsService(PaymentsRepository(pool), build_payment_clients())


PaymentsServiceDep = Annotated[PaymentsService, Depends(get_payments_service)]


@router.post("/topup", response_model=TopupResponse, status_code=status.HTTP_201_CREATED)
# Каждая отклонённая авторизация карты стоит нам комиссии эквайеру, а высокая
# доля деклайнов грозит отключением терминала. Лимит режет перебор карт через
# массовое создание платежей.
@limiter.limit("20/hour")
async def create_topup(
    request: Request,
    body: TopupCreate,
    service: PaymentsServiceDep,
    current_customer: dict = Depends(get_mobile_session),
):
    return await service.create_topup(body, current_customer)


@router.get("/topups", response_model=TopupListResponse)
async def list_topups(
    service: PaymentsServiceDep,
    current_customer: dict = Depends(get_mobile_session),
    status: str | None = Query(None, pattern="^(pending|succeeded|failed|expired)$"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
):
    return await service.list_topups(current_customer, status, page, page_size)
