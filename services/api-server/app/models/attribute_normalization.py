"""Решения по значениям характеристик и очередь на разбор (NEC-591)."""

from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

DecisionAction = Literal["map", "not_value", "skip", "canonize"]


class Decision(BaseModel):
    """Что сделать с одним значением справочника.

    - `map` — свести к `canonical_value_ids` (значения из канона, можно другой
      характеристики: «Колеруется…» у Цвета → «Колеровка: Да»);
    - `not_value` — это не значение («Любой», «Без покрытия»), у товаров его не будет;
    - `skip` — не уверен, пусть решит человек;
    - `canonize` — само значение становится каноном.
    """

    value_id: int = Field(..., gt=0)
    action: DecisionAction
    canonical_value_ids: list[int] = Field(default_factory=list, max_length=20)


class DecisionResult(BaseModel):
    products: int


class QueueAttribute(BaseModel):
    id: int
    name: str
    kind: str
    unit: str | None = None
    # Можно ли у товара несколько значений: у строки и цвета — да
    # («Назначение: Пол, Стена»), у числа — нет.
    is_multi: bool


class QueueCanonValue(BaseModel):
    id: int
    display_value: str


class QueueExample(BaseModel):
    product_id: int
    name: str
    category: str | None = None


class QueueItem(BaseModel):
    value_id: int
    display_value: str
    product_count: int
    skipped: bool = False
    attribute: QueueAttribute
    canon: list[QueueCanonValue] = Field(default_factory=list)
    examples: list[QueueExample] = Field(default_factory=list)


class MappingOut(BaseModel):
    id: int
    raw_key: str
    action: Literal["map", "not_value", "skip"]
    canonical_value_ids: list[int] = Field(default_factory=list)
    decided_by: Literal["mechanic", "ai", "human"]
    product_count: int = 0
    created_at: datetime


# ── имена характеристик (NEC-590) ───────────────────────────────────────────

NameDecisionAction = Literal["map", "keep", "skip"]


class NameDecision(BaseModel):
    """Что сделать с именем поставщика — характеристикой из очереди имён.

    - `map` — это наша характеристика `target_attribute_id`. Если единицы разные,
      нужен `source_unit` («см» при наших «мм») — множитель посчитается сам — или
      явный `factor`, когда единица незнакомая;
    - `keep` — отдельное свойство, сводить нельзя («Цвет арматуры» — не «Цвет»);
    - `skip` — не уверен, пусть решит человек.
    """

    attribute_id: int = Field(..., gt=0)
    action: NameDecisionAction
    target_attribute_id: int | None = Field(None, gt=0)
    source_unit: str | None = Field(None, max_length=20)
    factor: Decimal | None = Field(None, gt=0)


class NameQueueValue(BaseModel):
    display_value: str
    product_count: int


class NameQueueCategory(BaseModel):
    name: str
    product_count: int


class NameSuggestion(BaseModel):
    """Подсказка механики: имя без единицы совпало с нашей характеристикой.

    Это не решение — «Ширина упаковки, мм» сюда не попадёт, а «Ширина (см)»
    попадёт; подтверждает нейронка или человек.
    """

    target_attribute_id: int
    source_unit: str
    # None — единицы незнакомы друг другу: множитель назовёт тот, кто решает.
    factor: Decimal | None = None


class NameQueueItem(BaseModel):
    attribute_id: int
    name: str
    kind: str
    unit: str | None = None
    product_count: int
    value_count: int
    skipped: bool = False
    values: list[NameQueueValue] = Field(default_factory=list)
    categories: list[NameQueueCategory] = Field(default_factory=list)
    suggestion: NameSuggestion | None = None


class NameCanonAttribute(BaseModel):
    id: int
    name: str
    kind: str
    unit: str | None = None


class NameQueue(BaseModel):
    # Наши характеристики — одни на всю страницу, поэтому отдельно от строк.
    canon: list[NameCanonAttribute] = Field(default_factory=list)
    items: list[NameQueueItem] = Field(default_factory=list)


class NameMappingOut(BaseModel):
    id: int
    raw_name: str
    action: NameDecisionAction
    attribute_id: int | None = None
    attribute_name: str | None = None
    factor: Decimal = Decimal(1)
    source_unit: str | None = None
    decided_by: Literal["mechanic", "ai", "human"]
    product_count: int = 0
    created_at: datetime
