from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.mixins import AbsoluteUrlsMixin


def _normalize_attributes(
    attrs: dict[str, str | list[str]] | None,
) -> dict[str, str | list[str]] | None:
    """Нормализует ключи атрибутов: первая буква заглавная, остальные строчные.
    Предотвращает дубли вида 'ЦВЕТ' и 'Цвет'.

    Значение — строка или список строк: у товара может быть несколько значений
    одной характеристики («Цвет: Хром, Белый» после разбора набора, NEC-591), и
    карточка отправляет их все, иначе при сохранении выжило бы последнее."""
    if attrs is None:
        return None
    return {
        k.capitalize(): [x.capitalize() for x in v] if isinstance(v, list) else v.capitalize()
        for k, v in attrs.items()
    }


def _normalize_attr_names(names: list[str] | None) -> list[str] | None:
    if names is None:
        return None
    return [n.capitalize() for n in names]

# --- Product Image Schemas ---

# Фотографий у одного товара. Одно место для трёх проверок: тело запроса на
# привязку, лимит в репозитории и текст ошибки в сервисе.
MAX_PRODUCT_IMAGES = 8

class ProductImageBase(BaseModel):
    product_id: int
    image_url: str = Field(..., max_length=500)
    alt_text: str | None = Field(None, max_length=255)
    sort_order: int = 0

class ProductImageCreate(ProductImageBase):
    pass

class ProductImageUpdate(BaseModel):
    image_url: str | None = None
    alt_text: str | None = None
    sort_order: int | None = None

class ProductImageResponse(AbsoluteUrlsMixin, ProductImageBase):
    id: int
    thumbnail_url: str | None = None
    created_at: datetime | None = None

class ProductImageReorderItem(BaseModel):
    """Один элемент списка переупорядочивания изображений"""
    id: int = Field(..., gt=0)
    sort_order: int = Field(..., ge=0)

class ProductImagesReorder(BaseModel):
    """Тело запроса для переупорядочивания изображений товара"""
    images: list[ProductImageReorderItem] = Field(..., min_length=1)


class ProductImageFile(BaseModel):
    """Загруженное фото, ещё не привязанное к товару: адреса оригинала и превью."""
    image_url: str = Field(..., max_length=500)
    thumbnail_url: str = Field(..., max_length=500)


class ProductImagesAttach(BaseModel):
    """Тело запроса для привязки заранее загруженных фото к товару (в этом порядке)."""
    images: list[ProductImageFile] = Field(..., min_length=1, max_length=MAX_PRODUCT_IMAGES)


# --- Product Attribute Schemas ---

class ProductAttributeReorderItem(BaseModel):
    id: int = Field(..., gt=0)
    sort_order: int = Field(..., ge=0)

class ProductAttributesReorder(BaseModel):
    attributes: list[ProductAttributeReorderItem] = Field(..., min_length=1)


# --- Product Schemas ---

class ProductBase(BaseModel):
    product_group_id: int | None = Field(None, ge=1)
    category_id: int | None = Field(None, ge=1)
    name: str = Field(..., min_length=1, max_length=255)
    sku: str | None = Field(None, max_length=100)
    price: Decimal | None = Field(None, ge=0)
    description: str | None = None
    discount_percent: int | None = None
    old_price: Decimal | None = None
    is_published: bool = True
    is_custom: bool = False
    unit: str = Field("шт", max_length=50, description="Единица измерения товара (шт, м², кг и т.д.)")
    quantity: Decimal | None = Field(None, ge=0, description="Остаток: 0 = нет в наличии, None = товар под заказ")
    brand: str | None = Field(None, max_length=255, description="Бренд товара")
    about_product: str | None = Field(None, max_length=400)
    equipment: str | None = Field(None, max_length=300)
    warranty: str | None = Field(None, max_length=300)
    extra_info: str | None = Field(None, max_length=300)

class ProductCreate(ProductBase):
    attributes: dict[str, str | list[str]] | None = None
    variation_axis_attributes: list[str] | None = None

    @field_validator("attributes", mode="before")
    @classmethod
    def normalize_attributes(cls, v):
        return _normalize_attributes(v)

    @field_validator("variation_axis_attributes", mode="before")
    @classmethod
    def normalize_variation_axis(cls, v):
        return _normalize_attr_names(v)


class AdminProductCreate(ProductCreate):
    company_id: int | None = Field(None, ge=1)


