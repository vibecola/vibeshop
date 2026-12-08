"""Кабинет аналитики компании.

Три экрана: сводка с воронкой, график по дням, топ товаров. Числа приезжают из
сервиса аналитики по HTTP (`app/clients/analytics.py`) — в его БД api-server не
ходит.

Права проверяются ЗДЕСЬ и только здесь: внутренний API аналитики отвечает про
любой `entity_id`, а кому принадлежит товар, знает только `mydb`. Поэтому в
аналитику уезжает уже готовый список id, собранный по `company_id` после
проверки владельца.

Списочных ручек это не нарушает: аналитика — не каталог, Typesense такие данные
не индексирует и индексировать не должен.
"""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.database import get_db_pool
from app.models.company_analytics import (
    BreakdownResponse,
    CompanyOverviewResponse,
    CompanyProductsResponse,
    CompanyTimelineResponse,
    CompanyVideosResponse,
    ProductAnalyticsResponse,
    ProductTimelineResponse,
    VideoAnalyticsResponse,
    VideoTimelineResponse,
)
from app.repositories.company_analytics import CompanyAnalyticsRepository
from app.services.company_analytics import (
    BREAKDOWN_DIMENSIONS,
    PRODUCT_SORTS,
    SCOPES,
    VIDEO_SORTS,
    CompanyAnalyticsService,
)
from app.utils import security

router = APIRouter(tags=["Аналитика компании"])


def get_service(pool=Depends(get_db_pool)) -> CompanyAnalyticsService:
    return CompanyAnalyticsService(CompanyAnalyticsRepository(pool))


ServiceDep = Annotated[CompanyAnalyticsService, Depends(get_service)]

# Период задаётся датами, а не «за 30 дней»: экран должен уметь показать
# конкретный месяц, а относительный период клиент вычислит сам.
DateFrom = Annotated[
    date | None, Query(description="Начало периода (по умолчанию — 30 дней назад)")
]
DateTo = Annotated[date | None, Query(description="Конец периода (по умолчанию — сегодня)")]


