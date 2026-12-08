"""Запись в журнал действий: один вызов на бизнес-операцию.

Точка записи — операция, а не HTTP-запрос. Поэтому `finalize` импорта на 19 000
строк даёт одно событие со счётчиками, а не 19 000 строк журнала, и поэтому же
middleware на все мутирующие запросы журнал не заменяет: он знал бы метод и
путь, но не объект, не владельца и не то, что именно изменилось.

`source`, `ip` и `user_agent` вызывающий код не передаёт — они приезжают из
`request_context`. Довод тот же, что у ntfy-алертов: тащить `Request` через
полторы сотни вызовов ради трёх полей значит менять сервисы вместо того, чтобы
решать задачу. Передать их явно всё ещё можно — ровно там, где запроса нет
(фоновый цикл) или где он есть, а сессии ещё нет (неудачный вход).
"""
from typing import Any

import asyncpg

from app.models.activity import (
    ActivityAction,
    ActivityActorKind,
    ActivityEntity,
    ActivitySource,
)
from app.repositories.activity import ActivityRepository
from app.repositories.activity_log import ActivityLogRepository
from app.utils import request_context
from app.utils.logging import get_logger

logger = get_logger("services.activity")

# Роль из сессии → источник действия. Неизвестная роль остаётся `web`: это
# по-прежнему человек в браузере, и врать про `system` хуже, чем сказать общее.
_ROLE_SOURCES = {
    ActivityActorKind.COMPANY: ActivitySource.COMPANY,
    ActivityActorKind.SPECIALIST: ActivitySource.SPECIALIST,
    ActivityActorKind.ADMIN: ActivitySource.ADMIN,
}

# Машинный актор → источник по умолчанию.
_MACHINE_SOURCES = {
    ActivityActorKind.SERVICE: ActivitySource.INTERNAL,
    ActivityActorKind.INTERNAL: ActivitySource.INTERNAL,
    ActivityActorKind.SYSTEM: ActivitySource.SYSTEM,
}


# Машинные роли: для них актор-человек из контекста заведомо не подходит.
_MACHINE_KINDS = frozenset({
    ActivityActorKind.SERVICE,
    ActivityActorKind.INTERNAL,
    ActivityActorKind.SYSTEM,
})


def context_actor_id() -> int | None:
    """id пользователя текущего запроса, если он есть."""
    actor = request_context.get_actor()
    return actor.get("id") if actor else None


def resolve_source(
    source: ActivitySource | str | None,
    actor_kind: ActivityActorKind | str | None,
) -> str:
    """Откуда пришло действие: явное значение, иначе роль из сессии, иначе фон."""
    if source:
        return str(source)
    actor = request_context.get_actor()
    if actor:
        role = str(actor.get("user_type") or actor.get("role") or "").lower()
        return str(_ROLE_SOURCES.get(role, ActivitySource.WEB))
    if actor_kind:
        return str(_MACHINE_SOURCES.get(str(actor_kind), ActivitySource.SYSTEM))
    return str(ActivitySource.SYSTEM)


async def record_user_activity(
    pool: asyncpg.Pool,
    *,
    action: ActivityAction | str,
    entity_type: ActivityEntity | str,
    entity_id: int | None = None,
    actor_user_id: int | None = None,
    company_id: int | None = None,
    specialist_id: int | None = None,
    actor_kind: ActivityActorKind | str | None = None,
    actor_label: str | None = None,
    source: ActivitySource | str | None = None,
    metadata: dict[str, Any] | None = None,
    ip: str | None = None,
    user_agent: str | None = None,
) -> None:
    """Записать событие, не ломая основную бизнес-операцию при сбое журнала.

    `company_id`/`specialist_id` — владелец ОБЪЕКТА, а не профиль актора: без
    этого правка чужого проекта админом не попадает в историю специалиста, а
    именно за ней в журнал и приходят. Не переданы — подставится собственный
    профиль актора (самообслуживание), см. `ActivityRepository`.

    `actor_user_id` тоже можно не передавать: он берётся из сессии текущего
    запроса. Половина админских методов (`set_verified`, `set_priority`,
    `replace_contacts`, филиалы) пользователя вообще не получает, и протаскивать
    его через их сигнатуры ради журнала значило бы менять роутеры под логирование.
    Для машинного актора контекст не спрашивается — там `actor_kind` сказан явно.
    """
    if actor_user_id is None and str(actor_kind) not in _MACHINE_KINDS:
        actor_user_id = context_actor_id()
    if ip is None or user_agent is None:
        context_ip, context_user_agent = request_context.get_client()
        ip = ip if ip is not None else context_ip
        user_agent = user_agent if user_agent is not None else context_user_agent
    try:
        await ActivityRepository(pool).record_user_event(
            action=str(action),
            entity_type=str(entity_type),
            entity_id=entity_id,
            actor_user_id=actor_user_id,
            company_id=company_id,
            specialist_id=specialist_id,
            actor_kind=str(actor_kind) if actor_kind else None,
            actor_label=actor_label,
            source=resolve_source(source, actor_kind),
            metadata=metadata,
            ip=ip,
            user_agent=user_agent,
        )
    except Exception:
        logger.exception(
            "Failed to record user activity | actor_user_id=%s action=%s "
            "entity_type=%s entity_id=%s",
            actor_user_id,
            action,
            entity_type,
            entity_id,
        )


async def record_activity_events(pool: asyncpg.Pool, events: list[dict[str, Any]]) -> None:
    """Пачка машинных событий одним запросом, с тем же обещанием: сбой журнала
    не ломает операцию, которую он описывает.

    Контекст запроса здесь не читается вовсе. Пачками пишет только импорт, а у
    него нет ни сессии, ни человека за запросом: всё, что нужно событию,
    вызывающий код передаёт в нём самом.
    """
    if not events:
        return
    try:
        await ActivityRepository(pool).record_events(events)
    except Exception:
        logger.exception(
            "Failed to record activity batch | events=%d first_action=%s",
            len(events),
            events[0].get("action"),
        )


async def count_job_events(pool: asyncpg.Pool, company_id: int, job_id: str) -> dict[str, int]:
    """Сколько событий каждого вида записал прогон импорта. Пустой ответ при
    сбое: отчёт о задаче без этих чисел лучше, чем без отчёта."""
    try:
        return await ActivityLogRepository(pool).count_job_events(company_id, job_id)
    except Exception:
        logger.exception("Failed to count import job events | job_id=%s", job_id)
        return {}
