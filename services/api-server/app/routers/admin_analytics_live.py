"""Живой поток событий аналитики — `GET /admin/analytics/live`.

Одна ручка, админская, отладочная. Отвечает на вопрос, которого нет ни в одном
дневном агрегате: **доехало ли событие, которое приложение отправило только
что** — и с чем именно оно доехало (action, source, attributes, вердикт
антинакрутки). Читает её страница `/admin/analytics-live` во frontend-next,
опрашивая раз в секунду, пока разработчик тыкает экраны в сборке.

Как и отчёт установок, это тонкая обёртка над внутренним API сервиса
аналитики (`POST /internal/reports/live`), потому что в БД `analytics`
api-server не ходит — см. app/clients/analytics.py. И ровно как там, join с
`mydb` живёт здесь: аналитика знает `entity_type` + `entity_id`, а как объект
называется, знает только эта сторона.

**Почему ручка обязана остаться админской.** Внутренний API аналитики прав не
проверяет и проверить не может; изоляция между компаниями во всех остальных
отчётах держится на списке `entity_ids`, который собирает вызывающий. У этого
отчёта такого списка нет вовсе — он про весь поток сразу, включая чужие товары
и чужих зрителей (device_id, user_id). Отдать его кабинету компании нельзя ни
под каким фильтром: фильтр здесь про удобство чтения, а не про права.

**Числа отсюда не сходятся с кабинетом, и это не баг.** Здесь сырьё как есть:
нагрузочные события (`is_load_test`) видны, незачтённые (`counted = false`)
видны, уникальные считаются простым `count(distinct)` за окно, а не по
правилам `unique_daily`. Смысл страницы в том, чтобы видеть всё, что доехало,
включая то, что агрегат сознательно выбросит.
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
logger = get_logger("routers.admin_analytics_live")

# Потолок окна — тот же час, что и на стороне аналитики (MaxLiveWindow в
# internal/reports/live.go). Продублирован, чтобы отказ был понятным здесь, а не
# приходил 503 «аналитика недоступна» из-за 400 на той стороне.
_MAX_WINDOW_SECONDS = 3600

# Потолок ленты — MaxLiveRecent там же.
_MAX_RECENT = 500

# Откуда брать подпись объекта: таблица и колонка с названием.
#
# `order` в карте нет намеренно: у заказа нет названия, только id, и подпись
# «Заказ №123» страница строит сама. `app` и `screen` тоже: у них entity_id
# синтетический (у `app` всегда 0, у `screen` — код из словаря продюсера), и
# искать их в `mydb` не по чему.
#
# Мягко удалённые объекты (`deleted_at`) сюда попадают наравне с живыми, без
# фильтра: событие про удалённый товар — это ровно то, что отладочная страница
# обязана показать, а не спрятать, оставив голый id.
_LABEL_SOURCES: dict[str, tuple[str, str]] = {
    "product": ("mydb.products", "name"),
    "company": ("mydb.companies", "name"),
    "specialist": ("mydb.specialists", "full_name"),
    "project": ("mydb.projects", "name"),
    "article": ("mydb.articles", "title"),
    "video_post": ("mydb.video_posts", "title"),
}


@router.get(
    "/admin/analytics/live",
    summary="Живой поток событий аналитики (сырьё, отладка)",
    description=(
        "Сводка, разрезы, посекундная гистограмма и лента последних событий за "
        "окно в несколько минут. Читает сырую таблицу событий, а не дневные "
        "агрегаты, поэтому числа не совпадают с кабинетом компании: сюда попадают "
        "нагрузочные и незачтённые события. `after_id` — курсор ленты: id "
        "последнего показанного события."
    ),
)
async def live_events(
    _: AdminUserDep,
    window_seconds: Annotated[
        int, Query(ge=1, le=_MAX_WINDOW_SECONDS, description="Глубина окна в секундах")
    ] = 300,
    entity_type: Annotated[str, Query(description="Фильтр по типу объекта; пусто — все")] = "",
    action: Annotated[str, Query(description="Фильтр по действию; пусто — все")] = "",
    after_id: Annotated[
        int, Query(ge=0, description="Отдать ленту только новее этого id; 0 — хвост окна")
    ] = 0,
    recent: Annotated[int, Query(ge=1, le=_MAX_RECENT, description="Длина ленты")] = 100,
    pool: asyncpg.Pool = Depends(get_db_pool),
) -> dict:
    """Прокси к живому отчёту аналитики, дополненный названиями объектов."""
    report = await analytics_client.live(
        window_seconds=window_seconds,
        entity_type=entity_type,
        action=action,
        after_id=after_id,
        recent=recent,
    )
    await _attach_labels(report, pool)
    return report


async def _attach_labels(report: dict, pool: asyncpg.Pool) -> None:
    """Дописать в строки отчёта название объекта из `mydb`.

    Сервис аналитики этого сделать не может: он о существовании `mydb` не знает
    и знать не должен (см. app/clients/analytics.py). Поэтому join здесь, где
    видны обе стороны: тип и id из отчёта, название из БД.

    Один запрос на тип объекта, а не на строку: в ленте до пятисот событий, и
    один и тот же товар в ней повторяется десятки раз — по нему как раз и идёт
    поток, который смотрят.

    Сбой БД отчёт не роняет: подписи — украшение, а сам факт «событие доехало»
    важнее его названия, и отдать поток без имён честнее, чем не отдать вовсе.
    Отсутствующий id тоже не ошибка: объект могли удалить после события —
    строка останется с голым id, и это правдивее выдуманного названия.
    """
    wanted: dict[str, set[int]] = {}
    for key in ("top_entities", "recent"):
        for row in report.get(key) or []:
            entity_type = row.get("entity_type")
            entity_id = row.get("entity_id")
            if entity_type in _LABEL_SOURCES and entity_id:
                wanted.setdefault(entity_type, set()).add(int(entity_id))
    if not wanted:
        return

    labels: dict[str, dict[int, str]] = {}
    for entity_type, ids in wanted.items():
        table, column = _LABEL_SOURCES[entity_type]
        try:
            rows = await pool.fetch(
                f"SELECT id, {column} AS label FROM {table} WHERE id = ANY($1::bigint[])",
                sorted(ids),
            )
        except Exception as e:  # noqa: BLE001 — см. докстринг: поток важнее подписей
            logger.error("не удалось получить названия %s для живого отчёта: %r", entity_type, e)
            continue
        labels[entity_type] = {r["id"]: r["label"] for r in rows if r["label"]}

    for key in ("top_entities", "recent"):
        for row in report.get(key) or []:
            by_id = labels.get(row.get("entity_type"))
            row["entity_label"] = by_id.get(row.get("entity_id")) if by_id else None
