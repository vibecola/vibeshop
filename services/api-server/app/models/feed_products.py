"""DTO ленты товаров и ключ режима выдачи.

Режим (`scope`) — закрытый список экранов: подборки, листинг категории,
листинг комнаты. Ключ режима вместе с городом лежит в снимке и, значит, в
курсоре: `category:42@city:1`. Движок эту строку не разбирает — для него это
тот же `kind`, что у проектов, — поэтому добавить режим можно не трогая
engine.py и session.py. Грамматику знает только товарный источник.

Город в ключе, а не отдельным полем снимка: снимок и курсор и так несут kind,
а выдача без фильтра города и с ним — это две разные ленты, которые нельзя
продолжать одним курсором. Фильтр «только со скидкой» едет туда же и по той же
причине, меткой перед городом: `category:42@discount@city:1`. Порядок меток
один, иначе у одной ленты было бы два ключа.

Карточка ленты — ровно `ProductResponse` детальной ручки плюс `position`:
у приложения одна модель товара на все экраны, иначе две выдачи одного товара
со временем разойдутся.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from pydantic import BaseModel

from app.models.products import ProductResponse

_CITY_MARK = "@city:"
_DISCOUNT_MARK = "@discount"

# Все три id — int4 в БД. Больше этого asyncpg отвечает DataError, то есть 500;
# тот же потолок в роутере даёт 422, здесь — ValueError для подделанного курсора.
INT32_MAX = 2_147_483_647


class ProductScope(str, Enum):  # noqa: UP042
    RECOMMENDED = "recommended"
    CATEGORY = "category"
    ROOM = "room"


@dataclass(frozen=True)
class ScopeKey:
    scope: ProductScope
    object_id: int | None = None
    city_id: int | None = None
    discount_only: bool = False

    def __post_init__(self) -> None:
        needs_id = self.scope in (ProductScope.CATEGORY, ProductScope.ROOM)
        if needs_id and self.object_id is None:
            raise ValueError(f"Режим {self.scope.value} требует id объекта")
        if not needs_id and self.object_id is not None:
            raise ValueError(f"Режим {self.scope.value} не принимает id объекта")
        if self.object_id is not None and not 0 < self.object_id <= INT32_MAX:
            raise ValueError(f"id объекта должен быть от 1 до {INT32_MAX}")
        if self.city_id is not None and not 0 < self.city_id <= INT32_MAX:
            raise ValueError(f"id города должен быть от 1 до {INT32_MAX}")

    def encode(self) -> str:
        head = self.scope.value if self.object_id is None else f"{self.scope.value}:{self.object_id}"
        if self.discount_only:
            head += _DISCOUNT_MARK
        return head if self.city_id is None else f"{head}{_CITY_MARK}{self.city_id}"

    @classmethod
    def decode(cls, raw: str) -> ScopeKey:
        head, mark, city_raw = raw.partition(_CITY_MARK)
        if mark and not city_raw:
            raise ValueError(f"Некорректный режим ленты: {raw!r}")
        discount_only = head.endswith(_DISCOUNT_MARK)
        if discount_only:
            head = head.removesuffix(_DISCOUNT_MARK)
        scope_raw, _, id_raw = head.partition(":")
        try:
            scope = ProductScope(scope_raw)
            object_id = int(id_raw) if id_raw else None
            city_id = int(city_raw) if city_raw else None
        except ValueError as e:
            raise ValueError(f"Некорректный режим ленты: {raw!r}") from e
        return cls(scope=scope, object_id=object_id, city_id=city_id, discount_only=discount_only)


@dataclass(frozen=True)
class ProductFacts:
    """Факты о товаре, из которых считается заполненность (services/feed/product_quality.py)."""

    description_len: int
    image_count: int
    attribute_count: int
    has_brand: bool
    about_len: int
    equipment_len: int
    warranty_len: int
    # Баллов не даёт (на проде пусто), но выбирает режим текста: заполненное
    # поле скрывает в приложении старое описание.
    extra_info_len: int
    has_price: bool


@dataclass(frozen=True)
class ProductCardRows:
    """Сырые строки страницы: товары в порядке запроса и всё остальное по ключам.

    Варианты сгруппированы по группе товаров, а не по товару: варианты — это
    соседи по группе, и один запрос по списку групп дешевле, чем по списку
    товаров с повторами.
    """

    products: list[dict]
    images: dict[int, list[dict]]
    attributes: dict[int, list[dict]]
    variants_by_group: dict[int, list[dict]]


class FeedProductItem(ProductResponse):
    position: int


class ProductsFeedResponse(BaseModel):
    feed_id: str
    algo: str
    items: list[FeedProductItem]
    next_cursor: str | None = None
