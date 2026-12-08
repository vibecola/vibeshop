"""Значения только для поиска (NEC-627): то, что вывели мы, а не производитель.

Пишет проход разбора (составные строки, названия, описания) через
`/internal/search-hints`; читает только индексатор Typesense. Смысл и правила —
в migrations/211_product_search_hints.sql.
"""
from __future__ import annotations

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.models.feed_products import INT32_MAX

_Id = Annotated[int, Field(ge=1, le=INT32_MAX)]
# Та же форма, что CHECK в миграции: латиница, цифры, «_:.-».
Origin = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_:.-]{1,64}$")]
_Value = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

MAX_HINTS_PER_REQUEST = 5000


class SearchHint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    product_id: _Id
    attribute_id: _Id
    # В единице нашей характеристики: размеры — миллиметры, «1500», а не «150 см».
    value: _Value


class SearchHintsReplace(BaseModel):
    """Заменить значения прохода `origin` у перечисленных товаров.

    Товары — те, что есть в `items`, плюс `product_ids`: так проход может
    очистить товар, у которого при повторном разборе ничего не нашлось. Значения
    этого прохода у других товаров и значения других проходов не трогаются.
    """

    model_config = ConfigDict(extra="forbid")

    origin: Origin
    items: list[SearchHint] = Field(default_factory=list, max_length=MAX_HINTS_PER_REQUEST)
    product_ids: list[_Id] = Field(default_factory=list, max_length=MAX_HINTS_PER_REQUEST)


class SearchHintsResult(BaseModel):
    written: int
    # Не записано: товара нет или он удалён, характеристики нет, число не разобрать
    # у числовой характеристики.
    skipped: int
    removed: int
    products: int


class SearchHintsOrigin(BaseModel):
    origin: str
    hints: int
    products: int
    last_written_at: str
