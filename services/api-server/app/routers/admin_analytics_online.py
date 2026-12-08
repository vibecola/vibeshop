"""Аудитория приложения — `GET /admin/analytics/online` и `.../online/history`.

Две ручки, обе админские, обе тонкие обёртки над внутренним API сервиса
аналитики (в БД `analytics` api-server не ходит — см. app/clients/analytics.py).
Отвечают на вопрос, которого до сих пор не было нигде: **сколько людей
пользуется приложением** — сейчас, вчера и в какие часы.

Почему его нельзя было задать раньше. Дневные агрегаты аналитики считают
уникальных НА ОБЪЕКТ (`unique_daily`, PK включает `entity_id`), а уникальных по
объектам складывать нельзя: человек, открывший два товара, посчитан дважды. То
есть «аудитория» из существующих таблиц не выводится ни одним запросом. Отсюда
отдельный агрегат (миграция 026 сервиса аналитики) и эти две ручки.

**Ручек две, потому что источника два.** `online` читает сырьё за окно в
минуты — третье и последнее исключение из правила «отчёты читают агрегаты»,
рядом с живым потоком и установками. `online/history` читает агрегат, и туда
можно спрашивать квартал. Одна ручка с параметром рано или поздно получила бы
«покажи за квартал» по сырью.

**Почему они обязаны остаться админскими.** Ровно та же причина, что у живого
потока: внутренний API аналитики прав не проверяет, а изоляция между компаниями
во всех остальных отчётах держится на списке `entity_ids`, который собирает
вызывающий. Здесь такого списка нет вовсе — отчёт про весь поток сразу, включая
чужие устройства. Кабинету компании его отдавать нельзя ни под каким фильтром.

**Что число означает.** «Онлайн» здесь это присутствие: устройство за окно
прислало событие аналитики ИЛИ любой запрос с `X-Device-Id` (пинг присутствия,
services/app_activity.py → `analytics:app_activity` → миграция 028 сервиса
аналитики). Событий «приложение открыто» и «сессия закончилась» мы по-прежнему
не принимаем (см. шапку routers/analytics.py) — они и не нужны: сессии и время в
приложении сервис аналитики склеивает из тех же минут (пауза дольше получаса —
новая сессия). Веб не попадает вовсе — ни событий, ни `X-Device-Id` сайт не
шлёт. Страница `/admin/app-audience` пишет это рядом с числами, а не прячет в
код. Аккаунты (регистрации, входы) — соседняя ручка
`admin_analytics_accounts.py`, по `customer.*`.

Единственное, что добавляет эта сторона к отчёту, — названия городов:
справочник живёт в `mydb`, которой сервис аналитики не видит и видеть не
должен. Тот же join, что `_attach_labels` делает для живого потока и
`_attach_companies` для установок.
"""
from __future__ import annotations

from typing import Annotated

import asyncpg
from fastapi import APIRouter, Depends, Query

from app.clients import analytics as analytics_client
from app.database import get_db_pool
from app.utils.admin_auth import AdminUserDep
from app.utils.logging import get_logger

router = APIRouter(tags=["Admin Analytics"])
logger = get_logger("routers.admin_analytics_online")

# Потолки продублированы с той стороны (reports.MaxOnlineWindow и
# MaxHistoryDays): отказ должен быть понятным здесь, а не приезжать кабинету
# как 503 из-за 400 на стороне аналитики.
_MAX_WINDOW_SECONDS = 3600
_MIN_WINDOW_SECONDS = 60
_MAX_TOP = 50
_MAX_PERIOD_DAYS = 400

# Разрез, значения которого — id городов. Остальные (`platform`, `app_version`)
# несут значение как есть: платформа сама себе подпись, а версия сборки это
# строка от клиента, и «переводить» её нечем.
_CITY_DIMENSION = "city"


