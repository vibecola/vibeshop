import json
from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, field_validator

from catalog_importer.importers.common.category_path import normalize_path


class CatalogExportRequest(BaseModel):
    """Что выгружать: категории вместе с подкатегориями (`None` — все) и
    товары без категории."""

    category_ids: list[int] | None = Field(None, max_length=500)
    include_uncategorized: bool = True


class JobAcceptedResponse(BaseModel):
    job_id: str
    phase: str
    status: str
    importer_slug: str
    queue_position: int | None
    validate_job_id: str | None = None


class JobStatusResponse(BaseModel):
    job_id: str
    company_id: int
    phase: str
    status: str
    step: str | None = None
    importer_slug: str
    progress: int
    processed_rows: int | None = None
    total_rows: int | None = None
    preview: dict[str, int] | None = None
    queue_position: int | None
    stats: dict[str, Any] | None
    image_tasks: dict[str, int] | None = None
    # Почему фото не загрузились: `[{code, reason, count, samples}]`, самая
    # массовая причина первой. Только в ответе по одной задаче и только когда
    # упавшие фото есть; список задач его не несёт.
    image_failures: list[dict[str, Any]] | None = None
    error_text: str | None

    @field_validator("stats", mode="before")
    @classmethod
    def _decode_stats(cls, v: Any) -> Any:
        if isinstance(v, str):
            return json.loads(v)
        return v

    source_filename: str | None
    # Лежит ли ещё исходный файл задачи.
    #
    # Задача месяцами стоит в `awaiting_apply`, а файл под ней исчезает: том
    # пересоздали, каталог загрузок завели заново. На экране такая задача
    # выглядела как вчерашняя, кнопка «Подтвердить» была на месте, и 410
    # «file expired» приходил уже после нажатия. Статус этого не расскажет: он
    # про то, чем кончилась проверка, а не про то, что лежит на диске сейчас.
    #
    # Умолчание `True` для старых ответов и тестовых заглушек: «файла нет» —
    # это утверждение, и делать его молча нельзя.
    file_available: bool = True
    # Из какой ленты приехала задача. NULL — ручная загрузка файлом.
    #
    # Без этого поля историю импортов не подписать (NEC-543): у задачи,
    # скачавшей фид по ссылке, `source_filename` тоже заполнен — именем
    # ВРЕМЕННОГО файла (`getproductslist.json`, `drive-manifest.json`).
    # Компания видела в истории служебные имена и не понимала, какой из её
    # источников сработал. В таблице `jobs` связь есть с самого начала,
    # теряла её схема.
    feed_source_id: UUID | None = None
    request_ip: str | None = None
    delete_missing: bool | None
    validate_job_id: str | None
    apply_job_id: str | None
    created_at: str
    started_at: str | None
    finished_at: str | None
    archived_at: str | None


class JobDeleteResponse(BaseModel):
    job_id: str
    status: str = "cancelled"
    deleted_from_db: bool
    deleted_stream_entries: int
    deleted_file: bool


class CancelImagesResponse(BaseModel):
    job_id: str
    status: str
    cancelled: int
    deleted_stream_entries: int
    image_tasks: dict[str, int]


class CancelJobResponse(BaseModel):
    job_id: str
    status: str
    cancel_requested: bool


class ImporterInfo(BaseModel):
    slug: str
    extensions: list[str]
    # Что из `extensions` принимается именно загрузкой файлом (NEC-544). Пустой
    # список — формат приезжает по ссылке, и форму загрузки для него открывать
    # нечем. Мастер строит по этому полю `accept` у поля выбора файла: пока его
    # не было, он держал собственный список, и тот разошёлся с сервером.
    upload_extensions: list[str]
    is_default: bool


class CompanyImportersResponse(BaseModel):
    company_id: int
    importers: list[ImporterInfo]


class ImportersResponse(BaseModel):
    importers: list[ImporterInfo]


class CompanyImporterSettings(BaseModel):
    company_id: int
    # Парсер по умолчанию. None — компания в этом списке из-за одного лишь
    # доступа (`access_slugs`), основным ей ничего не назначали.
    custom_importer_slug: str | None = None
    access_slugs: list[str] = []


class CompaniesWithImportersResponse(BaseModel):
    companies: list[CompanyImporterSettings]


class SetCompanyCustomImporterRequest(BaseModel):
    importer_slug: str


class FeedSourceCreate(BaseModel):
    url: HttpUrl
    interval_hours: int = Field(ge=1)
    # Необязательная подпись источника: по ссылке видно только storepartuid, а
    # перейти по ней нельзя — Tilda режет запросы по Referer.
    title: str | None = Field(default=None, max_length=120)
    # None — парсер определяется по URL (yml / tilda); значение здесь остаётся
    # ручным переопределением для нестандартных фидов.
    importer_slug: str | None = None
    delete_missing: bool = True
    # enabled=false — разовый импорт по URL: планировщик такой фид не подхватывает
    # (due_for_sync отдаёт только enabled), синхронизировать можно лишь вручную.
    enabled: bool = True


