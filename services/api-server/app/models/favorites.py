from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel

from app.models.mixins import AbsoluteUrlsMixin


class FavoriteProductItem(AbsoluteUrlsMixin, BaseModel):
    """Товар в списке избранного."""
    id: int
    name: str
    sku: str | None = None
    price: Decimal | None = None
    old_price: Decimal | None = None
    discount_percent: int | None = None
    # Скидка компании (NEC-612): price уже снижена, поля ниже — для плашки.
    price_before_company_discount: Decimal | None = None
    company_discount_percent: int | None = None
    company_discount_ends_at: datetime | None = None
    unit: str = "шт"
    thumbnail_url: str | None = None   # первое изображение товара
    product_group_id: int
    added_at: datetime                    # когда добавлено в избранное


class FavoriteListResponse(BaseModel):
    items: list[FavoriteProductItem]
    total: int
    page: int
    page_size: int
    pages: int
