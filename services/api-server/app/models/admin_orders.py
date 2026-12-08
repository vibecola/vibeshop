"""Админский раздел «Заказы»: лента по всей площадке, сводка, фильтр компаний.

Заказ принадлежит компании, и кабинет показывает его именно так —
`/company/orders` берёт company_id из сессии. Админу нужен обратный разрез:
сколько заказов вообще идёт через площадку, у кого они лежат и где застряли.
Поэтому здесь свои модели, а не расширение кабинетных: добавить компанию и
счётчики в `OrderListItem` значило бы возить их каждому менеджеру, который свою
компанию и так знает.

Карточка заказа у админа та же, что у кабинета (`OrderDetailResponse`): второй
её формы не заводим — разойдутся на первом же новом поле.

Ноль и «не считали» здесь разные факты, как и на аналитике: средний чек без
единого выполненного заказа приезжает `null`, а не нулём.
"""
from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from pydantic import BaseModel

from app.models.orders import CompanyBrief, OrderListItem, OrderStatus, OrderType


class AdminOrdersSort(StrEnum):
    """Порядок ленты.

    `UPDATED` — что двигалось последним: так лента отвечает на «что происходит
    прямо сейчас». `CREATED` — когда заказ пришёл, это другой вопрос и другой
    ответ у старого заказа, которому только что сменили статус.
    """

    UPDATED = "updated"
    CREATED = "created"
    OLDEST = "oldest"
    AMOUNT = "amount"


class AdminOrderListItem(OrderListItem):
    """Строка ленты: кабинетная плюс то, чего в кабинете быть не могло.

    `company` — чей это заказ. Ради него раздел и существует.
    `items_count` — сколько позиций; состав целиком тянуть в ленту незачем.
    `is_load_test` — заказ от нагрузочного прогона (миграция 155). По умолчанию
    такие в выдачу не попадают, но если их попросили показать — они обязаны
    называться своим именем, иначе k6 читается как всплеск продаж.
    """

    company: CompanyBrief | None = None
    items_count: int = 0
    is_load_test: bool = False


class AdminOrdersListResponse(BaseModel):
    items: list[AdminOrderListItem]
    total: int
    page: int
    page_size: int
    pages: int


class AdminOrdersCompany(BaseModel):
    """Компания в фильтре: с числами, иначе выбирать не из чего.

    `orders` — всего заказов, `active` — незавершённых, `last_order_at` — когда
    был последний. Компания без заказов в этот список не попадает вовсе: в
    фильтре она дала бы заведомо пустую выдачу.
    """

    id: int
    name: str
    orders: int
    active: int
    last_order_at: datetime | None = None


class AdminOrdersCompaniesResponse(BaseModel):
    items: list[AdminOrdersCompany]
    total: int


class AdminOrdersDayPoint(BaseModel):
    """День ленты: сколько заказов и на какую сумму.

    Дни без заказов в ряду присутствуют нулями — их отсутствие сжало бы провал
    в графике и соврало бы про него.
    """

    day: date
    orders: int
    amount: Decimal


class AdminOrdersTopCompany(BaseModel):
    id: int
    name: str
    orders: int
    amount: Decimal
    active: int
    completed: int
    cancelled: int


class AdminOrdersTotals(BaseModel):
    """Числа площадки целиком, без периода.

    `avg_check` и `cancel_rate` — `null`, когда считать не из чего: нет ни
    одного выполненного заказа и нет ни одного завершённого соответственно.
    Ноль на их месте означал бы «считали, вышло ноль».
    """

    orders: int
    active: int
    new: int
    awaiting_call: int
    in_work: int
    completed: int
    cancelled: int
    # Заказ, который компания не приняла за сутки, и перезвон, срок которого
    # прошёл: два вопроса, с которых начинается разбор «почему клиент не
    # дождался».
    stuck: int
    overdue_callback: int
    companies: int
    customers: int
    revenue: Decimal
    avg_check: Decimal | None = None
    cancel_rate: float | None = None


class AdminOrdersPeriod(BaseModel):
    """То же самое за окно в N дней, плюс размер предыдущего такого окна.

    Самого процента роста здесь нет намеренно. Порог, ниже которого изменение
    не показывают процентом, в проекте один и живёт на фронте
    (`components/analytics/delta.ts`, он же `ANALYTICS_FUNNEL_MIN_BASE` на
    сервере). Посчитав долю здесь, мы завели бы второе правило: рост, который
    аналитика называет шумом, этот экран объявлял бы результатом.
    """

    days: int
    orders: int
    revenue: Decimal
    completed: int
    cancelled: int
    companies: int
    customers: int
    avg_check: Decimal | None = None
    orders_prev: int


class AdminOrdersStats(BaseModel):
    totals: AdminOrdersTotals
    period: AdminOrdersPeriod
    by_status: dict[str, int]
    by_type: dict[str, int]
    daily: list[AdminOrdersDayPoint]
    top_companies: list[AdminOrdersTopCompany]
    # Ответ посчитан на этот момент. Экран опрашивает сводку по таймеру, и без
    # отметки «когда» цифра на экране не отличима от застрявшей.
    generated_at: datetime


class AdminOrdersFilters(BaseModel):
    """Отбор ленты — один объект на список и на выгрузку."""

    q: str | None = None
    status: OrderStatus | None = None
    type: OrderType | None = None
    company_id: int | None = None
    active: bool | None = None
    has_callback: bool | None = None
    overdue_callback: bool | None = None
    date_from: datetime | None = None
    date_to: datetime | None = None
    include_test: bool = False
    sort: AdminOrdersSort = AdminOrdersSort.UPDATED