class FeedProbeRequest(BaseModel):
    """Ссылка, про которую спрашивают, и насколько глубоко смотреть."""

    url: HttpUrl
    # Только формат, по первым килобайтам. Полный ответ качает фид целиком и
    # разбирает его — до полуминуты, и всё это время на экране ничего.
    format_only: bool = False


class FeedProbeSample(BaseModel):
    """Товар из фида — чтобы человек сверил найденное с витриной магазина."""

    sku: str
    name: str
    # Строкой: 0.001 не должно доехать до экрана как 0.0009999999.
    price: str | None = None


class FeedProbeResponse(BaseModel):
    """Что мы прочитаем по ссылке — ответ, полученный без записи в БД.

    Числа по умолчанию `null`, а не ноль, и это не аккуратность. «Товаров ноль»
    и «мы их не считали» — разные новости, и вторая на месте первой отправит
    компанию искать пропажу, которой нет.
    """

    # Ссылка, про которую отвечаем. Ответ приходит асинхронно, а на экране к
    # этому времени может стоять уже другая: без эха проба ответила бы про не ту.
    url: str
    # На какой вопрос ответ: `format` — только формат, `full` — с числами.
    stage: str = "full"
    # None — прочитали и посчитали. Остальные значения см. `services/feed_probe`.
    reason: str | None = None
    # Формат по содержимому, а не по домену: yml | commerceml | tilda | html.
    format: str | None = None
    format_label: str | None = None
    # Парсер, которым будем читать. `null` при любом исходе, кроме удачного:
    # формат можно узнать и не уметь прочитать (выгрузка 1С по ссылке).
    importer_slug: str | None = None
    products: int | None = None
    with_price: int | None = None
    with_sku: int | None = None
    # Строки, которые не прочитались. Отдельным числом, а не сложенные с
    # `products`: «нашли 202 товара» на фиде из 223 это правда, из которой
    # компания сделает неверный вывод.
    skipped: int | None = None
    without_price: int | None = None
    without_sku: int | None = None
    samples: list[FeedProbeSample] = Field(default_factory=list)
    # Первые строки ответа. Без образца разговор о незнакомом формате
    # невозможен: «мы такой не знаем» компания не может проверить ничем.
    head: str | None = None
    message: str | None = None


class FeedSourceUpdate(BaseModel):
    url: HttpUrl | None = None
    # Соглашения магазина (NEC-547): что отличает конкретный магазин, а не его
    # формат. Меняются галочкой в админке, а не новым слагом и выкладкой.
    rules: dict | None = None
    title: str | None = Field(default=None, max_length=120)
    interval_hours: int | None = Field(default=None, ge=1)
    enabled: bool | None = None
    delete_missing: bool | None = None


class ParseReason(BaseModel):
    """Одна причина, по которой строки фида не разобрались, с числом и примерами."""

    # Код причины (NEC-548). Без него экран видит только текст и не может
    # предложить выход: «нет цены» чинит правило источника, «сломана строка» —
    # правка файла, и различить их по человеческой формулировке нельзя.
    # Строки, разобранные до появления кодов, приезжают как `unknown`.
    code: str = "unknown"
    reason: str
    count: int
    samples: list[str] = Field(default_factory=list)


class FeedSourceResponse(BaseModel):
    id: UUID
    company_id: int
    url: str
    # raw_url — ссылка как её ввели; url канонизирован для UNIQUE и запроса.
    raw_url: str | None = None
    title: str | None = None
    importer_slug: str
    interval_hours: int
    enabled: bool
    delete_missing: bool
    # Соглашения магазина (NEC-547). Пустой объект — «ничего особенного», и
    # это самый частый случай.
    rules: dict = Field(default_factory=dict)
    # Всегда "active": колонка осталась от снятых заявок на разбор.
    state: str = "active"
    last_sync_at: datetime | None = None
    next_sync_at: datetime | None = None
    last_sync_status: str | None = None
    last_sync_error: str | None = None
    last_job_id: UUID | None = None
    # Аккаунт компании удалён, фид стоит до восстановления (миграция 034).
    # `enabled` при этом показывает, что вернётся после него.
    account_deleted_at: datetime | None = None
    # Сколько строк последнего импорта ждут сопоставления категорий. Без этого
    # карточка фида показывала «ок» при нуле загруженных товаров.
    pending_category_count: int = 0
    # Почему строки не разобрались: `[{reason, count, samples}]`, самая массовая
    # причина первой. Причина известна системе с первой же синхронизации, но
    # лежала только в jobs.stats — то есть была недоступна единственному, кто
    # может её починить: компании и её поставщику.
    parse_reasons: list[ParseReason] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class FeedSourceListResponse(BaseModel):
    company_id: int
    feeds: list[FeedSourceResponse]


class RuleSample(BaseModel):
    """Товар, у которого цена появилась именно от правила.

    Число убеждает, примеры проверяются: человек сверяет их с витриной магазина.
    """

    sku: str
    name: str
    price: str
    # Прежняя цена, если правило её не добавило, а поменяло (типы цен 1С).
    # «Было 500, стало 900» проверяется по витрине, а просто «900» ни о чём не
    # говорит.
    price_before: str | None = None
    # Цена «от» — товар под заказ, и покупатель увидит её с этим префиксом.
    is_custom: bool = False


