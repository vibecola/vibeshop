"""Модели проектов, заявок дизайнера и предложений поставщиков.

Суммы передаются целым числом копеек. Публичные для компании поля перечислены
в её моделях отдельно от моделей дизайнера.
"""

from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from fastapi import Path
from pydantic import AwareDatetime, BaseModel, Field, StringConstraints, model_validator

# Границы колонок: число сверх них иначе доехало бы до asyncpg и стало бы 500, а не 422.
MAX_DB_ID = 2_147_483_647
MAX_BIGINT = 9_223_372_036_854_775_807

PathId = Annotated[int, Path(ge=1, le=MAX_DB_ID)]

# Сколько раз спрашивать нейросеть о заявке. Здесь, а не в сервисе: число нужно и
# категоризатору, и запросу догоняющего прохода, а репозиторий сервисы не импортирует.
MAX_CATEGORY_ATTEMPTS = 2


class ContactMode(StrEnum):
    DESIGNER = "designer"
    CLIENT = "client"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class RequestStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"
    CANCELLED = "cancelled"


class CategorySource(StrEnum):
    PENDING = "pending"
    AI = "ai"
    DESIGNER = "designer"
    FAILED = "failed"


class OfferStatus(StrEnum):
    SENT = "sent"
    REJECTED = "rejected"
    ACCEPTED = "accepted"


class ValueKind(StrEnum):
    PERCENT = "percent"
    AMOUNT = "amount"


class FileKind(StrEnum):
    PDF = "pdf"
    IMAGE = "image"


class FileStatus(StrEnum):
    PENDING = "pending"
    READY = "ready"


# ---------------------------------------------------------------------------
# Проекты и файлы (дизайнер)
# ---------------------------------------------------------------------------


class ProjectUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=120)
    client_note: str | None = Field(None, max_length=500)
    city_id: int | None = None
    budget_kopecks: int | None = Field(None, ge=0, le=MAX_BIGINT)
    deadline: date | None = None
    contact_mode: ContactMode | None = None
    client_name: str | None = Field(None, max_length=100)
    client_phone: str | None = Field(None, max_length=32)
    designer_phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None


class ProjectFileResponse(BaseModel):
    id: int
    url: str
    thumbnail_url: str | None = None
    kind: FileKind
    original_name: str
    size_bytes: int
    sort_order: int
    status: FileStatus


class FileInitRequest(BaseModel):
    original_name: str = Field(min_length=1, max_length=200)
    size_bytes: int = Field(ge=1, le=52_428_800)


class PdfUploadResponse(BaseModel):
    """Подписанная форма для PDF и адрес, под которым файл окажется в бакете."""

    url: str
    fields: dict[str, str]
    file_url: str


class UploadedFile(BaseModel):
    """Файл, загруженный заранее (`POST /procurement/files/...`) и привязываемый к проекту.

    Адреса пишет клиент, поэтому сервис сверяет их с папкой бакета и самим объектом.
    """

    url: str = Field(min_length=1, max_length=1000)
    thumbnail_url: str | None = Field(None, max_length=1000)
    kind: FileKind
    original_name: str = Field(min_length=1, max_length=200)


class UploadedFileResponse(UploadedFile):
    size_bytes: int


class FilesAttach(BaseModel):
    files: list[UploadedFile] = Field(min_length=1, max_length=20)


class FileOrder(BaseModel):
    file_ids: list[Annotated[int, Field(ge=1, le=MAX_DB_ID)]] = Field(max_length=20)


# ---------------------------------------------------------------------------
# Заявки и проект (дизайнер)
# ---------------------------------------------------------------------------

# Пробелы снимаются до проверки длины: текст из одних пробелов дал бы пустую заявку.
RequestText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
RequestItemText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]

# Заявок в проекте всего и за один запрос.
MAX_REQUESTS_PER_PROJECT = 60
MAX_REQUESTS_PER_CALL = 30
# Общих файлов проекта.
MAX_FILES_PER_PROJECT = 20


