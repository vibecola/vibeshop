"""Направления компании в комплектации (миграция 236)."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app.models.procurement import MAX_DB_ID, RequestMatch  # noqa: F401  (реэкспорт)

MAX_ABOUT_LENGTH = 3000
MAX_DIRECTIONS = 20
MAX_TAGS_PER_DIRECTION = 20
MAX_AREA_LENGTH = 200

DirectionKind = Literal["product", "custom", "service"]


def _squash(value: str | None) -> str | None:
    if value is None:
        return None
    flat = " ".join(value.split())
    return flat or None


class DirectionTagInput(BaseModel):
    category_id: int = Field(ge=1, le=MAX_DB_ID)
    label: str = Field(min_length=1, max_length=60)

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        flat = _squash(value)
        if not flat:
            raise ValueError("Пустой тег")
        return flat


class DirectionInput(BaseModel):
    title: str = Field(min_length=1, max_length=80)
    kind: DirectionKind
    quote: str | None = Field(None, max_length=300)
    tags: list[DirectionTagInput] = Field(default_factory=list, max_length=MAX_TAGS_PER_DIRECTION)

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        flat = _squash(value)
        if not flat:
            raise ValueError("Пустое название направления")
        return flat

    @field_validator("quote")
    @classmethod
    def _quote(cls, value: str | None) -> str | None:
        return _squash(value)


class DirectionsSave(BaseModel):
    about_text: str = Field(min_length=1, max_length=MAX_ABOUT_LENGTH)
    service_area: str | None = Field(None, max_length=MAX_AREA_LENGTH)
    delivery_area: str | None = Field(None, max_length=MAX_AREA_LENGTH)
    directions: list[DirectionInput] = Field(max_length=MAX_DIRECTIONS)

    @field_validator("about_text")
    @classmethod
    def _about(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Опишите, чем занимается компания")
        return value.strip()

    @field_validator("service_area", "delivery_area")
    @classmethod
    def _area(cls, value: str | None) -> str | None:
        return _squash(value)


class DirectionsParseRequest(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_ABOUT_LENGTH)

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Опишите, чем занимается компания")
        return value.strip()


class DirectionsPreviewRequest(BaseModel):
    """Набор, который человек видит на экране: счёт пересчитывается после каждой правки."""

    directions: list[DirectionInput] = Field(max_length=MAX_DIRECTIONS)


class DirectionTag(BaseModel):
    category_id: int
    label: str
    # Название категории каталога: подсказка, что именно означают слова компании.
    category_name: str


class Direction(BaseModel):
    title: str
    kind: DirectionKind
    quote: str | None = None
    tags: list[DirectionTag]
    # Опубликованные товары компании в категориях направления: «Есть в каталоге · 12 товаров».
    catalog_products: int


class DirectionsReach(BaseModel):
    # Открытые заявки, которые компания увидит с этим набором, и сколько видит сейчас.
    will_see: int
    sees_now: int


class DirectionsPreview(BaseModel):
    directions: list[Direction]
    reach: DirectionsReach


class DirectionsParseResponse(DirectionsPreview):
    service_area: str | None = None
    delivery_area: str | None = None
    # False — нейросеть не ответила: направлений нет, текст сохранится как есть.
    recognized: bool


class DirectionsResponse(BaseModel):
    about_text: str | None = None
    service_area: str | None = None
    delivery_area: str | None = None
    directions: list[Direction] = Field(default_factory=list)
    updated_at: datetime | None = None

