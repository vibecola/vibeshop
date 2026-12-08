"""Схемы кабинета аналитики специалиста: профиль и его проекты.

Те же два правила, что в `models/company_analytics.py`, и по тем же причинам:

  * **доли нет там, где нет знаменателя.** CTR — `None`, если показов меньше
    порога, а не 0.0. «CTR 50%» на двух показах выглядит на экране убедительнее
    всех остальных чисел и не значит ничего;

  * **служебных величин ранжирования наружу не уходит** — ни `weighted_views`,
    ни `counted`, ни `weight`.

Отдельный набор моделей, а не переиспользование компанейского. Совпадает там
меньше, чем кажется: у проекта нет ни корзины, ни оформления, ни заказа, то
есть нижних трёх шагов воронки не существует вовсе, зато есть «поделились» —
у товара оно тоже есть, но в кабинете компании не выведено. Собрав одну модель
на оба кабинета, мы получили бы схему, половина полей которой всегда пуста, а
на экране это неотличимо от «данных нет».

`Period`, `Position`, `Uniques`, `FunnelStep` и `BreakdownValue` берём из
компанейских моделей: это общие понятия отчёта, а не свойства кабинета, и
вторая копия разошлась бы с первой на первой же правке.
"""
from datetime import date, datetime

from pydantic import BaseModel, Field

from app.models.company_analytics import (
    DATA_SOURCE_NOTE,
    BreakdownValue,
    FunnelStep,
    Period,
    Position,
    Uniques,
)
from app.models.projects import ProjectType

__all__ = [
    "DATA_SOURCE_NOTE",
    "BreakdownValue",
    "FunnelStep",
    "Period",
    "Position",
    "Uniques",
    "SpecialistProfileMetrics",
    "ProjectsSummary",
    "SpecialistOverviewComparison",
    "SpecialistOverviewResponse",
    "SpecialistTimelinePoint",
    "SpecialistTimelineResponse",
    "ProjectCard",
    "ProjectRow",
    "SpecialistProjectsResponse",
    "ProjectTotals",
    "ProjectComparison",
    "PortfolioRank",
    "ProjectProductRow",
    "ProjectAnalyticsResponse",
    "ProjectTimelinePoint",
    "ProjectTimelineResponse",
    "SpecialistBreakdownResponse",
]


class SpecialistProfileMetrics(BaseModel):
    """Визитка специалиста: что происходило с его карточкой и профилем.

    `contacts_clicks` здесь — то же действие, что у компании: нажали на телефон,
    мессенджер, сайт. У проекта его нет вовсе (продюсер не принимает
    `contacts_click` для `entity_type='project'`), и это не пробел в отчёте:
    связываются с человеком, а не с работой.
    """
    card_impressions: int = Field(description="Показы карточки в ленте и поиске")
    views: int = Field(description="Открытия профиля")
    ctr: float | None = Field(
        default=None,
        description="Доля открытий от показов; null, если показов слишком мало",
    )
    contacts_clicks: int = 0
    favorites_added: int = 0
    favorites_removed: int = 0
    shares: int = Field(
        default=0,
        description=(
            "Нажатия «поделиться». Куда ушла ссылка — неизвестно: в атрибуте "
            "лежит выбранный пункт меню, не адресат и не факт доставки"
        ),
    )
    uniques: Uniques | None = None


class ProjectsSummary(BaseModel):
    """Все проекты специалиста, свёрнутые в один ряд чисел.

    `objects`/`published`/`drafts` считаются в `mydb`, остальное — в аналитике.
    Расходиться они обязаны: проект, созданный вчера, в счётчике есть, а показов
    у него ещё не было.
    """
    objects: int = 0
    published: int = 0
    drafts: int = 0
    ideas: int = Field(
        default=0,
        description=(
            "Идеи специалиста — отдельный раздел кабинета; в остальные числа "
            "этого блока не входят"
        ),
    )
    card_impressions: int = 0
    views: int = 0
    ctr: float | None = None
    favorites_added: int = 0
    shares: int = 0


class SpecialistOverviewComparison(BaseModel):
    """Предыдущий период — только то, с чем сравнивают: ни воронок, ни by_source."""
    period: Period
    profile: SpecialistProfileMetrics
    projects: ProjectsSummary


class SpecialistOverviewResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    profile: SpecialistProfileMetrics
    projects: ProjectsSummary
    profile_funnel: list[FunnelStep] = Field(
        description="Показы карточки → открытия профиля → клики по контактам"
    )
    projects_funnel: list[FunnelStep] = Field(
        description="Показы проектов → открытия проектов → в избранное"
    )
    by_source: dict[str, dict[str, int]] = Field(
        default_factory=dict,
        description="action → source → сколько раз; разрез считается по профилю",
    )
    previous: SpecialistOverviewComparison | None = None


