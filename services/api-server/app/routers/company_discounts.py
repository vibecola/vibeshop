"""Скидка компании на свой каталог (NEC-612)."""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query, Response, status

from app.database import get_db_pool
from app.models.company_discounts import (
    CompanyDiscountHistoryResponse,
    CompanyDiscountSet,
    CurrentCompanyDiscountResponse,
)
from app.repositories.companies import CompanyRepository
from app.repositories.company_discounts import CompanyDiscountRepository
from app.services.company_discounts import CompanyDiscountService
from app.utils import security

router = APIRouter(prefix="/companies/me", tags=["Company Discounts"])


def get_company_discount_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyDiscountService:
    return CompanyDiscountService(pool, CompanyDiscountRepository(pool), CompanyRepository(pool))


ServiceDep = Annotated[CompanyDiscountService, Depends(get_company_discount_service)]


@router.get("/discount", response_model=CurrentCompanyDiscountResponse)
async def get_discount(
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Действующая скидка компании или `null`."""
    return await service.get_current(current_user)


@router.put("/discount", response_model=CurrentCompanyDiscountResponse)
async def set_discount(
    body: CompanyDiscountSet,
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
):
    """Поставить скидку или заменить действующую."""
    return await service.set(current_user, body)


@router.delete("/discount", status_code=status.HTTP_204_NO_CONTENT)
async def cancel_discount(
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
) -> Response:
    """Снять действующую скидку."""
    await service.cancel(current_user)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/discounts", response_model=CompanyDiscountHistoryResponse)
async def list_discounts(
    service: ServiceDep,
    current_user: dict = Depends(security.get_current_user),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    """История скидок компании, новые сверху."""
    return await service.history(current_user, limit, offset)