class ParseRequest(BaseModel):
    """Свободный текст дизайнера: «нужны люстра в гостиную и два кресла»."""

    text: RequestText


class ParsedRequest(BaseModel):
    text: str
    # null — нейросеть не нашла категорию: дизайнер выберет сам или её поставит фоновый проход.
    category_id: int | None = None
    category_name: str | None = None
    # Сколько компаний продаёт в этой категории.
    companies_count: int | None = None


class ParseResponse(BaseModel):
    title: str
    requests: list[ParsedRequest]
    # false — нейросеть не ответила, текст поделён по строкам без категорий.
    recognized: bool


class ReviewRequestItem(BaseModel):
    text: RequestItemText
    category_id: int | None = Field(None, ge=1, le=MAX_DB_ID)
    category_source: Literal["ai", "designer"] | None = None


class ReviewRequest(BaseModel):
    requests: list[ReviewRequestItem] = Field(min_length=1, max_length=MAX_REQUESTS_PER_CALL)


class ReviewResponse(BaseModel):
    requests: list[ParsedRequest]


class RequestInput(BaseModel):
    """Новая заявка: текст и категория обязательны.

    Заявка без категории не видна ни одной компании — мастер не отправит такую,
    а сервер не примет: то, что разбор не понял, дизайнер выбирает сам или убирает.
    """

    budget_kopecks: int | None = Field(None, ge=0, le=MAX_BIGINT)
    deadline: date | None = None
    text: RequestItemText
    category_id: int | None = Field(None, ge=1, le=MAX_DB_ID)
    # `ai` — категорию предложил разбор и дизайнер её не менял.
    category_source: Literal["ai", "designer"] | None = None

    @model_validator(mode="after")
    def _category_required(self) -> "RequestInput":
        if self.category_id is None:
            raise ValueError(f"Выберите категорию заявки «{self.text[:60]}»")
        return self


class RequestsAdd(BaseModel):
    requests: list[RequestInput] = Field(min_length=1, max_length=MAX_REQUESTS_PER_CALL)


class RequestUpdate(BaseModel):
    text: RequestItemText | None = None
    category_id: int | None = Field(None, ge=1, le=MAX_DB_ID)
    # true — закрыть (нашли, больше не нужно), false — открыть снова.
    closed: bool | None = None
    budget_kopecks: int | None = Field(None, ge=0, le=MAX_BIGINT)
    deadline: date | None = None


class RequestSplit(BaseModel):
    expected_updated_at: AwareDatetime
    source_text: RequestItemText
    requests: list[RequestInput] = Field(min_length=2, max_length=MAX_REQUESTS_PER_CALL)


class RequestResponse(BaseModel):
    id: int
    text: str
    category_id: int | None = None
    category_name: str | None = None
    category_source: CategorySource
    is_closed: bool
    is_replaced: bool = False
    updated_at: datetime | None = None
    sort_order: int = 0
    closed_at: datetime | None = None
    # Сколько компаний продаёт в категории заявки; null, пока категории нет.
    companies_count: int | None = None
    # Сколько компаний предложили товар именно по этой заявке.
    offers_count: int = 0
    created_at: datetime


class ProjectCreate(BaseModel):
    idempotency_key: UUID | None = None
    source_text: RequestText | None = None
    # Название видит только дизайнер; пустое берётся из текста первой заявки.
    title: str | None = Field(None, max_length=120)
    requests: list[RequestInput] = Field(min_length=1, max_length=MAX_REQUESTS_PER_CALL)
    # Фото и планы, загруженные заранее; привязываются в транзакции создания.
    files: list[UploadedFile] = Field(default_factory=list, max_length=MAX_FILES_PER_PROJECT)
    client_note: str | None = Field(None, max_length=500)
    city_id: int = Field(ge=1, le=MAX_DB_ID)
    budget_kopecks: int | None = Field(None, ge=0, le=MAX_BIGINT)
    deadline: date | None = None
    contact_mode: ContactMode = ContactMode.DESIGNER
    client_name: str | None = Field(None, max_length=100)
    client_phone: str | None = Field(None, max_length=32)
    designer_phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=32)] | None = None


