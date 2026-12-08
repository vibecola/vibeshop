"""Кабинет аналитики специалиста: визитка и портфолио.

Шесть ручек: сводка с двумя воронками, график по дням, список работ, работа и её
график, разрезы. Числа приезжают из сервиса аналитики по HTTP
(`app/clients/analytics.py`) — в его БД api-server не ходит.

Права проверяются в сервисе и только там: внутренний API аналитики отвечает про
любой `entity_id`, а кому принадлежит проект, знает только `mydb`. Поэтому в
аналитику уезжает уже готовый список id, собранный по `specialist_id` после
проверки владельца.

**Почему `me` — отдельный маршрут, а не значение параметра.** Кабинет всегда
спрашивает про себя, и путь `/specialists/me/analytics/...` избавляет его от
похода за собственным id перед каждым отчётом. Числовой вариант остаётся ради
админа: тот открывает чужую карточку, и `me` для него не значит ничего.

Списочных ручек это не нарушает: аналитика — не каталог, Typesense такие данные
не индексирует и индексировать не должен.
"""
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Path, Query

from app.database import get_db_pool
from app.models.content_analytics import (
    ArticleAnalyticsResponse,
    ArticlesResponse,
    VideoContentAnalyticsResponse,
    VideosResponse,
)
from app.models.projects import ProjectType
from app.models.specialist_analytics import (
    ProjectAnalyticsResponse,
    ProjectTimelineResponse,
    SpecialistBreakdownResponse,
    SpecialistOverviewResponse,
    SpecialistProjectsResponse,
    SpecialistTimelineResponse,
)
from app.repositories.content_analytics import ContentAnalyticsRepository
from app.repositories.specialist_analytics import SpecialistAnalyticsRepository
from app.services.content_analytics import (
    ARTICLE_SORTS,
    VIDEO_SORTS,
    ContentAnalyticsService,
)
from app.services.specialist_analytics import (
    BREAKDOWN_DIMENSIONS,
    PROJECT_SORTS,
    SCOPES,
    SpecialistAnalyticsService,
)
from app.utils import security

router = APIRouter(tags=["Аналитика специалиста"])


def get_service(pool=Depends(get_db_pool)) -> SpecialistAnalyticsService:
    # Сервис контента передаётся явно, а не собирается внутри: так видно, что
    # статьи и ролики кабинета считает тот же код, что админский экран.
    return SpecialistAnalyticsService(
        SpecialistAnalyticsRepository(pool),
        ContentAnalyticsService(ContentAnalyticsRepository(pool)),
    )


ServiceDep = Annotated[SpecialistAnalyticsService, Depends(get_service)]

# Период задаётся датами, а не «за 30 дней»: экран должен уметь показать
# конкретный месяц, а относительный период клиент вычислит сам.
DateFrom = Annotated[
    date | None, Query(description="Начало периода (по умолчанию — 30 дней назад)")
]
DateTo = Annotated[date | None, Query(description="Конец периода (по умолчанию — сегодня)")]

# Literal, а не str: опечатка в значении должна быть отказом, а не молчаливым
# ответом без блока сравнения — на экране это выглядело бы как «данных нет».
Compare = Annotated[
    Literal["previous"] | None,
    Query(description=(
        "`previous` — добавить блок `previous` с теми же числами за предыдущий "
        "период такой же длины. Считается на сервере, чтобы два периода не "
        "разъехались; по умолчанию не считается вовсе"
    )),
]

# id карточки в пути. `me` разбирается отдельной веткой ниже, потому что это не
# число: смешав их в одном параметре, мы получили бы `str` в сигнатуре и разбор
# «а вдруг это число» в каждой ручке.
SpecialistId = Annotated[int, Path(ge=1, description="id карточки специалиста")]


async def _resolve(
    service: SpecialistAnalyticsService,
    specialist_id: int | None,
    current_user: dict,
) -> int:
    """id карточки: из пути или из сессии, если пришли на `/specialists/me/...`."""
    if specialist_id is not None:
        return specialist_id
    return await service.resolve_own_specialist_id(current_user)


# --------------------------------------------------------------------------- #
# Сводка
# --------------------------------------------------------------------------- #

