"""HTTP-клиент к сервису аналитики (services/analytics).

В БД `analytics` api-server не ходит: она принадлежит своему сервису, и только
он знает форму своих агрегатов. Смена схемы там не должна требовать
согласованного деплоя двух сервисов, а пароль от чужой БД — лежать здесь.

Цена решения, о которой надо помнить постоянно: **внутренний API аналитики прав
не проверяет и проверить не может**. Кому принадлежит товар, знает `mydb`,
которой там нет; ручка отвечает про любой переданный `entity_id`. Поэтому
список id всегда собирает вызывающий сервис (см. services/company_analytics.py),
а канал закрыт `X-Admin-Token` и внутренней сетью Docker.

Отчёт — не критичный путь: недоступная аналитика не должна ломать кабинет
целиком, поэтому сбой превращается в 503 с понятным текстом, а не в 500.
"""
import httpx
from fastapi import HTTPException, status

from app.config import settings
from app.utils.logging import get_logger

logger = get_logger("clients.analytics")

_client: httpx.AsyncClient | None = None


async def init_client() -> None:
    """Поднимает общий HTTP-клиент на время жизни приложения."""
    global _client
    if _client is not None:
        return
    _client = httpx.AsyncClient(
        base_url=settings.ANALYTICS_BASE_URL,
        timeout=settings.ANALYTICS_TIMEOUT,
        headers={"X-Admin-Token": settings.ADMIN_TOKEN},
    )


async def close_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
    _client = None


async def _post(path: str, payload: dict) -> dict:
    """POST в аналитику. Любой сбой связи — 503, не 500.

    POST, а не GET с query: тело несёт список entity_id, равный числу товаров
    компании. В строке запроса он упёрся бы в лимит длины URL у первого же
    крупного поставщика, и ручка ломалась бы ровно на тех, кому она нужнее.
    """
    if _client is None:
        await init_client()
    try:
        response = await _client.post(path, json=payload)
    except httpx.HTTPError as exc:
        logger.error("аналитика недоступна | path=%s error=%r", path, exc)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Аналитика временно недоступна",
        ) from exc

    if response.status_code >= 400:
        # Текст ошибки от сервиса аналитики наружу не отдаём: это её внутренние
        # формулировки про entity_type и сортировки, клиенту кабинета они
        # ничего не объясняют, а в лог попадают целиком.
        logger.error(
            "аналитика вернула ошибку | path=%s status=%s body=%s",
            path, response.status_code, response.text[:500],
        )
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Аналитика временно недоступна",
        )
    return response.json()


async def summary(
    *,
    date_from: str,
    date_to: str,
    entity_type: str,
    entity_ids: list[int],
    unique_action: str | None = None,
) -> dict:
    """Суммы за период по набору объектов одного типа."""
    return await _post("/internal/reports/summary", {
        "date_from": date_from,
        "date_to": date_to,
        "entity_type": entity_type,
        "entity_ids": entity_ids,
        "unique_action": unique_action or "",
    })


async def timeline(
    *, date_from: str, date_to: str, entity_type: str, entity_ids: list[int]
) -> list[dict]:
    """Те же числа по дням. Дни без событий не возвращаются."""
    data = await _post("/internal/reports/timeline", {
        "date_from": date_from,
        "date_to": date_to,
        "entity_type": entity_type,
        "entity_ids": entity_ids,
        "unique_action": "",
    })
    return data.get("days", [])


async def top(
    *,
    date_from: str,
    date_to: str,
    entity_type: str,
    entity_ids: list[int],
    sort: str,
    limit: int,
    min_card_impressions: int = 0,
    min_views: int = 0,
    min_video_impressions: int = 0,
) -> list[dict]:
    """Топ объектов внутри одного типа."""
    data = await _post("/internal/reports/top", {
        "date_from": date_from,
        "date_to": date_to,
        "entity_type": entity_type,
        "entity_ids": entity_ids,
        "unique_action": "",
        "sort": sort,
        "limit": limit,
        "min_card_impressions": min_card_impressions,
        "min_views": min_views,
        "min_video_impressions": min_video_impressions,
    })
    return data.get("items", [])


