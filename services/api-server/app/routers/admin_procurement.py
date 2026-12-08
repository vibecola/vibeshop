"""Комплектация в админке — `/admin/procurement`.

Проекты и заявки всех дизайнеров и предложения компаний на них. **Только GET**:
заявку ведёт дизайнер, предложение — компания, и правки от админа здесь нет
(тест обходит маршруты префикса и падает на любом другом методе).

Кабинетный раздел, поэтому `build_web()`: под `/api/v1` и в спецификации
мобильного контура ему делать нечего.
"""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.admin_procurement import (
    AdminEmailProblem,
    AdminProcurementProject,
    AdminProcurementProjectList,
    AdminProcurementRequest,
    AdminProcurementRequestList,
)
from app.models.procurement import OfferHistoryResponse, PathId, ProjectStatus, RequestStatus
from app.repositories.admin_procurement import AdminProcurementRepository
from app.repositories.email_bounces import EmailBouncesRepository
from app.repositories.procurement import ProcurementRepository
from app.services.admin_procurement import AdminProcurementService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/procurement", tags=["Admin Procurement"])


def get_admin_procurement_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> AdminProcurementService:
    return AdminProcurementService(
        AdminProcurementRepository(pool), ProcurementRepository(pool), EmailBouncesRepository(pool)
    )


ServiceDep = Annotated[AdminProcurementService, Depends(get_admin_procurement_service)]
SearchQ = Annotated[
    str | None, Query(max_length=200, description="Дизайнер, компания, название заявки или проекта")
]
Offset = Annotated[int, Query(ge=0, le=1_000_000)]
Limit = Annotated[int, Query(ge=1, le=100)]


@router.get("/requests", response_model=AdminProcurementRequestList, summary="Заявки всех дизайнеров")
async def list_requests(
    service: ServiceDep,
    current_user: AdminUserDep,
    q: SearchQ = None,
    status: Annotated[RequestStatus | None, Query()] = None,
    offset: Offset = 0,
    limit: Limit = 30,
) -> AdminProcurementRequestList:
    return await service.list_requests(
        q=q, status=status.value if status else None, offset=offset, limit=limit
    )


@router.get("/email-problems", response_model=list[AdminEmailProblem], summary="У кого почта не принимает письма")
async def email_problems(service: ServiceDep, current_user: AdminUserDep) -> list[AdminEmailProblem]:
    """Кабинеты с окончательным отказом доставки на текущий адрес за срок плашки."""
    return await service.email_problems()


@router.get("/requests/{request_id}", response_model=AdminProcurementRequest, summary="Заявка целиком")
async def get_request(request_id: PathId, service: ServiceDep, current_user: AdminUserDep) -> AdminProcurementRequest:
    return await service.get_request(request_id)


@router.get(
    "/offers/{offer_id}/history", response_model=OfferHistoryResponse, summary="История правок предложения"
)
async def offer_history(offer_id: PathId, service: ServiceDep, current_user: AdminUserDep) -> OfferHistoryResponse:
    return await service.offer_history(offer_id)


@router.get("/projects", response_model=AdminProcurementProjectList, summary="Проекты всех дизайнеров")
async def list_projects(
    service: ServiceDep,
    current_user: AdminUserDep,
    q: SearchQ = None,
    status: Annotated[ProjectStatus | None, Query()] = None,
    offset: Offset = 0,
    limit: Limit = 30,
) -> AdminProcurementProjectList:
    return await service.list_projects(
        q=q, status=status.value if status else None, offset=offset, limit=limit
    )


@router.get("/projects/{project_id}", response_model=AdminProcurementProject, summary="Проект и его заявки")
async def get_project(project_id: PathId, service: ServiceDep, current_user: AdminUserDep) -> AdminProcurementProject:
    return await service.get_project(project_id)