@router.get(
    "/companies/{company_id}/analytics/overview",
    response_model=CompanyOverviewResponse,
    summary="Сводка и воронка компании за период",
)
async def get_overview(
    company_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    # Literal, а не str: опечатка в значении должна быть отказом, а не молчаливым
    # ответом без блока сравнения — на экране это выглядело бы как «данных нет».
    compare: Annotated[
        Literal["previous"] | None,
        Query(description=(
            "`previous` — добавить блок `previous` с теми же числами за "
            "предыдущий период такой же длины. Считается на сервере, чтобы два "
            "периода не разъехались; по умолчанию не считается вовсе"
        )),
    ] = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_overview(
        company_id, current_user, period, compare=compare == "previous"
    )


@router.get(
    "/companies/{company_id}/analytics/timeline",
    response_model=CompanyTimelineResponse,
    summary="График по дням",
)
async def get_timeline(
    company_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    scope: Annotated[str, Query(description=f"Разрез: {', '.join(SCOPES)}")] = "profile",
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_timeline(company_id, current_user, period, scope)


@router.get(
    "/companies/{company_id}/analytics/products",
    response_model=CompanyProductsResponse,
    summary="Топ товаров и точки обрыва воронки",
)
async def get_products(
    company_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Annotated[
        str,
        Query(description=(
            f"Сортировка ({', '.join(PRODUCT_SORTS)}): "
            "views/card_impressions/add_to_cart — топ; "
            "ctr — лучшая доля открытий; "
            "low_ctr — показывают, но не открывают (проблема в обложке и цене); "
            "low_cart — открывают, но не кладут в корзину (проблема в карточке); "
            "unseen — товары каталога, которых за период не показали ни разу"
        )),
    ] = "views",
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    # Страница режется у нас: ручка аналитики offset не умеет. Потолка у
    # смещения нет — список конечен и его длина возвращается в `total`.
    offset: Annotated[int, Query(ge=0, description="Смещение страницы")] = 0,
    # Поиск идёт по `mydb`: в аналитике нет ни названий, ни артикулов. Длина
    # ограничена, потому что строка уезжает в LIKE — искать по абзацу текста
    # незачем, а стоит это полного прохода по каталогу.
    q: Annotated[
        str | None,
        Query(
            max_length=100,
            description="Поиск по названию и артикулу; фильтрует до подсчёта",
        ),
    ] = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_products(
        company_id, current_user, period, sort, limit,
        offset=offset, q=(q or "").strip() or None,
    )


# Пути с {product_id} объявлены ПОСЛЕ статического `/analytics/products`:
# FastAPI разбирает маршруты по порядку объявления. Сегодня конфликта нет
# (параметр целочисленный), но если ключом однажды станет строковый ref, обратный
# порядок увёл бы список товаров в ручку одного товара — молча.
@router.get(
    "/companies/{company_id}/analytics/products/{product_id}",
    response_model=ProductAnalyticsResponse,
    summary="Аналитика одного товара",
)
async def get_product(
    company_id: int,
    product_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    # Literal, как и у сводки: опечатка должна быть отказом, а не ответом без
    # блока сравнения — на экране это выглядело бы как «сравнивать не с чем».
    compare: Annotated[
        Literal["previous"] | None,
        Query(description=(
            "`previous` — добавить блок `previous` с итогами товара за "
            "предыдущий период такой же длины. Считается на сервере, чтобы два "
            "периода не разъехались; по умолчанию не считается вовсе"
        )),
    ] = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_product(
        company_id, current_user, product_id, period, compare=compare == "previous"
    )


@router.get(
    "/companies/{company_id}/analytics/products/{product_id}/timeline",
    response_model=ProductTimelineResponse,
    summary="График по одному товару",
)
async def get_product_timeline(
    company_id: int,
    product_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_product_timeline(company_id, current_user, product_id, period)


@router.get(
    "/companies/{company_id}/analytics/videos",
    response_model=CompanyVideosResponse,
    summary="Список роликов компании с числами",
)
async def get_videos(
    company_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Annotated[
        str,
        Query(description=(
            f"Сортировка ({', '.join(VIDEO_SORTS)}). "
            "views — досмотры (витринные просмотры), а не открытия карточки; "
            "video_impressions — запуски плеера; "
            "retention — доля досмотров от запусков"
        )),
    ] = "views",
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_videos(company_id, current_user, period, sort, limit)


@router.get(
    "/companies/{company_id}/analytics/videos/{video_post_id}",
    response_model=VideoAnalyticsResponse,
    summary="Аналитика одного ролика и кривая удержания",
)
async def get_video(
    company_id: int,
    video_post_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_video(company_id, current_user, video_post_id, period)


@router.get(
    "/companies/{company_id}/analytics/videos/{video_post_id}/timeline",
    response_model=VideoTimelineResponse,
    summary="График по одному ролику",
)
async def get_video_timeline(
    company_id: int,
    video_post_id: int,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_video_timeline(company_id, current_user, video_post_id, period)


@router.get(
    "/companies/{company_id}/analytics/breakdown",
    response_model=BreakdownResponse,
    summary="Разрез по городу, платформе или способу связи",
)
async def get_breakdown(
    company_id: int,
    service: ServiceDep,
    dimension: Annotated[
        str,
        Query(description=(
            f"Измерение: {', '.join(BREAKDOWN_DIMENSIONS)}. "
            "Пересечений измерений не существует — в агрегате они складываются, "
            "а не перемножаются"
        )),
    ] = "city",
    scope: Annotated[str, Query(description=f"Объекты: {', '.join(SCOPES)}")] = "profile",
    action: Annotated[
        str | None,
        Query(description="Одно действие вместо всех (например, contacts_click)"),
    ] = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_breakdown(
        company_id, current_user, period, dimension, scope, action
    )
