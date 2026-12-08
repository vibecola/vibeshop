"""Схемы кабинета аналитики компании.

Числа приезжают из сервиса аналитики (`app/clients/analytics.py`) сырыми
счётчиками; здесь они собираются в то, что показывается на экране. Две вещи,
которые модели закрепляют намеренно:

  * **долей нет там, где нет знаменателя.** CTR и конверсия — `None`, если
    показов/открытий меньше порога, а не 0.0 и не 1.0. «CTR 50%» на двух показах
    выглядит на экране убедительнее всех остальных чисел и не значит ничего;

  * **служебных величин ранжирования наружу не уходит.** `weighted_views`,
    `counted`, `weight` в схемах не появляются: компании их нечем
    интерпретировать, а накрутчику они объясняют, что именно не засчиталось.
"""
from datetime import date

from pydantic import BaseModel, Field

# Оговорка, которую обязан показать клиент рядом с любым из этих чисел.
# События шлёт только мобильное приложение — веб-фронт аналитику не шлёт вовсе,
# — поэтому счётчик на карточке (`views_count`) всегда будет больше, и без этой
# строки первый же вопрос в поддержку будет про расхождение.
DATA_SOURCE_NOTE = "Данные из мобильного приложения"


class Period(BaseModel):
    date_from: date
    date_to: date
    days: int


class Uniques(BaseModel):
    """Охват — только средний и максимальный ЗА ДЕНЬ.

    Уникальные не складываются: сумма по дням это не число людей за период, а
    сумма пересечений. Точное число за период считается только по сырью и стоит
    другого запроса, поэтому здесь его нет.
    """
    devices_per_day_avg: float
    devices_per_day_max: int
    users_per_day_avg: float
    users_per_day_max: int
    # Уникальные МОБИЛЬНЫЕ аккаунты. Отдельно от `users_*`, где лежат id из
    # `mydb` (веб-кабинеты) — для трафика из приложения, а другого аналитика не
    # видит, там всегда ноль. Складывать их нельзя: это люди из разных систем
    # аутентификации, и сумма изобрела бы человека.
    accounts_per_day_avg: float = 0.0
    accounts_per_day_max: int = 0


class Position(BaseModel):
    """Средняя позиция объекта в выдаче — тремя числами, а не одним средним.

    Позицию несут не все события: старые сборки её не шлют, а у показа из
    «похожих» или из пуша её нет по смыслу. Поэтому знаменатель средней —
    `events_with_position`, а не `events_total`, и оба обязаны быть на экране:
    без них «средняя позиция 5» неотличима от «средняя позиция 5, посчитанная по
    двум событиям из тысячи».
    """
    average: float | None = Field(
        default=None, description="position_sum / position_count; null, если позиций не было"
    )
    events_with_position: int = 0
    events_total: int = 0


class ProfileMetrics(BaseModel):
    """Профиль компании: что происходило с её карточкой и страницей."""
    card_impressions: int = Field(description="Показы карточки в ленте и поиске")
    views: int = Field(description="Открытия профиля")
    ctr: float | None = Field(
        default=None,
        description="Доля открытий от показов; null, если показов слишком мало",
    )
    contacts_clicks: int
    favorites_added: int
    favorites_removed: int
    checkout_started: int
    uniques: Uniques | None = None


class FunnelStep(BaseModel):
    """Шаг воронки со своей долей от предыдущего шага."""
    key: str
    label: str
    value: int
    rate_from_previous: float | None = None


class OrdersSummary(BaseModel):
    """Заказы — из `orders.orders`, а не из аналитики.

    Аналитика в принципе не источник истины по деньгам: она видит событие
    оформления с его `source`, но не отмены, не возвраты и не правки менеджером.
    Расхождение с этим блоком штатно и означает ровно это.
    """
    count: int
    total_kopecks: int


class CatalogSummary(BaseModel):
    """Сводка по объектам компании одного типа."""
    objects: int = Field(description="Сколько объектов этого типа у компании")
    card_impressions: int
    views: int
    ctr: float | None = None