class ProductUpdate(BaseModel):
    name: str | None = None
    sku: str | None = None
    description: str | None = None
    price: Decimal | None = None
    discount_percent: int | None = None
    old_price: Decimal | None = None
    is_published: bool | None = None
    is_custom: bool | None = None
    unit: str | None = Field(None, max_length=50, description="Единица измерения товара")
    quantity: Decimal | None = Field(None, ge=0, description="Остаток: 0 = нет в наличии, None = товар под заказ")
    brand: str | None = None
    about_product: str | None = Field(None, max_length=400)
    equipment: str | None = Field(None, max_length=300)
    warranty: str | None = Field(None, max_length=300)
    extra_info: str | None = Field(None, max_length=300)
    attributes: dict[str, str | list[str]] | None = None
    product_group_id: int | None = None
    variation_axis_attributes: list[str] | None = None

    @field_validator("attributes", mode="before")
    @classmethod
    def normalize_attributes(cls, v):
        return _normalize_attributes(v)

    @field_validator("variation_axis_attributes", mode="before")
    @classmethod
    def normalize_variation_axis(cls, v):
        return _normalize_attr_names(v)

class ProductAttributeOut(BaseModel):
    id: int
    attribute_id: int
    attribute_name: str
    # Единица нашей характеристики (`attributes.unit`) — справочно. В подпись
    # не идёт: «Длина» поставщика без единицы лежит в нашей «Длине» с «мм», и
    # подпись «Длина, мм: 10» у обоев с рулоном 10 м была бы нашей выдумкой.
    attribute_unit: str | None = None
    # Подпись для экрана — имя характеристики, как его прислал поставщик.
    # Выпущенные сборки приложения читают display_name раньше attribute_name;
    # переключение вариантов ищет по attribute_name.
    display_name: str | None = None
    display_value: str
    color_hex: str | None = None
    render_type: str = "button"
    base_color: str | None = None
    base_color_hex: str | None = None
    sort_order: int = 0
    is_variation_axis: bool = False

    @model_validator(mode="after")
    def _label_is_the_name(self) -> "ProductAttributeOut":
        if self.display_name is None:
            self.display_name = self.attribute_name
        return self


class VariationAttr(BaseModel):
    attr_name: str
    render_type: str = "button"
    attr_value: str
    color_hex: str | None = None
    base_color: str | None = None
    base_color_hex: str | None = None


class ProductVariantShort(AbsoluteUrlsMixin, BaseModel):
    """Краткая карточка варианта для отображения switcher'а на странице товара."""
    id: int
    name: str
    thumbnail_url: str | None = None
    image_url: str | None = None
    variation_attrs: list[VariationAttr] = []


class ProductContactItem(BaseModel):
    id: int
    name: str
    value: str


class ProductCompanyPhoneItem(BaseModel):
    """Телефон компании на карточке товара (для группировки по филиалам/городам)."""
    id: int
    name: str | None = None
    value: str
    branch_id: int | None = None
    city_id: int | None = None
    city_name: str | None = None


class ProductCompanyBranchItem(BaseModel):
    """Филиал компании на карточке товара."""
    id: int
    name: str | None = None
    address: str
    city_id: int | None = None
    city_name: str | None = None


class ProductCompanyInfo(AbsoluteUrlsMixin, BaseModel):
    id: int
    name: str | None = None
    about: str | None = None
    logo: str | None = None
    logo_thumbnail: str | None = None
    address: str | None = None
    contacts: list[ProductContactItem] = []
    phones: list[ProductCompanyPhoneItem] = []
    branches: list[ProductCompanyBranchItem] = []


class ProductResponse(ProductBase):
    id: int
    share_code: str | None = None
    share_url: str | None = None
    company_id: int
    created_at: datetime
    images: list[ProductImageResponse] = []
    attributes: list[ProductAttributeOut] = []
    variants: list[ProductVariantShort] = []
    company: ProductCompanyInfo | None = None
    # Скидка компании (NEC-612). price при ней уже снижена; old_price и
    # discount_percent — по-прежнему только собственная акция товара.
    price_before_company_discount: Decimal | None = None
    company_discount_percent: int | None = None
    company_discount_ends_at: datetime | None = None


class ProductCreateResponse(ProductResponse):
    warnings: list[str] = []


# --- Product List / Catalog Schemas ---

