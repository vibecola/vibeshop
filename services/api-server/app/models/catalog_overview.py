"""Обзор каталога в админке и балл заполненности товара.

Поля `| None` — это «посчитать нельзя», а не ноль: у ветки без оценённых
товаров среднего балла нет, у компании без цен нет медианы. Экран печатает
на этом месте прочерк, и подставить сюда 0 значит соврать на видном месте.
"""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class OverviewCategory(BaseModel):
    id: int
    name: str
    path: str


class QualityGaps(BaseModel):
    no_description: int
    few_images: int
    no_attributes: int
    no_brand: int
    no_price: int


class OverviewQuality(BaseModel):
    average: float | None
    gaps: QualityGaps


class Attention(BaseModel):
    impressions: int
    views: int
    cart: int


class CompanyShare(BaseModel):
    company_id: int
    name: str
    products: int
    rated_products: int
    quality_average: float | None
    price_min: float | None
    price_median: float | None
    price_max: float | None
    impressions_30d: int
    views_30d: int
    cart_30d: int


class CatalogOverviewResponse(BaseModel):
    category: OverviewCategory | None
    total_products: int
    rated_products: int
    quality: OverviewQuality
    attention_30d: Attention
    companies: list[CompanyShare]


class QualityPart(BaseModel):
    key: str
    points: float
    max: float


class ProductQualityCategory(BaseModel):
    id: int
    name: str
    average: float | None
    rated_products: int


class ProductQualityFacts(BaseModel):
    """Из чего балл считается прямо сейчас: те же факты, что берёт формула."""

    image_count: int
    attribute_count: int
    has_brand: bool
    has_price: bool
    # Какой текст видит покупатель: `blocks` — новые блоки, `description` — старое описание.
    text_source: Literal["blocks", "description"]
    description_len: int
    about_len: int
    equipment_len: int
    warranty_len: int
    extra_info_len: int


class ProductQualityCurrent(BaseModel):
    """Балл по карточке, какой она лежит в базе сейчас, текущей версией формулы.

    Сохранённый балл пишется после правки и раз в сутки, поэтому может отстать.
    Лента берёт сохранённый; этот нужен, чтобы расхождение было видно глазами.
    """

    score: float
    version: int
    breakdown: list[QualityPart]
    facts: ProductQualityFacts


class ProductQualityResponse(BaseModel):
    score: float | None
    updated_at: datetime | None
    # Версия формулы сохранённого балла; у неоценённого товара null.
    version: int | None
    breakdown: list[QualityPart]
    category: ProductQualityCategory | None
    current: ProductQualityCurrent
