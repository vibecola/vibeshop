"""Скидки компаний (промокод «БЛАГО») — админский раздел.

Админ ставит, меняет и снимает скидку за любую компанию теми же правилами, что
и кабинет: сервис один, отличается только то, откуда берётся компания — из
адреса, а не из сессии. В журнал событие ложится в историю компании, актор —
админ из сессии запроса.
"""

from typing import Annotated, Literal

import asyncpg
from fastapi import APIRouter, Depends, Path, Query, Response, status

from app.database import get_db_pool
from app.models.company_discounts import (
    AdminDiscountsResponse,
    CompanyDiscountHistoryResponse,
    CompanyDiscountSet,
    CurrentCompanyDiscountResponse,
)
from app.repositories.companies import CompanyRepository
from app.repositories.company_discounts import CompanyDiscountRepository
from app.services.company_discounts import CompanyDiscountService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin", tags=["Admin Company Discounts"])


def get_admin_company_discount_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CompanyDiscountService:
    return CompanyDiscountService(pool, CompanyDiscountRepository(pool), CompanyRepository(pool))


ServiceDep = Annotated[CompanyDiscountService, Depends(get_admin_company_discount_service)]
CompanyIdPath = Annotated[int, Path(ge=1)]


def _actor_id(admin: dict) -> int | None:
    # У сервисного токена id 0 — такого пользователя нет, а created_by_user_id
    # ссылается на mydb.users.
    return None if admin.get("service") else admin["id"]


@router.get(
    "/discounts",
    response_model=AdminDiscountsResponse,
    summary="Сводка скидок компаний",
)
async def discounts_summary(
    service: ServiceDep,
    admin: AdminUserDep,
    status_filter: Literal["active", "all"] = Query("active", alias="status"),
    q: str | None = Query(None, max_length=100),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    return await service.summary(status_filter, q, limit, offset)


@router.get(
    "/companies/{company_id}/discount",
    response_model=CurrentCompanyDiscountResponse,
    summary="Действующая скидка компании",
)
async def get_company_discount(
    company_id: CompanyIdPath,
    service: ServiceDep,
    admin: AdminUserDep,
):
    await service.require_company(company_id)
    return await service.get_current_for(company_id)


@router.put(
    "/companies/{company_id}/discount",
    response_model=CurrentCompanyDiscountResponse,
    summary="Поставить или заменить скидку компании",
)
async def set_company_discount(
    company_id: CompanyIdPath,
    body: CompanyDiscountSet,
    service: ServiceDep,
    admin: AdminUserDep,
):
    await service.require_company(company_id)
    return await service.set_for(company_id, body, actor_user_id=_actor_id(admin))


@router.delete(
    "/companies/{company_id}/discount",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Снять скидку компании",
)
async def cancel_company_discount(
    company_id: CompanyIdPath,
    service: ServiceDep,
    admin: AdminUserDep,
) -> Response:
    await service.require_company(company_id)
    await service.cancel_for(company_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/companies/{company_id}/discounts",
    response_model=CompanyDiscountHistoryResponse,
    summary="История скидок компании",
)
async def list_company_discounts(
    company_id: CompanyIdPath,
    service: ServiceDep,
    admin: AdminUserDep,
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    await service.require_company(company_id)
    return await service.history_for(company_id, limit, offset)
