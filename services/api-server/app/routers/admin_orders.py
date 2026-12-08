"""Заказы площадки целиком — админский раздел.

Кабинетный `/company/orders` берёт компанию из сессии и другого разреза не
знает. Здесь разрез обратный: лента по всем компаниям сразу, компания — фильтр,
а не условие доступа. Отсюда же сводка «сколько заказов в приложении» и список
компаний для фильтра.

**Раздел только читает.** Автор смены статуса пишется в историю заказа
(`order_status_history`), и админская правка легла бы туда без автора или с
чужим. Поэтому ни PATCH, ни POST здесь нет: заказ ведёт компания, админ
смотрит.

Порядок объявления важен: `/stats` и `/companies` стоят ДО `/{order_id}`,
иначе FastAPI разберёт их как номер заказа и ответит 422 вместо страницы.
"""
from datetime import date, datetime, time
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.admin_orders import (
    AdminOrdersCompaniesResponse,
    AdminOrdersListResponse,
    AdminOrdersSort,
    AdminOrdersStats,
)
from app.models.orders import OrderDetailResponse, OrderStatus, OrderType
from app.repositories.admin_orders import AdminOrdersRepository
from app.repositories.orders import OrdersRepository
from app.services.admin_orders import AdminOrdersService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/orders", tags=["Admin Orders"])


def get_admin_orders_service(pool: asyncpg.Pool = Depends(get_db_pool)) -> AdminOrdersService:
    return AdminOrdersService(AdminOrdersRepository(pool), OrdersRepository(pool))


ServiceDep = Annotated[AdminOrdersService, Depends(get_admin_orders_service)]


@router.get("/stats", response_model=AdminOrdersStats, summary="Сводка по заказам площадки")
async def get_stats(
    service: ServiceDep,
    current_user: AdminUserDep,
    days: Annotated[int, Query(ge=1, le=180, description="Окно периода в днях")] = 30,
    include_test: Annotated[
        bool, Query(description="Считать и нагрузочные заказы (k6)")
    ] = False,
) -> AdminOrdersStats:
    return await service.get_stats(days=days, include_test=include_test)


@router.get(
    "/companies",
    response_model=AdminOrdersCompaniesResponse,
    summary="Компании, у которых есть заказы",
)
async def list_companies(
    service: ServiceDep,
    current_user: AdminUserDep,
    q: Annotated[str | None, Query(max_length=200, description="Часть названия")] = None,
    include_test: Annotated[bool, Query()] = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AdminOrdersCompaniesResponse:
    return await service.list_companies(q=q, include_test=include_test, limit=limit)


@router.get("", response_model=AdminOrdersListResponse, summary="Лента заказов площадки")
async def list_orders(
    service: ServiceDep,
    current_user: AdminUserDep,
    q: Annotated[
        str | None,
        Query(
            max_length=200,
            description="Номер заказа, имя клиента, телефон, название компании или адрес",
        ),
    ] = None,
    status: Annotated[OrderStatus | None, Query()] = None,
    type: Annotated[OrderType | None, Query(description="Доставка или самовывоз")] = None,
    company_id: Annotated[int | None, Query(ge=1)] = None,
    active: Annotated[
        bool | None, Query(description="Только незавершённые (true) или только завершённые (false)")
    ] = None,
    has_callback: Annotated[bool | None, Query(description="Назначен перезвон")] = None,
    overdue_callback: Annotated[
        bool | None, Query(description="Перезвон просрочен и заказ ещё в работе")
    ] = None,
    stuck: Annotated[
        bool | None, Query(description="Не принят и не обзвонен дольше суток")
    ] = None,
    date_from: Annotated[str | None, Query(description="Создан не раньше, ISO-8601")] = None,
    date_to: Annotated[str | None, Query(description="Создан не позже, ISO-8601")] = None,
    include_test: Annotated[bool, Query(description="Показывать нагрузочные заказы")] = False,
    sort: Annotated[AdminOrdersSort, Query()] = AdminOrdersSort.UPDATED,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=200)] = 30,
) -> AdminOrdersListResponse:
    return await service.list_orders(
        filters={
            "q": q,
            "status": status.value if status else None,
            "type": type.value if type else None,
            "company_id": company_id,
            "active": active,
            "has_callback": has_callback,
            "overdue_callback": overdue_callback,
            "stuck": stuck,
            "date_from": _parse_dt(date_from),
            "date_to": _parse_dt(date_to, end_of_day=True),
            "include_test": include_test,
        },
        sort=sort.value,
        page=page,
        page_size=page_size,
    )


@router.get("/{order_id}", response_model=OrderDetailResponse, summary="Карточка заказа")
async def get_order(
    order_id: int,
    service: ServiceDep,
    current_user: AdminUserDep,
) -> OrderDetailResponse:
    return await service.get_order(order_id)


def _parse_dt(value: str | None, *, end_of_day: bool = False) -> datetime | None:
    """Границы периода приходят строкой и разбираются здесь, а не типом.

    `datetime` в сигнатуре отвечал бы 422 на «2026-09-01» без времени, а именно
    так дату пишет `<input type="date">` на экране. Неразобранное значение
    считается отсутствующим: отбор без границы честнее отказа на весь запрос.

    Голая дата в правой границе разворачивается в конец суток. Иначе «по 19-е»
    означало бы «до 19-го в 00:00», то есть теряло бы весь последний день — и
    заметить это можно было бы только по недостающим заказам.
    """
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    # Голая дата разбирается ПЕРВОЙ: с 3.11 её принимает и
    # `datetime.fromisoformat`, молча подставляя полночь, и правая граница
    # теряла бы последний день, не сказав об этом.
    try:
        day = date.fromisoformat(raw)
    except ValueError:
        pass
    else:
        return datetime.combine(day, time.max if end_of_day else time.min)
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
