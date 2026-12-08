"""Почта в админке — `/admin/mail`.

Отказы доставки по адресам. **Только GET**. Кабинетный
раздел, поэтому `build_web()`: под `/api/v1` и в мобильной спецификации ему делать нечего.
"""

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.admin_mail import AdminMailBounce, MailPeriod
from app.repositories.admin_mail import AdminMailRepository
from app.services.admin_mail import AdminMailService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/mail", tags=["Admin Mail"])


def get_admin_mail_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> AdminMailService:
    return AdminMailService(AdminMailRepository(pool))


ServiceDep = Annotated[AdminMailService, Depends(get_admin_mail_service)]
Days = Annotated[MailPeriod, Query(description="Период в днях: 7, 30 или 90")]


@router.get("/bounces", response_model=list[AdminMailBounce], summary="Отказы доставки по адресам")
async def bounces(
    service: ServiceDep,
    current_user: AdminUserDep,
    days: Days = MailPeriod.MONTH,
    q: Annotated[str | None, Query(max_length=200, description="Адрес, компания или специалист")] = None,
) -> list[AdminMailBounce]:
    return await service.bounces(int(days), q)