class ProductListParams(BaseModel):
    """Query-параметры для GET /products/ (каталог)"""
    city_id: int | None = None
    category_id: int | None = None
    room_id: int | None = None
    discount_only: bool = False
    attributes: dict | None = None
    search: str | None = None
    price_min: Decimal | None = None
    price_max: Decimal | None = None
    page: int = Field(1, ge=1)
    page_size: int = Field(20, ge=1, le=100)


class ProductListItem(AbsoluteUrlsMixin, BaseModel):
    """Элемент списка товаров (каталог)"""
    id: int
    name: str
    sku: str | None = None
    price: Decimal | None = None
    discount_percent: int | None = None
    old_price: Decimal | None = None
    unit: str = "шт"
    quantity: Decimal | None = None
    product_group_id: int
    is_published: bool
    created_at: datetime
    thumbnail_url: str | None = None
    variation_attrs: list[dict] = []


class ProductListResponse(BaseModel):
    """Ответ с пагинацией"""
    items: list[ProductListItem]
    total: int
    page: int
    page_size: int
    pages: int


# --- Import API Schemas ---

class ImportJobRef(BaseModel):
    """Какой прогон импортёра прислал запрос: для журнала действий.

    Оба поля необязательные. Импортёр старой версии их не шлёт, и его запросы
    обязаны проходить как раньше: номер задачи нужен журналу, а не записи.
    """

    job_id: UUID | None = None
    feed_source_id: UUID | None = None

    def job_ref(self) -> "ImportJobRef":
        # Запросы наследуют эту модель; сервису отдаётся только её часть, а не
        # тело целиком со списком товаров.
        return ImportJobRef(job_id=self.job_id, feed_source_id=self.feed_source_id)


class ImportProductItem(ProductCreate):
    model_config = ConfigDict(str_strip_whitespace=True)

    group_key: str = Field(..., min_length=1, max_length=255)
    sku: str = Field(..., min_length=1, max_length=100)
    # None — папка поставщика ещё не сопоставлена: товар пишется без категории
    # и не публичен, категорию присвоит сопоставление (services/import_categories.py).
    category_id: int | None = Field(None, ge=1)
    # Нормализованный путь папки поставщика (ключ очереди catalog-importer).
    source_category_norm: str | None = Field(None, max_length=1000)
    # Категория указана в файле пометкой `[#id]` (выгрузка в шаблон): это выбор
    # человека, а не цель папки. Группа получает её с `category_source='manual'`,
    # а путь папки у группы остаётся прежним.
    category_explicit: bool = False
    # Ссылки на фото из файла, в его порядке. Сами фото пишет отдельный шаг
    # (images-batch); здесь они нужны только для ответа `images_unchanged`.
    image_urls: list[str] | None = Field(None, max_length=50)
    product_group_id: int | None = None  # игнорируется при импорте
    is_published: bool = False  # всегда черновик


class ProductUpsertBatchRequest(ImportJobRef):
    company_id: int
    mode: Literal["validate", "apply"]
    products: list[dict] = Field(..., min_length=1, max_length=1000)


class ProductUpsertResultItem(BaseModel):
    product_id: int | None = None
    status: Literal["ok", "will_draft_pending_category", "created", "updated", "error"]
    # Поменялся ли документ товара в поиске: `updated` отдаётся и неизменённому
    # товару, а переиндексировать импортёр должен только изменённые.
    # None — validate или ошибка, где вопрос не стоит.
    changed: bool | None = None
    # Опубликован ли товар сейчас, после записи. Импортёр по нему говорит
    # компании, сколько товаров осталось черновиками и почему. None — не знаем.
    published: bool | None = None
    # У существующего товара ровно эти фото в этом порядке — импортёру незачем
    # заводить задачи на фото. Так приходит файл выгрузки каталога: в нём
    # ссылки на наш же бакет, и правка описаний не должна гонять воркер по
    # всем фото каталога. None — фото не прислали или сравнить не с чем.
    images_unchanged: bool | None = None
    errors: list[str] = []


class ProductUpsertBatchResponse(BaseModel):
    results: dict[str, ProductUpsertResultItem]  # sku → result


class ProductExistingSkusRequest(BaseModel):
    company_id: int
    skus: list[str] = Field(default_factory=list, max_length=50000)


class ProductExistingSkusResponse(BaseModel):
    existing_skus: list[str] = Field(default_factory=list)
    deletable_count: int = Field(
        default=0,
        description=(
            "Сколько товаров компании имеют SKU, которого нет среди переданных "
            "skus — столько удалит finalize при delete_missing=true. Превью до apply."
        ),
    )