class ProductsSummary(CatalogSummary):
    # Состав каталога, а не поведение зрителей: приезжает из mydb, не из
    # аналитики. Живёт здесь, потому что списочной ручки у товаров нет —
    # листингом занимается Typesense, и посчитать их на клиенте нечем.
    published: int = 0
    drafts: int = 0
    add_to_cart: int
    favorites_added: int = 0
    cart_rate: float | None = Field(
        default=None,
        description="Доля добавлений в корзину от открытий; null при малом числе открытий",
    )


class VideoSummary(CatalogSummary):
    """У видео `views` это досмотры, а не открытия карточки.

    `video_impressions` — сколько раз ролик начал играть; удержание считается
    как views/video_impressions и без знаменателя не существует.
    """
    video_impressions: int
    watch_time_ms: int
    completions: int
    retention: float | None = None


class CompanyOverviewResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    profile: ProfileMetrics
    funnel: list[FunnelStep]
    orders: OrdersSummary
    products: ProductsSummary
    video_posts: VideoSummary
    by_source: dict[str, dict[str, int]] = Field(
        default_factory=dict,
        description="action → source → сколько раз. Пустой ключ source — событие без него",
    )
    previous: "OverviewComparison | None" = Field(
        default=None,
        description=(
            "Те же числа за предыдущий период такой же длины (?compare=previous). "
            "Появляется только по запросу: считать его всегда значило бы удваивать "
            "работу ради дельты, которая нужна не на всех экранах"
        ),
    )


class OverviewComparison(BaseModel):
    """Предыдущий период — только то, с чем сравнивают.

    Ни воронки, ни `by_source`, ни состава каталога: воронка за прошлый месяц —
    это отдельный экран, а число товаров вообще не имеет периода (оно про
    «сейчас») и в сравнении означало бы неправду. Дельту рисуют по этим полям.
    """
    period: Period
    profile: ProfileMetrics
    products: ProductsSummary
    video_posts: VideoSummary
    orders: OrdersSummary


class TimelinePoint(BaseModel):
    day: date
    card_impressions: int = 0
    views: int = 0
    contacts_clicks: int = 0
    add_to_cart: int = 0
    checkout_started: int = 0
    watch_time_ms: int = 0


class CompanyTimelineResponse(BaseModel):
    period: Period
    scope: str
    data_source_note: str = DATA_SOURCE_NOTE
    points: list[TimelinePoint] = Field(
        description="Только дни с событиями — пропуски достраивает клиент",
    )


class ProductRow(BaseModel):
    product_id: int
    name: str | None = None
    sku: str | None = None
    price: float | None = None
    unit: str | None = None
    image_url: str | None = None
    card_impressions: int
    views: int
    ctr: float | None = None
    add_to_cart: int
    cart_rate: float | None = None
    favorites_added: int


class CompanyProductsResponse(BaseModel):
    period: Period
    sort: str
    data_source_note: str = DATA_SOURCE_NOTE
    items: list[ProductRow]
    total: int = Field(
        default=0,
        description=(
            "Сколько строк всего под текущим фильтром — не размер страницы. "
            "Без него страницу нечем нарисовать: клиент не знает, есть ли "
            "следующая, и «Показать ещё» пришлось бы предлагать вслепую"
        ),
    )


# --------------------------------------------------------------------------- #
# Страница одного товара
# --------------------------------------------------------------------------- #

class ProductCard(BaseModel):
    """Карточка из `mydb` — в аналитике этих полей нет и быть не должно."""
    product_id: int
    name: str | None = None
    sku: str | None = None
    price: float | None = None
    unit: str | None = None
    image_url: str | None = None
    is_published: bool = False


