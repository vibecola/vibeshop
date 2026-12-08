"""Мобильные аккаунты — `GET /admin/analytics/accounts`.

Вторая половина ответа на «сколько людей пользуется приложением», рядом с
аудиторией по устройствам (admin_analytics_online.py). Та считает устройства
по активности и присутствию и живёт в сервисе аналитики; эта считает АККАУНТЫ
по регистрации и входам и живёт здесь, потому что `customer.oauth_accounts` и
`customer.sessions` — таблицы api-server, и больше их никто не видит.

Два числа про одно приложение и сходиться не обязаны: устройство без входа —
не аккаунт, а аккаунт с двумя телефонами — два устройства. Экран показывает
оба и говорит, что это разное.

Админская, как и соседи: отчёт про всех людей сразу.
"""
from __future__ import annotations

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.database import get_db_pool
from app.models.customer_stats import AccountsReport
from app.repositories.customer_stats import CustomerStatsRepository
from app.services.customer_stats import CustomerStatsService, InvalidPeriod
from app.utils.admin_auth import AdminUserDep

router = APIRouter(tags=["Admin Analytics"])


def get_customer_stats_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> CustomerStatsService:
    return CustomerStatsService(CustomerStatsRepository(pool))


@router.get(
    "/admin/analytics/accounts",
    response_model=AccountsReport,
    summary="Мобильные аккаунты: сколько, через кого вошли, кто они",
    description=(
        "Живые аккаунты, регистрации по дням, кто заходил за период, разрезы по "
        "провайдеру входа и платформе последнего входа."
    ),
)
async def accounts_report(
    _: AdminUserDep,
    date_from: Annotated[str, Query(description="Начало периода, ГГГГ-ММ-ДД (МСК)")],
    date_to: Annotated[str, Query(description="Конец периода включительно, ГГГГ-ММ-ДД (МСК)")],
    service: CustomerStatsService = Depends(get_customer_stats_service),
) -> dict:
    try:
        return await service.report(date_from, date_to)
    except InvalidPeriod as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