class SpecialistTimelinePoint(BaseModel):
    """Один день. Дни без событий не приезжают — пропуски достраивает клиент."""
    day: date
    card_impressions: int = 0
    views: int = 0
    contacts_clicks: int = 0
    favorites_added: int = 0
    shares: int = 0


class SpecialistTimelineResponse(BaseModel):
    period: Period
    scope: str
    points: list[SpecialistTimelinePoint]


class ProjectCard(BaseModel):
    """Подпись проекта в отчёте.

    `product_count` едет рядом с числами намеренно: проект с товарами (интерьер)
    и проект без них — разные объекты, и «почему у этого показов больше» чаще
    всего отвечается именно этим полем.
    """
    project_id: int
    name: str | None = None
    type: ProjectType | None = None
    is_published: bool = False
    is_active: bool = True
    is_idea: bool = False
    thumbnail_url: str | None = None
    product_count: int = 0
    created_at: datetime | None = None


class ProjectRow(ProjectCard):
    """Строка списка проектов.

    Корзины и оформления здесь нет и быть не может: проект нельзя купить. Верх
    воронки тот же, что у товара, дальше расходится — интерес к работе
    измеряется избранным и репостом.
    """
    card_impressions: int = 0
    views: int = 0
    ctr: float | None = Field(
        default=None, description="Открытий на показ карточки; null — показов мало"
    )
    favorites_added: int = 0
    shares: int = 0


class SpecialistProjectsResponse(BaseModel):
    period: Period
    sort: str
    data_source_note: str = DATA_SOURCE_NOTE
    total: int = Field(
        description=(
            "Сколько строк даёт текущая пара «сортировка + поиск» целиком, а не "
            "сколько приехало в items: без него клиенту нечем решить, есть ли "
            "следующая страница"
        )
    )
    items: list[ProjectRow]


class ProjectTotals(BaseModel):
    card_impressions: int = 0
    views: int = 0
    ctr: float | None = None
    favorites_added: int = 0
    favorites_removed: int = 0
    shares: int = 0
    card_visible_ms: int = Field(
        default=0, description="Суммарное время карточки на экране: объясняет низкий CTR"
    )


class ProjectComparison(BaseModel):
    """Итоги проекта за прошлое окно — четыре счётчика и ничего сверх.

    Долей здесь нет намеренно: если и показы, и открытия упали вдвое, CTR не
    изменился, и «−50%» рядом с ним читалось бы как ошибка.
    """
    card_impressions: int = 0
    views: int = 0
    favorites_added: int = 0
    shares: int = 0


class PortfolioRank(BaseModel):
    """Место проекта среди своих же и мерки, с которыми его сравнивают.

    Не отношение итогов портфолио: сумма открытий на сумму показов — это доля
    одного гипотетического проекта размером со всё портфолио, и одна работа с
    десятью тысячами показов задаёт её в одиночку. Ранг отвечает на вопрос,
    который специалист и задаёт: «эта работа лучше или хуже остальных моих».

    `total` — сколько проектов вообще участвовало в сравнении. Без него «5-й» не
    читается: пятый из семи и пятый из ста — противоположные утверждения.
    """
    rank: int | None = None
    total: int = 0
    median_ctr: float | None = None
    median_visible_ms_per_impression: int | None = Field(
        default=None,
        description="Медиана времени карточки на экране, миллисекунд на один показ",
    )


class ProjectProductRow(BaseModel):
    """Товар, использованный в проекте.

    Чисел у строки нет и не будет: переход «из проекта в товар» приезжает как
    `view` товара с `source='project'`, то есть без id конкретного проекта.
    Приписать его этой работе нечем, а товар вдобавок чужой — он принадлежит
    компании, и её числа специалисту показывать не наше дело.
    """
    product_id: int
    name: str | None = None
    sku: str | None = None
    price: float | None = None
    unit: str | None = None
    thumbnail_url: str | None = None
    company_name: str | None = None


class ProjectAnalyticsResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    project: ProjectCard
    totals: ProjectTotals
    position: Position
    portfolio_rank: PortfolioRank
    products: list[ProjectProductRow] = Field(
        default_factory=list,
        description="Товары интерьера — список без чисел, см. ProjectProductRow",
    )
    by_source: dict[str, dict[str, int]] = Field(default_factory=dict)
    previous: ProjectComparison | None = None


class ProjectTimelinePoint(BaseModel):
    day: date
    card_impressions: int = 0
    views: int = 0
    favorites_added: int = 0
    shares: int = 0


class ProjectTimelineResponse(BaseModel):
    period: Period
    points: list[ProjectTimelinePoint]


class SpecialistBreakdownResponse(BaseModel):
    """Разрез по ОДНОМУ измерению — свойство агрегата, а не ограничение ручки.

    Строки в нём складываются, а не перемножаются, поэтому пересечения («показы
    из Казани на iPhone») не существует: за ним пришлось бы идти в сырьё.
    """
    period: Period
    scope: str
    dimension: str
    total: list[BreakdownValue]
    by_action: dict[str, list[BreakdownValue]]