@router.get(
    "/admin/analytics/online",
    summary="Сколько устройств в приложении прямо сейчас",
    description=(
        "Устройства, авторизованные и анонимы за окно в несколько минут, разрезы "
        "по платформе, городу и версии сборки, плюс поминутная искра за час. "
        "Читает сырьё, а не дневные агрегаты: вопрос «кто в приложении сейчас» в "
        "агрегате не существует. Это активность, а не присутствие — устройство, "
        "не приславшее ни одного события за окно, в счёт не попадает."
    ),
)
async def online_now(
    _: AdminUserDep,
    window_seconds: Annotated[
        int,
        Query(
            ge=_MIN_WINDOW_SECONDS,
            le=_MAX_WINDOW_SECONDS,
            description="Сколько секунд назад считать устройство онлайн",
        ),
    ] = 900,
    top: Annotated[int, Query(ge=1, le=_MAX_TOP, description="Длина каждого разреза")] = 10,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Прокси к отчёту «сейчас», дополненный названиями городов."""
    report = await analytics_client.online_now(window_seconds=window_seconds, top=top)
    await _attach_city_names(pool, report.get("by_city"))
    return report


@router.get(
    "/admin/analytics/online/history",
    summary="Аудитория приложения по дням и часам",
    description=(
        "Дневной охват (DAU), пик одновременных, скользящие WAU и MAU, часы для "
        "тепловой карты и разрезы за период. Читает агрегат, поэтому период может "
        "быть длинным. Пустое поле означает «не считали», а не ноль."
    ),
)
async def online_history(
    _: AdminUserDep,
    date_from: Annotated[str, Query(description="Начало периода, ГГГГ-ММ-ДД (МСК)")],
    date_to: Annotated[str, Query(description="Конец периода включительно, ГГГГ-ММ-ДД (МСК)")],
    with_hours: Annotated[
        bool, Query(description="Вернуть почасовые строки для тепловой карты")
    ] = True,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Прокси к истории аудитории, дополненный названиями городов."""
    report = await analytics_client.online_history(
        date_from=date_from, date_to=date_to, with_hours=with_hours
    )
    city_rows = [
        row for row in (report.get("by") or []) if row.get("dimension") == _CITY_DIMENSION
    ]
    await _attach_city_names(pool, city_rows)
    return report


async def _attach_city_names(pool: asyncpg.Pool, rows: list[dict] | None) -> None:
    """Дописать в строки разреза название города из `mydb`.

    Сервис аналитики этого сделать не может: справочник городов живёт здесь, а
    он о `mydb` не знает и знать не должен. Поэтому join на этой стороне, где
    видны обе: id из отчёта, название из базы.

    Один запрос на весь разрез, а не на строку. Сбой БД отчёт не роняет —
    числа важнее подписей, и таблица с голыми id честнее пустого экрана.
    Неизвестный id тоже не ошибка: город могли удалить из справочника, а
    события с ним остались, и `None` в подписи правдивее выдуманного названия.

    Значение `other` — не id: так помечаются события, у которых города нет
    вовсе. Искать его в справочнике нечего.
    """
    if not rows:
        return

    ids: set[int] = set()
    for row in rows:
        value = row.get("value")
        if isinstance(value, str) and value.isdigit():
            ids.add(int(value))

    names: dict[int, str] = {}
    # Запрос только если есть что искать; поле city_name проставляется в любом
    # случае — клиенту не должно быть разницы между «города не нашли» и
    # «искать было нечего», иначе на экране появятся два разных пустых места.
    if ids:
        try:
            found = await pool.fetch(
                "SELECT id, name FROM mydb.cities WHERE id = ANY($1::bigint[])", sorted(ids)
            )
            names = {r["id"]: r["name"] for r in found if r["name"]}
        except Exception as e:  # noqa: BLE001 — см. докстринг: числа важнее подписей
            logger.error("не удалось получить названия городов для отчёта аудитории: %r", e)

    for row in rows:
        value = row.get("value")
        row["city_name"] = names.get(int(value)) if isinstance(value, str) and value.isdigit() else None
