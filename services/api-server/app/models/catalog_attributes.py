"""Спецификация характеристик по категориям: экран админки и выгрузка для нейронки.

Разбор решений — docs/plans/2026-09-08-category-attributes-design.md. Коротко:
характеристику объявляют на любом узле дерева, а обязательный набор листа
считается как свои плюс унаследованные от предков. Товары должны лежать в
листьях, поэтому смысл имеет именно набор листа.
"""

from enum import Enum

from pydantic import BaseModel, Field

from app.models.attributes import AttributeType


# noqa на UP042 — по той же причине, что и у AttributeType в attributes.py:
# эти два перечисления обязаны вести себя одинаково.
class AttributeKind(str, Enum):  # noqa: UP042
    """Как приложение рисует характеристику. Четыре вида, и больше не нужно."""

    NUMBER = "number"    # ползунок «от и до», обязателен unit
    ENUM = "enum"        # галочки по списку значений
    COLOR = "color"      # те же галочки, но кружками
    BOOL = "bool"        # один переключатель
    TEXT = "text"        # в фильтры не идёт вовсе


def kind_of(value_type: str) -> AttributeKind:
    """Вид характеристики по её value_type.

    `text` остаётся в справочнике для инструкций по монтажу и уходу: именно эти
    длинные значения ломали полнотекстовый поиск (docs/typesense-search-qa.md),
    и в фильтры они не идут.
    """
    try:
        return AttributeKind(value_type)
    except ValueError:
        return AttributeKind.TEXT


# Какой фильтр получает характеристика каждого типа. Та же таблица на экране —
# FILTER_TYPE_BY_KIND в frontend-next/src/lib/catalog-attributes.ts повторяет
# её для number/enum/color/bool; text здесь нет, потому что смена типа на text
# фильтр не трогает вовсе (там же text отображён как checkbox — это подпись
# для существующего фильтра, а не то, что смена типа его ставит).
FILTER_TYPE_BY_VALUE_TYPE: dict[AttributeType, str] = {
    AttributeType.NUMBER: "range",
    AttributeType.ENUM: "checkbox",
    AttributeType.COLOR: "color",
    AttributeType.BOOL: "toggle",
}


# --- Экран админки ---

class CategoryAttributeBinding(BaseModel):
    """Одна строка набора категории."""

    attribute_id: int = Field(..., gt=0)
    # Всё, что внесено в набор, и есть требование: экран поле не шлёт.
    is_required: bool = True
    sort_order: int = 0


class CategoryAttributesPut(BaseModel):
    """Набор категории целиком.

    Набор — одно решение, а не N кликов: сохранять его по одной связке значит
    оставлять категорию в наполовину применённом состоянии, если половина
    запросов не долетела.
    """

    attributes: list[CategoryAttributeBinding] = Field(default_factory=list, max_length=60)


class CategoryAttributeNode(BaseModel):
    """Характеристика, объявленная на конкретном узле."""

    attribute_id: int
    name: str
    value_type: AttributeType
    kind: AttributeKind
    unit: str | None = None
    filter_type: str
    is_required: bool
    sort_order: int
    values_total: int = 0
    values_canonical: int = 0
    # Написаний, ждущих решения: не канон, а у живых товаров есть. Словарь общий
    # на каталог, поэтому и число общее — то, что откроется на вкладке очереди.
    values_pending: int = 0
    # Сколько товаров ЭТОЙ категории имеют хоть одно значение характеристики.
    # Долю считает экран: у категории без товаров она не «ноль процентов», а
    # неизвестна, и `0%` в самом заметном месте экрана был бы враньём.
    filled_count: int = 0


class CatalogCategoryNode(BaseModel):
    """Узел дерева со своим набором.

    Унаследованное здесь не дублируется: экран получает плоский список узлов и
    поднимается по `parent_id` сам. Отдавать предков внутри каждого потомка
    значило бы слать одно и то же по двести раз и завести вторую правду о том,
    что откуда пришло.
    """

    id: int
    name: str
    parent_id: int | None = None
    depth: int
    is_leaf: bool
    is_verified: bool
    product_count: int = 0
    attributes: list[CategoryAttributeNode] = Field(default_factory=list)
    # Товаров узла с хоть одним значением — по каждой характеристике, что у них
    # есть, а не только по своему набору: унаследованная от группы строка
    # должна показать заполненность у товаров листа.
    filled: dict[int, int] = Field(default_factory=dict)


class DictionaryAttribute(BaseModel):
    """Запись справочника с числом товаров, у которых есть её значение.

    Подсказка «встречается в товарах» на экране: «Цвет изделия — 3020 товаров»
    рядом с «Цветом» не даёт завести третий цвет по незнанию о первых двух.
    """

    id: int
    name: str
    value_type: AttributeType
    kind: AttributeKind
    unit: str | None = None
    product_count: int = 0


class CatalogAttributesTree(BaseModel):
    categories: list[CatalogCategoryNode] = Field(default_factory=list)
    # Весь справочник: подбор на экране ищет по нему без запроса на каждую букву.
    dictionary: list[DictionaryAttribute] = Field(default_factory=list)


# --- Выгрузка для нейронки (NEC-430) ---

class CatalogSpecAttribute(BaseModel):
    name: str
    kind: AttributeKind
    unit: str | None = None
    required: bool
    # Только для enum и color. Пусто значит «словарь ещё не написан»: нейронке
    # придётся отвечать свободно, и это видно по самой выгрузке.
    values: list[str] = Field(default_factory=list)


class CatalogSpecCategory(BaseModel):
    id: int
    name: str
    path: list[str] = Field(default_factory=list)
    attributes: list[CatalogSpecAttribute] = Field(default_factory=list)


class CatalogSpec(BaseModel):
    categories: list[CatalogSpecCategory] = Field(default_factory=list)