class ProductTotals(BaseModel):
    card_impressions: int
    views: int
    ctr: float | None = None
    add_to_cart: int
    cart_rate: float | None = None
    favorites_added: int
    favorites_removed: int
    shares: int = Field(
        description=(
            "Сколько раз нажали «поделиться». Именно нажатий: куда ушла ссылка, "
            "мы знать не можем — в событии лежит выбранный пункт системного меню, "
            "а не адресат и не факт доставки"
        ),
    )
    card_visible_ms: int = Field(
        default=0,
        description=(
            "Суммарное время карточки на экране. Объясняет низкий CTR: «видели по "
            "0,4 секунды» значит, что мимо пролистали, а не отвергли товар"
        ),
    )


class ProductComparison(BaseModel):
    """Итоги товара за предыдущее окно той же длины.

    Только четыре счётчика, без долей: доля за прошлый период сама по себе
    ничего не добавляет — если и показы, и открытия упали вдвое, CTR не
    изменился, и «-50%» рядом с ним читалось бы как ошибка.
    """
    card_impressions: int = 0
    views: int = 0
    add_to_cart: int = 0
    favorites_added: int = 0


class CatalogAverage(BaseModel):
    """С чем сравнивать: тот же период, весь каталог компании.

    Обязательно тот же период — сравнение с «вообще за всё время» врало бы на
    любой сезонности. Считается той же суммой, что уже даёт сводка, поэтому
    стоит один дополнительный запрос, а не проход по товарам.
    """
    ctr: float | None = None
    cart_rate: float | None = None
    # Заполняются только у роликов; у товара их нет по смыслу, и наоборот. Одна
    # модель на оба случая, потому что вопрос один — «а как у остальных», — и
    # два почти одинаковых блока разъехались бы на первом же новом поле.
    retention: float | None = None
    completion_rate: float | None = None
    position_average: float | None = None


class CatalogRank(BaseModel):
    """Место товара среди своих же — вместо отношения итогов каталога.

    Отношение итогов («сумма открытий на сумму показов») — доля одного
    гипотетического товара размером со всю компанию: хит с 50 000 показов
    задаёт её в одиночку, и остальные триста оказываются «хуже среднего».
    Ранг и медиана говорят про товары, а не про их сумму.

    `total` — сколько товаров вообще участвовало в сравнении, то есть у
    скольких доля определена. Без него «12-й» не читается: 12-й из 15 и 12-й
    из 400 — противоположные утверждения. `rank` пуст, когда показов у товара
    меньше порога значимости: это прочерк, а не последнее место.
    """

    rank: int | None = None
    total: int = 0
    median_ctr: float | None = None
    median_cart_rate: float | None = None
    median_visible_ms_per_impression: float | None = None


class ProductAnalyticsResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    product: ProductCard
    totals: ProductTotals
    position: Position
    catalog_average: CatalogAverage
    catalog_rank: CatalogRank = Field(
        default_factory=CatalogRank,
        description="Место товара среди товаров компании и медианы по ним",
    )
    by_source: dict[str, dict[str, int]] = Field(default_factory=dict)
    previous: ProductComparison | None = Field(
        default=None,
        description=(
            "Итоги за предыдущий период такой же длины (?compare=previous); "
            "null, если сравнение не запрошено"
        ),
    )


class ProductTimelinePoint(BaseModel):
    day: date
    card_impressions: int = 0
    views: int = 0
    add_to_cart: int = 0
    favorites_added: int = 0


class ProductTimelineResponse(BaseModel):
    period: Period
    product_id: int
    data_source_note: str = DATA_SOURCE_NOTE
    points: list[ProductTimelinePoint] = Field(
        description="Только дни с событиями — пропуски достраивает клиент",
    )


# --------------------------------------------------------------------------- #
# Ролики
# --------------------------------------------------------------------------- #

class VideoCard(BaseModel):
    video_post_id: int
    title: str | None = None
    cover_url: str | None = None
    duration_ms: int | None = None
    is_published: bool = Field(
        default=False,
        description="Виден ли ролик в ленте: status='ready' и обе галки модерации",
    )


