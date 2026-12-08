"""Скидка компании — промокод «БЛАГО»: DTO кабинета и админки (NEC-612)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, Field, model_validator

# Колонка int4: id за пределом дал бы 500 из $n::int[], а не 422.
SqlId = Annotated[int, Field(ge=1, le=2**31 - 1)]


class CompanyDiscountSet(BaseModel):
    # Границы проверяет сервис: ответ на ошибку — 400/422 с русским текстом, а
    # не 422 от схемы.
    percent: int
    scope: str
    # Без даты скидка бессрочная: действует, пока компания её не снимет.
    ends_on: date | None = None
    # Акционные товары не берутся — кроме выбранных поштучно.
    exclude_on_sale: bool = False
    # Набор при scope='selected'; при 'all' сервис его отбрасывает.
    category_ids: list[SqlId] = Field(default_factory=list)
    product_ids: list[SqlId] = Field(default_factory=list)

    @model_validator(mode="after")
    def _legacy_regular(self):
        # Старый фронт шлёт «regular» («только без акции»): это охват «все» с
        # флажком — так же миграция 201 перевела хранимые строки.
        if self.scope == "regular":
            self.scope = "all"
            self.exclude_on_sale = True
        return self


class DiscountCategoryRef(BaseModel):
    id: int
    name: str


class DiscountProductRef(BaseModel):
    id: int
    name: str
    sku: str | None = None
    # Своя акция товара: под exclude_on_sale он взят только потому, что выбран явно.
    on_sale: bool = False


class DiscountCategoryOption(BaseModel):
    id: int
    name: str
    parent_id: int | None = None
    # Живые товары компании во всём поддереве категории.
    products_count: int
    # Из них со своей акцией (old_price выше цены): под флажком раздел их не даёт.
    on_sale_count: int = 0


class CompanyDiscountResponse(BaseModel):
    id: int
    percent: int
    scope: str
    exclude_on_sale: bool = False
    # Оба поля null у бессрочной скидки.
    ends_at: datetime | None = None
    # День, который выбрала компания: скидка действует по него включительно.
    ends_on: date | None = None
    created_at: datetime
    ended_at: datetime | None = None
    end_reason: str | None = None
    # Набор заполняется у действующей скидки; в истории — пустой.
    categories: list[DiscountCategoryRef] = Field(default_factory=list)
    products: list[DiscountProductRef] = Field(default_factory=list)


class CurrentCompanyDiscountResponse(BaseModel):
    discount: CompanyDiscountResponse | None = None
    # На сколько товаров скидка распространяется сейчас; 0 без скидки.
    products_affected: int = 0
    # Дерево для выбора: ветки, где у компании есть живые товары, с предками.
    category_options: list[DiscountCategoryOption] = Field(default_factory=list)


class CompanyDiscountHistoryResponse(BaseModel):
    items: list[CompanyDiscountResponse]
    total: int


class AdminDiscountRow(BaseModel):
    company_id: int
    company_name: str
    # Набор (categories/products) в сводке пуст: подробности — на экране компании.
    discount: CompanyDiscountResponse
    categories_count: int
    products_count: int
    created_by_kind: Literal["company", "admin"]
    created_by_user_id: int | None = None
    # Заказы с промокодом за 30 дней и сколько он с них снял.
    orders_30d: int
    promo_discount_30d: Decimal


class AdminDiscountsResponse(BaseModel):
    items: list[AdminDiscountRow]
    total: int