class RequestSummary(BaseModel):
    """Строка заявки в карточке проекта: сколько предложений и выбрано ли что-то."""

    text: str
    offers_count: int = 0
    selected: bool = False


class ProjectListItem(BaseModel):
    id: int
    title: str
    # active — открыт, archived — дизайнер закрыл проект.
    status: ProjectStatus
    city_id: int | None = None
    city_name: str | None = None
    budget_kopecks: int | None = None
    deadline: date | None = None
    # Миниатюра первой готовой картинки проекта.
    cover_url: str | None = None
    files_count: int = 0
    requests_count: int
    open_requests_count: int
    request_previews: list[str] = []
    # Первые три заявки с их состоянием; только в списке проектов.
    request_summaries: list[RequestSummary] = []
    # Заявки, на которые есть хотя бы одно предложение.
    requests_with_offers_count: int = 0
    opened_count: int = 0
    selected_count: int = 0
    responded_count: int = 0
    companies_count: int = 0
    offers_count: int
    new_offers_count: int
    # Сообщения компаний, которые дизайнер ещё не открыл, по всем заявкам проекта.
    unread_messages_count: int = 0
    # Последнее событие от компаний (предложение или сообщение); без них — создание проекта.
    last_activity_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class ProjectListResponse(BaseModel):
    items: list[ProjectListItem]
    total: int
    offset: int
    limit: int


class CategoryOption(BaseModel):
    id: int
    name: str
    path: str
    # Сколько компаний увидит заявку в этой категории, поддерево учтено.
    companies_count: int


class DesignerNewCount(BaseModel):
    count: int


# ---------------------------------------------------------------------------
# Предложения: что видит дизайнер
# ---------------------------------------------------------------------------


class OfferCompany(BaseModel):
    slug: str | None = None
    id: int
    name: str
    logo_url: str | None = None


class OfferItemKind(StrEnum):
    PRODUCT = "product"  # товар из каталога компании на сайте
    CUSTOM = "custom"  # товар вне каталога: товара в каталоге нет, всё описано в предложении


class OfferItemFile(BaseModel):
    url: str
    thumbnail_url: str | None = None
    kind: FileKind
    original_name: str
    size_bytes: int = 0


class OfferItemResponse(BaseModel):
    kind: OfferItemKind = OfferItemKind.PRODUCT
    # У товара вне каталога товара нет: null.
    product_id: int | None = None
    name: str
    # Только у товара вне каталога: у товара каталога описание в его карточке.
    description: str | None = None
    image_url: str | None = None
    files: list[OfferItemFile] = []
    # Цена каталога на момент ответа компании; у товара вне каталога — цена, которую назвала компания.
    price_kopecks: int | None = None
    # «от 12 000 ₽» — только у товара вне каталога.
    price_from: bool = False
    discount_kind: ValueKind | None = None
    discount_value: int | None = None
    final_price_kopecks: int | None = None
    # Товар сейчас опубликован и не удалён; снятый остаётся в предложении с пометкой.
    is_live: bool
    # Текущая цена каталога, если она разошлась с названной.
    catalog_price_kopecks: int | None = None


class OfferRevisionItem(BaseModel):
    """Позиция на момент ревизии: название из снимка, товара может уже не быть в предложении."""

    product_id: int | None = None
    custom: bool = False
    name: str | None = None
    price_kopecks: int | None = None
    price_from: bool = False
    discount_kind: ValueKind | None = None
    discount_value: int | None = None
    final_price_kopecks: int | None = None


class DesignerOfferItem(OfferItemResponse):
    # Цена и скидка до последнего изменения; null — цена не менялась. Компании не отдаётся.
    previous: OfferRevisionItem | None = None


class OfferReward(BaseModel):
    kind: ValueKind
    value: int