class ImportImageItem(BaseModel):
    product_id: int
    image_urls: list[str] = Field(..., min_length=1, max_length=50)
    publish: bool
    # Товар создан этим же прогоном. Его первые фото и публикация в журнал не
    # пишутся: итог по новым товарам один, в отчёте о задаче.
    new_product: bool = False
    thumbnail_urls: list[str | None] | None = Field(
        None,
        description=(
            "Превью, по одному на каждый URL из image_urls (элемент может быть "
            "null). Пропущено целиком — превью не трогаем."
        ),
    )
    source_urls: list[str] | None = Field(
        None,
        description=(
            "Адреса тех же фото у поставщика, по одному на каждый URL из "
            "image_urls. По ним следующий импорт узнаёт, что набор в фиде "
            "прежний. Пропущено целиком — не трогаем."
        ),
    )

    @model_validator(mode="after")
    def _thumbnails_match_images(self):
        if self.thumbnail_urls is not None and len(self.thumbnail_urls) != len(
            self.image_urls
        ):
            raise ValueError("thumbnail_urls должен быть той же длины, что image_urls")
        if self.source_urls is not None and len(self.source_urls) != len(self.image_urls):
            raise ValueError("source_urls должен быть той же длины, что image_urls")
        return self


class ProductImagesBatchRequest(ImportJobRef):
    company_id: int
    images: list[ImportImageItem] = Field(..., min_length=1, max_length=500)


class ProductPublishIfReadyRequest(ImportJobRef):
    company_id: int
    publish_after_upload: bool
    new_product: bool = False


class ProductPublishIfReadyResponse(BaseModel):
    product_id: int
    published: bool
    reasons: list[str] = []
    # Включил ли публикацию именно этот вызов: документ товара в поиске
    # поменялся, и импортёр переиндексирует товар в конце задачи.
    changed: bool = False


class ProductFinalizeRequest(ImportJobRef):
    company_id: int
    all_skus: list[str] = Field(
        ...,
        min_length=1,
        description=(
            "Full list of SKUs from the imported file. When delete_missing=true, "
            "products of the company whose SKU is absent from this list are deleted."
        ),
    )
    delete_missing: bool = Field(
        False,
        description=(
            "Full catalog sync mode. Intended for companies that manage the whole "
            "product catalog through file import. If true, products missing from "
            "all_skus are deleted; partial files must use false."
        ),
    )
    reindex: bool = Field(
        True,
        description=(
            "Поставить полный ресинк товаров компании в Typesense. Импортёр, "
            "который сам переиндексирует изменённые товары в конце задачи "
            "(`/internal/import/products/reindex`), шлёт false; по умолчанию "
            "true — так работал импортёр до этого поля."
        ),
    )


class ImportJobReport(BaseModel):
    """Итог прогона импортёра — одна запись журнала на задачу.

    Числа приходят от импортёра: только он видит задачу целиком, а api-server
    получает её батчами. Исключение — «изменено» и «восстановлено»: их
    api-server считает сам по уже записанным событиям, потому что статус
    `updated` у импортёра означает «товар уже был», а не «товар поменялся».
    """

    company_id: int
    job_id: UUID
    feed_source_id: UUID | None = None
    status: str = Field(..., max_length=64)
    created: int = Field(0, ge=0)
    processed_existing: int = Field(0, ge=0)
    deleted: int = Field(0, ge=0)
    errors: int = Field(0, ge=0)
    pending_category: int = Field(0, ge=0)


class ProductReindexRequest(ImportJobRef):
    """Товары, которые поменял прогон импорта, — одна просьба на задачу."""

    company_id: int
    product_ids: list[int] = Field(default_factory=list, max_length=50000)
    # Импортёр насобирал больше, чем влезает в список, — или просит полный
    # проход по другой причине.
    full: bool = False
    # Задача создала или удалила товары: при точечном обновлении пересчитать
    # позиции в ленте всей компании. Полному проходу не нужно — он их считает.
    rerank: bool = False


class ProductReindexResponse(BaseModel):
    # none — менять нечего; targeted — только эти товары; full — вся компания.
    mode: Literal["none", "targeted", "full"]
    products: int


class DeletedProduct(BaseModel):
    product_id: int
    sku: str | None = None


class ProductFinalizeSummary(BaseModel):
    deleted_products: int = 0
    deleted_groups: int = 0
    resync_queued: bool = True
    deleted: list[DeletedProduct] = Field(default_factory=list)