async def _overview(
    service: SpecialistAnalyticsService,
    specialist_id: int | None,
    date_from: date | None,
    date_to: date | None,
    compare: str | None,
    current_user: dict,
) -> SpecialistOverviewResponse:
    resolved = await _resolve(service, specialist_id, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_overview(
        resolved, current_user, period, compare=compare == "previous"
    )


@router.get(
    "/specialists/me/analytics/overview",
    response_model=SpecialistOverviewResponse,
    summary="Сводка специалиста за период: визитка и портфолио",
)
async def get_my_overview(
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    compare: Compare = None,
    current_user: dict = Depends(security.get_current_user),
):
    return await _overview(service, None, date_from, date_to, compare, current_user)


@router.get(
    "/specialists/{specialist_id}/analytics/overview",
    response_model=SpecialistOverviewResponse,
    summary="То же про конкретную карточку — для владельца и админа",
)
async def get_overview(
    specialist_id: SpecialistId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    compare: Compare = None,
    current_user: dict = Depends(security.get_current_user),
):
    return await _overview(
        service, specialist_id, date_from, date_to, compare, current_user
    )


# --------------------------------------------------------------------------- #
# График
# --------------------------------------------------------------------------- #

Scope = Annotated[
    str,
    Query(description=(
        f"Разрез: {', '.join(SCOPES)}. `profile` — сама карточка специалиста, "
        "`projects` — всё портфолио одним рядом; разложить его обратно по "
        "работам нельзя, для этого есть список. "
        "`projects_with_products` — только работы с привязанными товарами "
        "(«сборный интерьер»), `projects_without_products` — только те, где "
        "товаров нет"
    )),
]


@router.get(
    "/specialists/me/analytics/timeline",
    response_model=SpecialistTimelineResponse,
    summary="График по дням",
)
async def get_my_timeline(
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    scope: Scope = "profile",
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_timeline(resolved, current_user, period, scope)


@router.get(
    "/specialists/{specialist_id}/analytics/timeline",
    response_model=SpecialistTimelineResponse,
    summary="График по дням для конкретной карточки",
)
async def get_timeline(
    specialist_id: SpecialistId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    scope: Scope = "profile",
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_timeline(specialist_id, current_user, period, scope)


# --------------------------------------------------------------------------- #
# Список работ
# --------------------------------------------------------------------------- #

Sort = Annotated[
    str,
    Query(description=(
        f"Сортировка ({', '.join(PROJECT_SORTS)}): "
        "views/card_impressions — топ; "
        "ctr — лучшая доля открытий; "
        "low_ctr — показывают, но не открывают (дело в обложке и названии); "
        "unseen — работы, которых за период не показали ни разу"
    )),
]
# Поиск идёт по `mydb`: в аналитике нет ни названий, ни типов. Длина ограничена,
# потому что строка уезжает в ILIKE — искать по абзацу текста незачем, а стоит
# это полного прохода по портфолио.
SearchQuery = Annotated[
    str | None,
    Query(max_length=100, description="Поиск по названию; фильтрует до подсчёта"),
]
IncludeIdeas = Annotated[
    bool,
    Query(description=(
        "Добавить идеи. По умолчанию нет: идеи — соседний раздел кабинета со "
        "своим экраном, и в числах портфолио они выглядели бы как чужие показы"
    )),
]
ProjectTypeFilter = Annotated[
    ProjectType | None,
    Query(description="Только работы одного типа: дизайн-проект, архитектура, ландшафт"),
]


async def _projects(
    service: SpecialistAnalyticsService,
    specialist_id: int | None,
    date_from: date | None,
    date_to: date | None,
    sort: str,
    limit: int,
    offset: int,
    q: str | None,
    include_ideas: bool,
    project_type: ProjectType | None,
    current_user: dict,
) -> SpecialistProjectsResponse:
    resolved = await _resolve(service, specialist_id, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_projects(
        resolved, current_user, period, sort, limit,
        offset=offset,
        q=(q or "").strip() or None,
        include_ideas=include_ideas,
        project_type=project_type.value if project_type else None,
    )


@router.get(
    "/specialists/me/analytics/projects",
    response_model=SpecialistProjectsResponse,
    summary="Работы портфолио с числами",
)
async def get_my_projects(
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Sort = "views",
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    # Страница режется у нас: ручка аналитики offset не умеет. Потолка у
    # смещения нет — список конечен, и его длина возвращается в `total`.
    offset: Annotated[int, Query(ge=0, description="Смещение страницы")] = 0,
    q: SearchQuery = None,
    include_ideas: IncludeIdeas = False,
    project_type: ProjectTypeFilter = None,
    current_user: dict = Depends(security.get_current_user),
):
    return await _projects(
        service, None, date_from, date_to, sort, limit, offset, q,
        include_ideas, project_type, current_user,
    )


@router.get(
    "/specialists/{specialist_id}/analytics/projects",
    response_model=SpecialistProjectsResponse,
    summary="Работы конкретной карточки",
)
async def get_projects(
    specialist_id: SpecialistId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: Sort = "views",
    limit: Annotated[int, Query(ge=1, le=200)] = 20,
    offset: Annotated[int, Query(ge=0, description="Смещение страницы")] = 0,
    q: SearchQuery = None,
    include_ideas: IncludeIdeas = False,
    project_type: ProjectTypeFilter = None,
    current_user: dict = Depends(security.get_current_user),
):
    return await _projects(
        service, specialist_id, date_from, date_to, sort, limit, offset, q,
        include_ideas, project_type, current_user,
    )


# --------------------------------------------------------------------------- #
# Одна работа
#
# Пути с {project_id} объявлены ПОСЛЕ статического `/analytics/projects`:
# FastAPI разбирает маршруты по порядку объявления. Сегодня конфликта нет
# (параметр целочисленный), но если ключом однажды станет строковый слаг,
# обратный порядок увёл бы список работ в ручку одной работы — молча.
# --------------------------------------------------------------------------- #

ProjectId = Annotated[int, Path(ge=1)]


@router.get(
    "/specialists/me/analytics/projects/{project_id}",
    response_model=ProjectAnalyticsResponse,
    summary="Одна работа: итоги, место среди своих, товары интерьера",
)
async def get_my_project(
    project_id: ProjectId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    compare: Compare = None,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_project(
        resolved, current_user, project_id, period, compare=compare == "previous"
    )


@router.get(
    "/specialists/me/analytics/projects/{project_id}/timeline",
    response_model=ProjectTimelineResponse,
    summary="График по одной работе",
)
async def get_my_project_timeline(
    project_id: ProjectId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_project_timeline(resolved, current_user, project_id, period)


@router.get(
    "/specialists/{specialist_id}/analytics/projects/{project_id}",
    response_model=ProjectAnalyticsResponse,
    summary="Одна работа конкретной карточки",
)
async def get_project(
    specialist_id: SpecialistId,
    project_id: ProjectId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    compare: Compare = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_project(
        specialist_id, current_user, project_id, period, compare=compare == "previous"
    )


@router.get(
    "/specialists/{specialist_id}/analytics/projects/{project_id}/timeline",
    response_model=ProjectTimelineResponse,
    summary="График по одной работе конкретной карточки",
)
async def get_project_timeline(
    specialist_id: SpecialistId,
    project_id: ProjectId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_project_timeline(
        specialist_id, current_user, project_id, period
    )


# --------------------------------------------------------------------------- #
# Разрезы
# --------------------------------------------------------------------------- #

Dimension = Annotated[
    str,
    Query(description=(
        f"Измерение: {', '.join(BREAKDOWN_DIMENSIONS)}. "
        "Пересечений измерений не существует — в агрегате они складываются, "
        "а не перемножаются"
    )),
]
ActionFilter = Annotated[
    str | None,
    Query(description="Одно действие вместо всех (например, contacts_click)"),
]


@router.get(
    "/specialists/me/analytics/breakdown",
    response_model=SpecialistBreakdownResponse,
    summary="Разрез по городу, платформе или способу связи",
)
async def get_my_breakdown(
    service: ServiceDep,
    dimension: Dimension = "city",
    scope: Scope = "profile",
    action: ActionFilter = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_breakdown(
        resolved, current_user, period, dimension, scope, action
    )


@router.get(
    "/specialists/{specialist_id}/analytics/breakdown",
    response_model=SpecialistBreakdownResponse,
    summary="Разрез для конкретной карточки",
)
async def get_breakdown(
    specialist_id: SpecialistId,
    service: ServiceDep,
    dimension: Dimension = "city",
    scope: Scope = "profile",
    action: ActionFilter = None,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_breakdown(
        specialist_id, current_user, period, dimension, scope, action
    )


# --------------------------------------------------------------------------- #
# Статьи и ролики
#
# Восемь ручек на четыре вопроса: список статей, одна статья, список роликов,
# один ролик — каждый в варианте `me` и с номером карточки. Модели ответов те
# же, что у админского экрана контента, и это не совпадение: считает их один
# сервис, а кабинет отличается только набором id.
#
# Статические сегменты `articles` и `videos` объявлены до путей с id по той же
# причине, что и `projects` выше: FastAPI разбирает маршруты по порядку.
# --------------------------------------------------------------------------- #

ArticleSort = Annotated[
    str,
    Query(description=(
        f"Сортировка статей ({', '.join(ARTICLE_SORTS)}): "
        "reads — где дочитывают дальше всех; depth — по средней глубине; "
        "low_depth — открывают, но бросают на первом экране"
    )),
]
VideoSort = Annotated[
    str,
    Query(description=(
        f"Сортировка роликов ({', '.join(VIDEO_SORTS)}): "
        "retention — где досматривают чаще; low_retention — запускают, но бросают"
    )),
]
PublishedOnly = Annotated[
    bool,
    Query(description=(
        "Только опубликованные. По умолчанию нет: снятое с публикации не "
        "перестаёт быть прочитанным, и чаще всего смотрят именно на это"
    )),
]
ArticleId = Annotated[int, Path(ge=1)]
VideoId = Annotated[int, Path(ge=1)]


@router.get(
    "/specialists/me/analytics/articles",
    response_model=ArticlesResponse,
    summary="Статьи специалиста: открытия, чтения, глубина, дочитывания",
)
async def get_my_articles(
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: ArticleSort = "views",
    published_only: PublishedOnly = False,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_articles(
        resolved, current_user, period, sort, published_only
    )


@router.get(
    "/specialists/me/analytics/articles/{article_id}",
    response_model=ArticleAnalyticsResponse,
    summary="Одна статья: итоги, дни и кривая дочитываемости",
)
async def get_my_article(
    article_id: ArticleId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_article(resolved, current_user, article_id, period)


@router.get(
    "/specialists/me/analytics/videos",
    response_model=VideosResponse,
    summary="Ролики специалиста: запуски, досмотры, время, удержание",
)
async def get_my_videos(
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: VideoSort = "views",
    published_only: PublishedOnly = False,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_videos(
        resolved, current_user, period, sort, published_only
    )


@router.get(
    "/specialists/me/analytics/videos/{video_id}",
    response_model=VideoContentAnalyticsResponse,
    summary="Один ролик: итоги, дни и кривая досматриваемости",
)
async def get_my_video(
    video_id: VideoId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    resolved = await _resolve(service, None, current_user)
    period = service.resolve_period(date_from, date_to)
    return await service.get_video(resolved, current_user, video_id, period)


@router.get(
    "/specialists/{specialist_id}/analytics/articles",
    response_model=ArticlesResponse,
    summary="Статьи конкретной карточки",
)
async def get_articles(
    specialist_id: SpecialistId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: ArticleSort = "views",
    published_only: PublishedOnly = False,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_articles(
        specialist_id, current_user, period, sort, published_only
    )


@router.get(
    "/specialists/{specialist_id}/analytics/articles/{article_id}",
    response_model=ArticleAnalyticsResponse,
    summary="Одна статья конкретной карточки",
)
async def get_article(
    specialist_id: SpecialistId,
    article_id: ArticleId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_article(specialist_id, current_user, article_id, period)


@router.get(
    "/specialists/{specialist_id}/analytics/videos",
    response_model=VideosResponse,
    summary="Ролики конкретной карточки",
)
async def get_videos(
    specialist_id: SpecialistId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    sort: VideoSort = "views",
    published_only: PublishedOnly = False,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_videos(
        specialist_id, current_user, period, sort, published_only
    )


@router.get(
    "/specialists/{specialist_id}/analytics/videos/{video_id}",
    response_model=VideoContentAnalyticsResponse,
    summary="Один ролик конкретной карточки",
)
async def get_video(
    specialist_id: SpecialistId,
    video_id: VideoId,
    service: ServiceDep,
    date_from: DateFrom = None,
    date_to: DateTo = None,
    current_user: dict = Depends(security.get_current_user),
):
    period = service.resolve_period(date_from, date_to)
    return await service.get_video(specialist_id, current_user, video_id, period)
