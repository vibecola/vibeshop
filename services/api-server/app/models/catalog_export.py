"""Выгрузка каталога компании в официальный шаблон импорта."""

from decimal import Decimal

from pydantic import BaseModel, Field

# Сколько строк отдаётся за один запрос импортёру. Страница — это ещё и
# вложенные фото с характеристиками, так что тысяча товаров — несколько МБ JSON.
EXPORT_PAGE_MAX = 2000


class ExportScope(BaseModel):
    """Что выгружать.

    `category_ids` — выбранные категории вместе с подкатегориями, `None` — все.
    `include_uncategorized` — товары, чья папка ещё ждёт категории: фильтр по
    категориям их не поймает, у них её нет.
    """

    category_ids: list[int] | None = Field(None, max_length=500)
    include_uncategorized: bool = True


class ExportPageRequest(ExportScope):
    company_id: int = Field(..., ge=1)
    after_id: int = Field(0, ge=0)
    limit: int = Field(1000, ge=1, le=EXPORT_PAGE_MAX)


class ExportAttribute(BaseModel):
    name: str
    value: str
    axis: bool = False


class ExportProduct(BaseModel):
    id: int
    sku: str | None
    name: str
    price: Decimal | None
    old_price: Decimal | None
    quantity: Decimal | None
    unit: str | None
    brand: str | None
    is_custom: bool
    is_published: bool | None
    about_product: str | None
    equipment: str | None
    warranty: str | None
    extra_info: str | None
    description: str | None
    group_id: int
    import_group_key: str | None
    group_size: int
    category_id: int | None
    # import — категория идёт от папки, manual — её выбрал человек.
    category_source: str
    source_category_norm: str | None
    images: list[str] = []
    attributes: list[ExportAttribute] = []


class ExportPageResponse(BaseModel):
    products: list[ExportProduct]
    # id последнего товара страницы; None — страниц больше нет.
    next_after_id: int | None
    # Сколько товаров во всей выгрузке — только на первой странице.
    total: int | None = None
    # Полный путь «Корень / … / Лист» для категорий страницы.
    categories: dict[int, str] = {}


class ExportCategoryCount(BaseModel):
    id: int
    path: str
    products: int
    # Из них без артикула: в файл они не попадут.
    without_sku: int = 0
    is_verified: bool


class ExportOverviewResponse(BaseModel):
    """Из чего выбирать: категории, в которых у компании есть товары."""

    total: int
    uncategorized: int
    # Без артикула — во всём каталоге и среди товаров без категории. Такие
    # товары выгрузка пропускает, и экран говорит об этом до скачивания.
    without_sku: int = 0
    uncategorized_without_sku: int = 0
    categories: list[ExportCategoryCount]