async def breakdown(
    *,
    date_from: str,
    date_to: str,
    entity_type: str,
    entity_ids: list[int],
    dimension: str,
    action: str = "",
) -> list[dict]:
    """Разрез по одному измерению: город, платформа, способ связи, канал шеринга.

    Измерение всегда одно, и это свойство таблицы, а не ограничение ручки:
    строки там складываются, а не перемножаются, поэтому пересечения («показы из
    Москвы на iOS») не существует — за ним пришлось бы идти в сырьё.

    Пустой `action` означает «все действия»: у города это и есть нужный вопрос,
    а у способа связи разрез по действию — сам ответ («раскрыли номер, но не
    позвонили»).
    """
    data = await _post("/internal/reports/breakdown", {
        "date_from": date_from,
        "date_to": date_to,
        "entity_type": entity_type,
        "entity_ids": entity_ids,
        "unique_action": "",
        "dimension": dimension,
        "action": action,
    })
    return data.get("rows", [])


async def installs(
    *,
    date_from: str,
    date_to: str,
    company_ids: list[int],
    with_rows: bool = False,
    limit: int = 100,
    offset: int = 0,
) -> dict:
    """Установки приложения по компаниям за период (postback AppMetrica).

    Единственный отчёт без entity_type и без списка entity_id: пустой
    `company_ids` означает «все компании», а не ошибку. Разница не техническая —
    в остальных отчётах список id и ЕСТЬ изоляция между компаниями (аналитика о
    владельцах не знает), а установки читает админ, которому нужна общая
    картина. Появится блок в кабинете компании — он обязан передавать сюда
    ровно один свой id.
    """
    return await _post("/internal/reports/installs", {
        "date_from": date_from,
        "date_to": date_to,
        "company_ids": company_ids,
        "with_rows": with_rows,
        "limit": limit,
        "offset": offset,
    })


async def live(
    *,
    window_seconds: int,
    entity_type: str = "",
    action: str = "",
    after_id: int = 0,
    recent: int = 100,
) -> dict:
    """Живой поток сырых событий за последние `window_seconds` секунд.

    Единственный отчёт, который читает не агрегаты, а саму таблицу `events`
    (почему это допущено — в заголовке services/analytics/internal/reports/
    live.go). Отладочный: за ним ходят раз в секунду со страницы
    `/admin/analytics-live`, пока проверяют, доезжают ли события из сборки
    приложения.

    Фильтра по entity_ids у него нет вовсе — он отвечает про весь поток сразу,
    поэтому звать его может только админская ручка. Кабинету компании его
    отдавать нельзя ни при каких условиях: изоляция между компаниями в этом
    API держится ровно на списке id, которого здесь не существует.
    """
    return await _post("/internal/reports/live", {
        "window_seconds": window_seconds,
        "entity_type": entity_type,
        "action": action,
        "after_id": after_id,
        "recent": recent,
    })


async def online_now(*, window_seconds: int, top: int = 10) -> dict:
    """Сколько устройств пользуется приложением прямо сейчас.

    Читает сырьё за окно в минуты — как и живой поток, и по той же причине:
    вопроса «кто в приложении сейчас» в дневном агрегате не существует, а час
    ещё не кончился. Окно с потолком в час.

    «Онлайн» здесь означает АКТИВНОСТЬ: устройство прислало событие. События
    «приложение открыто» мы не принимаем (см. шапку routers/analytics.py),
    поэтому человек, залипший на одном экране, в счёт не попадает. Экран
    обязан говорить это словами — число само по себе выглядит как присутствие.

    Ручка админская: фильтра по владельцу у отчёта нет вовсе, он про весь
    поток сразу, включая чужие device_id.
    """
    return await _post("/internal/reports/online/now", {
        "window_seconds": window_seconds,
        "top": top,
    })


async def online_history(*, date_from: str, date_to: str, with_hours: bool = True) -> dict:
    """Аудитория по дням и часам — из агрегата, а не из сырья.

    Дневной охват (DAU) не выводится из unique_daily ни при каком запросе: там
    уникальные считаются НА ОБЪЕКТ, и складывать их нельзя — зритель,
    открывший два товара, посчитан дважды. Поэтому у аудитории свои таблицы
    (миграция 026 сервиса аналитики), и читаются здесь именно они.

    `with_hours` отдельным флагом: часы это 24 строки на сутки, графику по дням
    за квартал они не нужны.
    """
    return await _post("/internal/reports/online/history", {
        "date_from": date_from,
        "date_to": date_to,
        "with_hours": with_hours,
    })
