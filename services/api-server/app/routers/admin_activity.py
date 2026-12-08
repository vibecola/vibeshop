"""Журнал действий: лента и сводка по акторам для админского экрана.

Авторизация — общая `require_admin`: она пускает и админскую сессию, и
`X-Service-Token`, которым ходят скрипты и проверки.

Фильтры принимаются как есть, без валидации по словарю: незнакомое значение
`action` или `entity_type` даст пустую выдачу, а не 422, и это правильная
сторона — словарь растёт с каждым новым действием, а фронт, попросивший
значение, которого ещё нет на сервере, не должен падать.
"""
from datetime import datetime
from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.activity import (
    ActivityActorsResponse,
    ActivityEventsResponse,
    ActivitySubjectsResponse,
    ActivitySummaryResponse,
)
from app.services.activity_log import ActivityLogService
from app.utils.admin_auth import AdminUserDep

router = APIRouter(prefix="/admin/activity", tags=["Admin Activity"])


def get_activity_log_service(
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> ActivityLogService:
    return ActivityLogService(pool)


ActivityLogServiceDep = Annotated[ActivityLogService, Depends(get_activity_log_service)]


def activity_filters(
    actor_user_id: Annotated[int | None, Query(description="Кто сделал")] = None,
    company_id: Annotated[int | None, Query(description="Владелец объекта — компания")] = None,
    specialist_id: Annotated[
        int | None, Query(description="Владелец объекта — специалист")
    ] = None,
    entity_type: Annotated[str | None, Query(description="Тип объекта")] = None,
    entity_id: Annotated[int | None, Query(description="id объекта")] = None,
    action: Annotated[
        str | None,
        Query(
            max_length=500,
            description="Действие или несколько через запятую: `created,updated`",
        ),
    ] = None,
    actor_kind: Annotated[
        str | None, Query(description="Роль: company, specialist, admin, service, system")
    ] = None,
    source: Annotated[str | None, Query(description="Источник действия")] = None,
    job_id: Annotated[
        str | None,
        Query(
            max_length=64,
            description="Задача импорта: всё, что сделал один прогон catalog-importer",
        ),
    ] = None,
    date_from: Annotated[datetime | None, Query(description="С этого момента")] = None,
    date_to: Annotated[datetime | None, Query(description="До этого момента")] = None,
) -> dict:
    """Отбор ленты — один на ленту и на сводку, иначе числа над лентой
    разошлись бы с ней на первом новом фильтре."""
    actions = [a.strip() for a in (action or "").split(",") if a.strip()]
    return {
        "actor_user_id": actor_user_id,
        "company_id": company_id,
        "specialist_id": specialist_id,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "action": actions or None,
        "actor_kind": actor_kind,
        "source": source,
        "job_id": job_id,
        "date_from": date_from,
        "date_to": date_to,
    }


ActivityFiltersDep = Annotated[dict, Depends(activity_filters)]


@router.get(
    "",
    response_model=ActivityEventsResponse,
    summary="Лента действий пользователей и админов",
    description=(
        "Журнал действий с фильтрами. Пагинация — курсором по `(created_at, id)`: "
        "таблица append-only и растёт вечно, offset на ней перечитывал бы все "
        "предыдущие строки.\n\n"
        "`company_id` и `specialist_id` — владелец ОБЪЕКТА, а не автор действия. "
        "Правка товара админом «за компанию» попадает в историю этой компании, и "
        "именно так собирается история изменений по компании и по специалисту.\n\n"
        "`actor_user_id` — наоборот, автор действия: это фильтр «что делал вот "
        "этот администратор».\n\n"
        "Неизвестное значение фильтра даёт пустую выдачу, а не ошибку."
    ),
)
async def list_activity(
    service: ActivityLogServiceDep,
    current_user: AdminUserDep,
    filters: ActivityFiltersDep,
    cursor: Annotated[str | None, Query(description="Курсор следующей страницы")] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> ActivityEventsResponse:
    return await service.list_events(cursor=cursor, limit=limit, **filters)


@router.get(
    "/summary",
    response_model=ActivitySummaryResponse,
    summary="Числа к отбору ленты",
    description=(
        "Те же фильтры, что у ленты. Сколько событий всего и когда последнее, "
        "сколько каждого действия (без учёта фильтра по действию), кто и что "
        "менял. `owner` — имя компании, специалиста или автора, если отбор по "
        "ним: экран, открытый по ссылке, знает только номер."
    ),
)
async def activity_summary(
    service: ActivityLogServiceDep,
    current_user: AdminUserDep,
    filters: ActivityFiltersDep,
) -> ActivitySummaryResponse:
    return await service.summary(**filters)


@router.get(
    "/subjects",
    response_model=ActivitySubjectsResponse,
    summary="Поиск: чью историю смотреть",
    description=(
        "Компании и специалисты по названию, администраторы по почте и логину, "
        "до пяти в каждой группе, с числом действий за 30 дней. Удалённые "
        "профили в выдаче есть и помечены: журнал про них спрашивают."
    ),
)
async def search_activity_subjects(
    service: ActivityLogServiceDep,
    current_user: AdminUserDep,
    q: Annotated[str, Query(min_length=2, max_length=100, description="Часть имени")],
) -> ActivitySubjectsResponse:
    return await service.search_subjects(q)


@router.get(
    "/actors",
    response_model=ActivityActorsResponse,
    summary="Кто сколько сделал за период",
    description=(
        "Сводка по авторам действий: число событий и время последнего. "
        "Машинные акторы сгруппированы по `label` (`catalog-importer`, "
        "`appstore-connect`), у них нет строки в таблице пользователей.\n\n"
        "Это точка входа на экран «действия каждого администратора»: отсюда "
        "переход в ленту с фильтром `actor_user_id`."
    ),
)
async def list_activity_actors(
    service: ActivityLogServiceDep,
    current_user: AdminUserDep,
    date_from: Annotated[datetime | None, Query(description="С этого момента")] = None,
    date_to: Annotated[datetime | None, Query(description="До этого момента")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ActivityActorsResponse:
    return await service.list_actors(date_from=date_from, date_to=date_to, limit=limit)