class VideoRow(VideoCard):
    """Строка списка роликов.

    `views` здесь — ДОСМОТРЫ, а не открытия карточки, поэтому удержание считается
    от `video_impressions` (запусков плеера). Слитые в одно число, они перестали
    бы отвечать на вопрос, почему показанный ролик не смотрят.
    """
    card_impressions: int
    video_impressions: int
    views: int
    retention: float | None = None
    completions: int
    watch_time_ms: int


class CompanyVideosResponse(BaseModel):
    period: Period
    sort: str
    data_source_note: str = DATA_SOURCE_NOTE
    items: list[VideoRow]


class VideoTotals(BaseModel):
    card_impressions: int
    video_impressions: int
    views: int
    retention: float | None = None
    completions: int
    completion_rate: float | None = Field(
        default=None,
        description="Доля досмотров до конца от засчитанных просмотров",
    )
    watch_time_ms: int
    avg_watch_ms: int = 0
    loops: int = Field(
        default=0,
        description="Перезапуски зрителем: единственное объяснение watch_time больше длительности",
    )
    sound_on_rate: float | None = Field(
        default=None,
        description=(
            "Доля просмотров со звуком. Занижена для сборок, которые поле не шлют: "
            "«звука не было» и «не прислали» дают один и тот же ноль"
        ),
    )
    shares: int = 0


class RetentionPoint(BaseModel):
    """Одна точка кривой: докуда дошли и сколько сессий туда дошло.

    Долей объекта, а не подписью: сетку выбирает сервер (см.
    `build_retention_curve`), и зашивать в клиент «четверть, половина, три
    четверти» значило бы держать её в двух местах. Клиент рисует то, что
    приехало.
    """
    share: float = Field(description="Доля объекта: 0.1 — десятая часть, 1.0 — конец")
    sessions: int = Field(description="Сколько сессий дошло до этой доли И ДАЛЬШЕ")


class RetentionCurve(BaseModel):
    """Накопительные корзины: `reached_50` — «дошёл до половины И ДАЛЬШЕ».

    Поэтому корзины убывают по возрастанию порога, каждая цифра читается сама по
    себе, а интервальные значения экран получает вычитанием. Последняя
    срабатывает на 0.99: плеер почти никогда не досылает позицию последнего
    кадра, и строгое сравнение сделало бы её всегда нулевой.

    `points` — то, что рисует экран. Четыре плоских поля остались от сетки
    четвертей (миграция 017 сервиса аналитики) и никуда не денутся: ими
    размечены дни до перехода на десятые доли и дни старше срока хранения
    сырья, которые досчётом уже не закрыть.
    """
    base: int = Field(description="Знаменатель кривой — засчитанные просмотры")
    reached_25: int = 0
    reached_50: int = 0
    reached_75: int = 0
    reached_100: int = 0
    points: list[RetentionPoint] = Field(
        default_factory=list,
        description="Кривая по возрастанию доли; пусто, если знаменатель нулевой",
    )


# Сетки кривой: доля объекта → колонка агрегата. Десятые доли — миграция 027
# сервиса аналитики, четверти — 017.
_DECILE_GRID = (
    (0.1, "reached_10"), (0.2, "reached_20"), (0.3, "reached_30"),
    (0.4, "reached_40"), (0.5, "reached_50"), (0.6, "reached_60"),
    (0.7, "reached_70"), (0.8, "reached_80"), (0.9, "reached_90"),
    (1.0, "reached_100"),
)
_QUARTER_GRID = (
    (0.25, "reached_25"), (0.5, "reached_50"),
    (0.75, "reached_75"), (1.0, "reached_100"),
)