class RuleSuggestion(BaseModel):
    rules: dict
    total: int
    with_price_now: int
    with_price_after: int
    adds: int
    # Сколько товаров получат ДРУГУЮ цену. У Tilda обычно ноль (правило цену
    # добавляет), у 1С — главное число: цена есть у всех, вопрос чья.
    changes: int = 0
    # Не «правило всё чинит», а «после него останется столько-то».
    still_without_price: int
    # Название типа цены, как его назвал магазин, и сколько товаров его несут.
    # Только у 1С: у Tilda выбирать не из чего, шаблон один.
    name: str | None = None
    covers: int | None = None
    samples: list[RuleSample] = Field(default_factory=list)


class WarehouseOption(BaseModel):
    """Склад выгрузки: ид, название магазина и сколько на нём лежит.

    Не подсказка, а вариант: складов магазин держит сколько угодно, и правило
    `stock.warehouses` собирается из галочек на экране. `name` пуст, когда
    склад встречается в остатках, но в справочнике не объявлен — умолчать о
    таком нельзя, иначе часть суммы не собрать ни одним сочетанием галочек.
    """

    id: str
    name: str | None = None
    products: int
    # Строкой: 0.001 кг не должен доехать до экрана как 0.0009999999.
    quantity: str


class SkuFieldOption(BaseModel):
    """Поле артикула и у скольких товаров оно заполнено.

    `Ид` есть всегда, `Артикул` часто пуст. Поле, заполненное у трети каталога,
    ошибки не даст ни одной: две трети товаров просто уедут без артикула.
    """

    source: str
    covers: int
    total: int


class RuleSuggestionsResponse(BaseModel):
    feed_source_id: UUID
    current_rules: dict = Field(default_factory=dict)
    suggestions: list[RuleSuggestion] = Field(default_factory=list)
    # Склады и поля артикула стоят отдельно от подсказок по цене: правило
    # склада цену не меняет, и пройдя через тот же предпросмотр, оно показало
    # бы «изменится у 0» — то есть убедило бы админа, что не работает.
    warehouses: list[WarehouseOption] = Field(default_factory=list)
    sku_fields: list[SkuFieldOption] = Field(default_factory=list)
    # Почему предлагать нечего: no_feed | unreadable | nothing_to_offer.
    # Пустой список без причины экран прочитать не может: «ещё не качали» и
    # «всё и так в порядке» — разные ответы с разными следующими шагами.
    reason: str | None = None


class CategoryMappingResponse(BaseModel):
    id: int
    source_path_raw: str
    source_path_norm: str
    target_category_id: int | None = None
    product_count: int = 0
    # Несколько имён товаров под этим путём: сами товары не грузятся, пока путь
    # не сопоставлен, и посмотреть их больше негде.
    sample_names: list[str] = Field(default_factory=list)
    last_seen_at: datetime


class CategoryMappingListResponse(BaseModel):
    company_id: int
    mappings: list[CategoryMappingResponse]


class CategoryMappingUpsertRequest(BaseModel):
    source_path: str = Field(min_length=1)
    target_category_id: int | None = None

    @field_validator("source_path")
    @classmethod
    def _reject_blank_normalized(cls, v: str) -> str:
        # "   " / " > " проходят min_length, но нормализуются в "" — такой ключ
        # схлопнул бы все пробельные пути в одну junk-строку с source_path_norm="".
        if not normalize_path(v):
            raise ValueError("source_path must contain a non-empty category segment")
        return v


class CategoryMappingBatchRequest(BaseModel):
    source_paths: list[str] = Field(min_length=1, max_length=500)
    target_category_id: int | None = None

    @field_validator("source_paths")
    @classmethod
    def _reject_blank_normalized(cls, v: list[str]) -> list[str]:
        if any(not normalize_path(p) for p in v):
            raise ValueError("every source_path must contain a non-empty category segment")
        return v


class CategoryRetargetRequest(BaseModel):
    from_category_id: int
    to_category_id: int


class CategoryRetargetBackRequest(BaseModel):
    """Откат слияния: вернуть на источник ровно перечисленные папки.

    Отдельный запрос и отдельный адрес, а не поле в обычном retarget. Лишние
    поля pydantic молча выбрасывает, так что импортёр прошлой сборки принял бы
    такой вызов и перевёл на источник ВСЕ папки, смотрящие на цель, включая
    те, которые к слиянию отношения не имеют. На незнакомый адрес он отвечает
    404, и api-server просто ничего не делает: в окне выката это разница между
    «папки остались на цели» и «папки чужих слияний уехали».
    """

    from_category_id: int
    to_category_id: int
    mapping_ids: list[int]


class CategoryRetargetResponse(BaseModel):
    retargeted: int
    # Поимённо, чтобы откат слияния мог вернуть ровно эти папки: по одному
    # числу операцию назад не отыграть.
    mapping_ids: list[int]