class OfferRevisionChangeType(StrEnum):
    ITEM_ADDED = "item_added"
    ITEM_REMOVED = "item_removed"
    ITEM_CHANGED = "item_changed"
    # Товар вне каталога: описание или файлы, цена та же.
    ITEM_DETAILS_CHANGED = "item_details_changed"
    REWARD_CHANGED = "reward_changed"
    DELIVERY_TERMS_CHANGED = "delivery_terms_changed"
    SERVICE_TERMS_CHANGED = "service_terms_changed"
    TERMS_CHANGED = "terms_changed"
    DELIVERY_DATE_CHANGED = "delivery_date_changed"


class OfferRevisionChange(BaseModel):
    type: OfferRevisionChangeType
    # Позиция, вознаграждение или текст условий, смотря по type; null — значения не было.
    before: OfferRevisionItem | OfferReward | str | None = None
    after: OfferRevisionItem | OfferReward | str | None = None


class OfferRevisionKind(StrEnum):
    SENT = "sent"
    UPDATED = "updated"
    WITHDRAWN = "withdrawn"


class OfferRevision(BaseModel):
    id: int
    kind: OfferRevisionKind
    created_at: datetime
    items: list[OfferRevisionItem]
    reward_kind: ValueKind | None = None
    reward_value: int | None = None
    delivery_terms: str | None = None
    service_terms: str | None = None
    changes: list[OfferRevisionChange]


class OfferHistoryResponse(BaseModel):
    offer_id: int
    # От новых к старым.
    revisions: list[OfferRevision]


class OfferResponse(BaseModel):
    id: int
    company: OfferCompany
    status: OfferStatus
    items: list[DesignerOfferItem]
    delivery_terms: str | None = None
    service_terms: str | None = None
    comment: str | None = None
    terms: str | None = None
    delivery_date: date | None = None
    manager_name: str
    manager_phone: str
    reward_kind: ValueKind | None = None
    reward_value: int | None = None
    created_at: datetime
    updated_at: datetime
    is_new: bool
    # Пометка «Изменено» не гаснет после просмотра: дизайнер должен видеть, что менялось.
    is_changed: bool = False
    changes_count: int = 0
    # Заявка изменилась после ответа.
    is_outdated: bool = False
    accepted_at: datetime | None = None
    # Снимок на момент выбора: выбранное не зависит от каталога и поздних правок компании.
    accepted_snapshot: dict | None = None
    # Компания изменила предложение после того, как его выбрали.
    changed_after_accept: bool = False


# Итог заявки для ответившей компании (см. utils/procurement_outcome).
OfferOutcome = Literal["won", "lost", "cancelled"]
CompanyOfferStatus = Literal["sent", "accepted"]


class RequestContact(BaseModel):
    mode: ContactMode
    # Имени заказчика может не быть: null, а не пустая строка.
    name: str | None = None
    phone: str | None = None
    specialist_id: int | None = None


class DesignerRequest(RequestResponse):
    status: RequestStatus
    budget_kopecks: int | None = None
    deadline: date | None = None
    offers: list[OfferResponse] = []
    opened_count: int = 0


class ProjectResponse(ProjectListItem):
    designer_phone: str | None = None
    client_note: str | None = None
    contact_mode: ContactMode
    client_name: str | None = None
    client_phone: str | None = None
    contact: RequestContact
    files: list[ProjectFileResponse] = []
    requests: list[DesignerRequest] = []


# ---------------------------------------------------------------------------
# Предложения: что присылает и видит компания
# ---------------------------------------------------------------------------


# Товаров в одном предложении: оно отвечает на одну заявку.
MAX_OFFER_ITEMS = 40
# Файлов у одной товара вне каталога: фото и PDF вместе.
MAX_FILES_PER_OFFER_ITEM = 10

CustomItemName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
CustomItemText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=3000)]


