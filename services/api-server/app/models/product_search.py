"""DTO поиска товаров через api-server (docs/mobile-products-search-api.md).

Фильтры структурные, а не строка `filter_by`: сервер ищет своим ключом, и
склеенный клиентский фильтр мог бы обойти `is_public`. Ответ повторяет форму
ответа Typesense (`found`, `page`, `hits[].document`, `facet_counts`), чтобы
приложение разбирало его тем же кодом, что и прямой поиск.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from app.models.feed_products import INT32_MAX

_FilterValue = Annotated[str, StringConstraints(max_length=200)]
_Id = Annotated[int, Field(ge=1, le=INT32_MAX)]
# Цена в индексе — float, но приложение фильтрует целыми рублями.
_Price = Annotated[int, Field(ge=0, le=10**12)]
# Поле фильтра по характеристике — то, что отдаёт `GET /categories/{id}/filters`
# в `typesense_field`: `f_<имя>` (все значения строками) или `fn_<имя>` (числа).
# Имя уходит в filter_by без кавычек, поэтому только латиница, цифры и `_`.
_AttrField = Annotated[str, StringConstraints(pattern=r"^fn?_[a-z0-9_]{1,100}$")]
# Числа «от–до»: размеры в мм, мощность в Вт; потолок держит запись числа
# короткой и без экспоненты.
_AttrNumber = Annotated[float, Field(ge=-1e9, le=1e9, allow_inf_nan=False)]

MAX_PER_PAGE = 50
# Дальше 500-й страницы не листают; потолок держит offset в разумных пределах.
MAX_PAGE = 500
MAX_ATTRIBUTE_FILTERS = 20
MAX_FACET_ATTRIBUTES = 30


def is_numeric_field(field: str) -> bool:
    return field.startswith("fn_")


class AttributeFilter(BaseModel):
    """Выбор в шторке по одной характеристике.

    `f_*` — галочки: `values`, товар подходит, если у него есть любое из них.
    `fn_*` — «от–до»: `min` и/или `max` включительно, в единице характеристики
    (`unit` из `GET /categories/{id}/filters`, размеры — миллиметры).
    """

    model_config = ConfigDict(extra="forbid")

    field: _AttrField
    values: list[_FilterValue] = Field(default_factory=list, max_length=100)
    min: _AttrNumber | None = None
    max: _AttrNumber | None = None

    @model_validator(mode="after")
    def _shape_matches_field(self) -> AttributeFilter:
        if is_numeric_field(self.field):
            if self.values:
                raise ValueError(f"{self.field}: у числового поля — min/max, а не values")
            if self.min is None and self.max is None:
                raise ValueError(f"{self.field}: нужен min или max")
            if self.min is not None and self.max is not None and self.min > self.max:
                raise ValueError(f"{self.field}: min больше max")
        else:
            if self.min is not None or self.max is not None:
                raise ValueError(f"{self.field}: у строкового поля — values, а не min/max")
            if not self.values:
                raise ValueError(f"{self.field}: нужен хотя бы один из values")
        return self


class ProductSearchSort(str, Enum):  # noqa: UP042
    RELEVANCE = "relevance"
    NEWEST = "newest"
    PRICE_ASC = "price_asc"
    PRICE_DESC = "price_desc"


class ProductSearchRequest(BaseModel):
    # Опечатка в имени поля должна быть 422, а не молча выключенным фильтром.
    model_config = ConfigDict(extra="forbid")

    q: str = Field("", max_length=512)
    city_id: _Id | None = None
    category_ids: list[_Id] = Field(default_factory=list, max_length=100)
    category_names: list[_FilterValue] = Field(default_factory=list, max_length=100)
    brands: list[_FilterValue] = Field(default_factory=list, max_length=100)
    min_price: _Price | None = None
    max_price: _Price | None = None
    discount: bool = False
    is_custom: bool | None = None
    # Фильтры по характеристикам: внутри одной — «или», между разными — «и».
    attributes: list[AttributeFilter] = Field(default_factory=list, max_length=MAX_ATTRIBUTE_FILTERS)
    # По каким характеристикам вернуть фасеты для шторки (значения со счётчиками,
    # у `fn_*` ещё min/max в `stats`). Приложение берёт их из списка фильтров
    # категории — тот же `typesense_field`.
    facet_attributes: list[_AttrField] = Field(default_factory=list, max_length=MAX_FACET_ATTRIBUTES)
    sort: ProductSearchSort = ProductSearchSort.RELEVANCE
    facets: bool = True
    page: int = Field(1, ge=1, le=MAX_PAGE)
    per_page: int = Field(20, ge=1, le=MAX_PER_PAGE)

    @model_validator(mode="after")
    def _one_filter_per_attribute(self) -> ProductSearchRequest:
        fields = [a.field for a in self.attributes]
        if len(fields) != len(set(fields)):
            raise ValueError("attributes: одна характеристика — один фильтр")
        return self


class ProductSearchResponse(BaseModel):
    found: int
    page: int
    per_page: int
    # Документы Typesense как есть: {"document": {...}}. Схема документа — это
    # схема коллекции products, дублировать её моделью значит завести второе
    # место, которое забудут обновить при новом поле.
    hits: list[dict[str, Any]]
    facet_counts: list[dict[str, Any]] | None = None
    # Уточнения, которые сервер распознал в запросе и которыми поднял товары
    # (services/product_search/refine.py): `text` — как в запросе (`q` в нижнем
    # регистре), `kind` — attribute | size, `filter` — тот же смысл фильтром
    # `attributes` ({field, values}) или null. Нет уточнений — поля нет.
    refinements: list[dict[str, Any]] | None = None
