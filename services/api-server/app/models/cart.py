"""Корзина мобильного приложения: актуализация цен и промокод БЛАГО (NEC-612)."""

from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.models.orders import OrderItemCreate


class CartQuoteRequest(BaseModel):
    items: list[OrderItemCreate] = Field(..., min_length=1, max_length=200)
    promo_code: str | None = Field(None, max_length=32)


class CartQuoteItem(BaseModel):
    product_id: int
    quantity: Decimal
    available_quantity: Decimal | None
    price: Decimal | None
    price_before_promo: Decimal | None


class CartQuotePromo(BaseModel):
    code: str
    percent: int
    ends_at: datetime | None


class CartQuoteCompany(BaseModel):
    company_id: int
    promo: CartQuotePromo | None
    items: list[CartQuoteItem]
    # По полной цене, до скидки по коду.
    subtotal: Decimal
    promo_discount: Decimal
    total: Decimal


class AvailablePromo(BaseModel):
    code: str
    company_ids: list[int]


class CartQuoteResponse(BaseModel):
    promo_code: str | None
    promo_applied: bool
    available_promos: list[AvailablePromo]
    companies: list[CartQuoteCompany]
    unavailable: list[int]
    total: Decimal