class OfferItemInput(BaseModel):
    """Товар каталога (`product_id`) или товар вне каталога (`name` + `price_kopecks`).

    Характеристик у товара вне каталога нет: всё, что компания хочет сказать, — в описании и файлах.
    """

    product_id: int | None = Field(None, ge=1, le=MAX_DB_ID)
    name: CustomItemName | None = None
    description: CustomItemText | None = None
    price_kopecks: int | None = Field(None, ge=1, le=MAX_BIGINT)
    price_from: bool = False
    files: list[UploadedFile] = Field(default_factory=list, max_length=MAX_FILES_PER_OFFER_ITEM)
    discount_kind: ValueKind | None = None
    discount_value: int | None = Field(None, ge=1, le=MAX_DB_ID)

    @property
    def is_custom(self) -> bool:
        return self.product_id is None

    @model_validator(mode="after")
    def _check_kind(self):
        if self.product_id is not None:
            # Название, цену и фото товара каталога берём из карточки, не из формы.
            if self.name or self.description or self.price_kopecks is not None or self.price_from or self.files:
                raise ValueError("У товара из каталога название, цена и файлы берутся из карточки")
            return self
        if not self.name:
            raise ValueError("Укажите название товара")
        if self.price_kopecks is None:
            raise ValueError(f"Укажите цену товара «{self.name}»")
        if self.description == "":
            self.description = None
        return self


class OfferInput(BaseModel):
    items: list[OfferItemInput] = Field(min_length=1, max_length=MAX_OFFER_ITEMS)
    delivery_terms: str | None = Field(None, max_length=300)
    service_terms: str | None = Field(None, max_length=1000)
    comment: str | None = Field(None, max_length=1000)
    # Одно поле вместо трёх выше; старые принимаются, пока клиенты не перешли.
    terms: str | None = Field(None, max_length=2000)
    delivery_date: date | None = None
    manager_name: str = Field(min_length=1, max_length=100)
    manager_phone: str = Field(min_length=1, max_length=32)
    reward_kind: ValueKind | None = None
    reward_value: int | None = Field(None, ge=1, le=MAX_DB_ID)

    @model_validator(mode="after")
    def _check_pairs(self):
        seen: set[int | str] = set()
        for item in self.items:
            if (item.discount_kind is None) != (item.discount_value is None):
                raise ValueError("Скидка указана не полностью")
            if item.discount_kind == ValueKind.PERCENT and not 1 <= item.discount_value <= 100:
                raise ValueError("Процент от 1 до 100")
            # Товар вне каталога узнаётся по названию: по нему же история предложения сравнивает правки.
            key = item.product_id if item.product_id is not None else f"custom:{item.name.casefold()}"
            if key in seen:
                raise ValueError("Товар повторяется")
            seen.add(key)
        if (self.reward_kind is None) != (self.reward_value is None):
            raise ValueError("Вознаграждение указано не полностью")
        if self.reward_kind == ValueKind.PERCENT and not 1 <= self.reward_value <= 99:
            raise ValueError("Процент от 1 до 99")
        return self


class CompanyOfferResponse(BaseModel):
    """Предложение в кабинете компании с доступным ей статусом."""

    id: int
    status: CompanyOfferStatus
    items: list[OfferItemResponse]
    delivery_terms: str | None = None
    service_terms: str | None = None
    comment: str | None = None
    terms: str | None = None
    delivery_date: date | None = None
    manager_name: str
    manager_phone: str
    reward_kind: ValueKind | None = None
    reward_value: int | None = None
    created_at: datetime
    updated_at: datetime


class RequestSpecialist(BaseModel):
    id: int
    full_name: str
    avatar_url: str | None = None


class RequestMatch(BaseModel):
    """Почему заявка в ленте компании: по товарам каталога или по направлению из описания (236)."""

    kind: Literal["catalog", "direction"]
    catalog_products: int | None = None
    direction: str | None = None


class CompanyRequestListItem(BaseModel):
    designer_name: str | None = None
    designer_avatar_url: str | None = None
    last_activity_at: datetime | None = None
    last_message_preview: str | None = None
    needs_attention: bool = False
    id: int
    title: str
    text: str
    category_id: int | None = None
    category_name: str | None = None
    budget_kopecks: int | None = None
    deadline: date | None = None
    city_name: str | None = None
    status: RequestStatus
    created_at: datetime
    # Когда заявку закрыли или отменили; у открытого None.
    closed_at: datetime | None = None
    my_offer_status: CompanyOfferStatus | None = None
    files_count: int
    # Заявку изменили после предложения компании.
    changed_since_offer: bool = False
    outcome: OfferOutcome | None = None
    # Компания ещё не видела заявку или её изменения.
    is_unread: bool = False
    # Сообщения дизайнера, которые компания ещё не открыла.
    unread_messages_count: int = 0
    # Сколько компаний уже откликнулось на эту заявку.
    offers_count: int = 0
    match: RequestMatch | None = None