def build_retention_curve(metrics: dict, base: int) -> RetentionCurve:
    """Кривая удержания из метрик сервиса аналитики.

    Знаменатель приходит снаружи — он разный у сущностей: у ролика это
    засчитанные просмотры, у статьи засчитанные чтения. Делить корзины статьи на
    открытия значило бы включить в знаменатель тех, кто закрыл её на первом
    экране.

    **Сетку выбирает сервер, и выбирает по данным.** Корзины накопительные,
    поэтому `reached_10` — самая большая из них: дошедший до четверти дошёл и до
    десятой доли, значит `reached_10 >= reached_25` всегда, когда обе сетки
    считались по одним и тем же дням.

    Отсюда и правило выбора. Ноль в десятых долях при непустых четвертях —
    день до миграции 027 или день старше срока хранения сырья: такой рисуется
    четвертями, потому что десятыми долями он лёг бы в пол, а это на экране
    неотличимо от «все уходят на первой секунде».

    А `reached_10 < reached_25` при непустых десятых долях означает период,
    который захватывает миграцию с обеих сторон: десятые доли есть только за
    её часть, четверти — за весь. Складывать их нельзя, и рисовать такой набор
    десятыми долями тем более: кривая пошла бы ВВЕРХ, то есть до половины
    объекта дошло бы больше людей, чем до его десятой доли. Четверти заполнены
    за все дни периода, поэтому запасная сетка — они. Досчёт по истории
    (`cmd/backfill-progress` в сервисе аналитики) закрывает этот разрыв, и после
    него период снова рисуется десятыми долями сам собой.
    """
    deciles = metrics.get("reached_10", 0) or 0
    quarters = metrics.get("reached_25", 0) or 0
    grid = _DECILE_GRID if deciles >= quarters else _QUARTER_GRID

    return RetentionCurve(
        base=base,
        reached_25=metrics.get("reached_25", 0),
        reached_50=metrics.get("reached_50", 0),
        reached_75=metrics.get("reached_75", 0),
        reached_100=metrics.get("reached_100", 0),
        # Пустой знаменатель — пустая кривая, а не десять нулей: ноль на экране
        # читается как «никто не дошёл», хотя доходить было некому.
        points=[
            RetentionPoint(share=share, sessions=metrics.get(column, 0) or 0)
            for share, column in grid
        ] if base else [],
    )


class VideoAnalyticsResponse(BaseModel):
    period: Period
    data_source_note: str = DATA_SOURCE_NOTE
    video: VideoCard
    totals: VideoTotals
    retention_curve: RetentionCurve
    position: Position
    catalog_average: CatalogAverage
    by_source: dict[str, dict[str, int]] = Field(default_factory=dict)


class VideoTimelinePoint(BaseModel):
    day: date
    card_impressions: int = 0
    video_impressions: int = 0
    views: int = 0
    watch_time_ms: int = 0


class VideoTimelineResponse(BaseModel):
    period: Period
    video_post_id: int
    data_source_note: str = DATA_SOURCE_NOTE
    points: list[VideoTimelinePoint]


# --------------------------------------------------------------------------- #
# Разрезы
# --------------------------------------------------------------------------- #

class BreakdownValue(BaseModel):
    value: str = Field(
        description=(
            "Значение измерения; для city — id города строкой, для contact — "
            "подпись контакта из профиля компании (id подставлен на сервере)"
        )
    )
    count: int


class BreakdownResponse(BaseModel):
    """Разрез по ОДНОМУ измерению — и это свойство данных, а не ручки.

    В `breakdown_daily` измерения складываются, а не перемножаются: событие с
    городом и платформой даёт две строки, а не одну комбинацию. Поэтому
    пересечений («показы из Ростова на iPhone») здесь нет и не будет — цена
    того, что таблица не растёт декартовым произведением.

    `by_action` отдаётся вместе с `total` намеренно: у способа связи разрез по
    действию и есть ответ («раскрыли номер, но не позвонили»), а складывать
    `contact_method` с `contact_action` между собой нельзя — одно нажатие
    попадает в оба.
    """
    period: Period
    scope: str
    dimension: str
    data_source_note: str = DATA_SOURCE_NOTE
    total: list[BreakdownValue] = Field(
        description="Сумма по всем действиям, по убыванию",
    )
    by_action: dict[str, list[BreakdownValue]] = Field(default_factory=dict)