class CompanyRequestListResponse(BaseModel):
    items: list[CompanyRequestListItem]
    total: int
    offset: int
    limit: int


class CompanyRequestResponse(CompanyRequestListItem):
    files: list[ProjectFileResponse] = []
    contact: RequestContact
    specialist: RequestSpecialist
    my_offer: CompanyOfferResponse | None = None
    reward_allowed: bool


class CompanyCategory(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    has_products: bool


class CompanyContactInput(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=32)]


class CompanyContact(BaseModel):
    id: int
    name: str
    phone: str


class NewCountResponse(BaseModel):
    count: int


class CompanyUnreadMessage(BaseModel):
    request_id: int
    designer: str | None = None
    text: str | None = None


class CompanyTabCounts(BaseModel):
    """Заявок на каждой вкладке компании, без поиска и категории."""

    new: int
    mine: int
    won: int
    closed: int
    unread_chats: dict[str, int] = Field(default_factory=dict)
    unread_chat_count: int = 0
    unread_message: CompanyUnreadMessage | None = Field(default=None, exclude_if=lambda value: value is None)


# ---------------------------------------------------------------------------
# Обсуждение заявки (чат дизайнера и компании)
# ---------------------------------------------------------------------------

MessageSenderRole = Literal["designer", "company", "system"]


# Вложений в одном сообщении обсуждения: столько же, сколько у своей позиции предложения.
MAX_MESSAGE_FILES = 10
# Страница обсуждения: открытие ветки приносит последние сообщения, старшие догружаются
# листанием вверх. Вся ветка разом росла без предела и перечитывалась на каждом сигнале.
THREAD_PAGE_DEFAULT = 50
THREAD_PAGE_MAX = 100


class ProcurementMessageCreate(BaseModel):
    """Сообщение обсуждения: текст, вложения или и то и другое (фото без подписи — тоже сообщение)."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000)] = ""
    quote_text: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] | None = None
    quote_sender: Annotated[str, StringConstraints(strip_whitespace=True, max_length=120)] | None = None
    # Загружены заранее теми же ручками, что файлы проекта и предложения; сервис сверяет их с бакетом.
    files: list[UploadedFile] = Field(default_factory=list, max_length=MAX_MESSAGE_FILES)

    @model_validator(mode="after")
    def _text_or_files(self):
        if not self.text and not self.files:
            raise ValueError("Напишите сообщение или приложите файл")
        return self


class ProcurementMessageEdit(BaseModel):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class ProcurementMessageResponse(BaseModel):
    id: int
    request_id: int
    company_id: int
    sender_role: MessageSenderRole
    text: str
    quote_text: str | None = None
    quote_sender: str | None = None
    read_at: datetime | None = None
    created_at: datetime
    # Когда сообщение правили; `None` — не правили. Первую редакцию экран не получает.
    edited_at: datetime | None = None
    # Фото и PDF сообщения; текст при них может быть пустым.
    files: list[OfferItemFile] = Field(default_factory=list)


class ProcurementThreadSummary(BaseModel):
    request_id: int
    company_id: int
    company_name: str
    company_logo_url: str | None = None
    messages_count: int
    unread_count: int
    last_message_text: str
    last_sender_role: MessageSenderRole
    last_message_at: datetime


class ProcurementMessageListResponse(BaseModel):
    request_id: int
    company_id: int
    messages: list[ProcurementMessageResponse]
    unread_count: int = 0
    # Есть ли сообщения старше первого в `messages`: экран догрузит их по `before_id`.
    has_more: bool = False
    # Сколько сообщений в ветке всего, а не на странице.
    total: int = 0

