import re
from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field, field_validator, model_validator


# --- Enums ---
# noqa на UP042: StrEnum меняет str(member) с «AttributeType.COLOR» на «color».
# Значение и так везде берут через .value, но менять поведение базового enum
# каталога ради стиля — не задача этой правки.
class AttributeType(str, Enum):  # noqa: UP042
    COLOR = "color"
    ENUM = "enum"
    NUMBER = "number"
    TEXT = "text"
    # «диммируемый», «влагозащита», «раскладывается». Импорт присылает такое
    # текстом «да» / «есть» / «+», и в фильтре получаются три галочки вместо
    # одного переключателя.
    BOOL = "bool"

# --- Attribute Schemas ---
class AttributeBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    value_type: AttributeType
    unit: str | None = Field(None, max_length=20)
    is_filterable: bool = False
    filter_type: str = Field('checkbox', max_length=50)

class AttributeCreate(AttributeBase):
    @model_validator(mode='after')
    def validate_unit(self) -> 'AttributeCreate':
        if self.unit and self.value_type != AttributeType.NUMBER:
            raise ValueError('unit можно указывать только для числовых атрибутов')
        return self

class AttributeUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    value_type: AttributeType | None = None
    unit: str | None = Field(None, max_length=20)
    is_filterable: bool | None = None
    filter_type: str | None = Field(None, max_length=50)

    @model_validator(mode='after')
    def validate_update(self) -> 'AttributeUpdate':
        if not any([
            self.name,
            self.value_type,
            self.unit,
            self.is_filterable is not None,
            self.filter_type,
        ]):
            raise ValueError('Нужно указать хотя бы одно поле для обновления')
        if self.unit and self.value_type and self.value_type != AttributeType.NUMBER:
            raise ValueError('unit можно указывать только для числовых атрибутов')
        return self

class AttributeResponse(AttributeBase):
    id: int

class FilterableValueResponse(BaseModel):
    id: int
    display_value: str
    color_hex: str | None = None
    numeric_value: Decimal | None = None
    count: int = 0

class FilterableAttributeResponse(BaseModel):
    id: int
    name: str
    value_type: AttributeType
    unit: str | None = None
    filter_type: str
    values: list[FilterableValueResponse] = []

class FilterConfigResponse(BaseModel):
    id: int
    name: str
    value_type: AttributeType
    unit: str | None = None
    filter_type: str
    typesense_field: str

# --- Attribute Value Schemas ---
class AttributeValueBase(BaseModel):
    attribute_id: int
    display_value: str = Field(..., min_length=1, max_length=255)
    color_hex: str | None = Field(None, pattern=r'^#[0-9A-Fa-f]{6}$')
    numeric_value: Decimal | None = Field(None, ge=0)

    @field_validator('color_hex')
    @classmethod
    def validate_color(cls, v):
        if v is not None and not re.match(r'^#[0-9A-Fa-f]{6}$', v):
             raise ValueError('Цвет должен быть в формате #RRGGBB')
        return v

class AttributeValueCreate(AttributeValueBase):
    base_color_id: int | None = None

class AttributeValueUpdate(BaseModel):
    display_value: str | None = Field(None, min_length=1, max_length=255)
    color_hex: str | None = Field(None, pattern=r'^#[0-9A-Fa-f]{6}$')
    numeric_value: Decimal | None = Field(None, ge=0)
    base_color_id: int | None = None
    is_canonical: bool | None = None

class AttributeValueResponse(AttributeValueBase):
    id: int
    base_color_id: int | None = None
    is_canonical: bool = False
    created_at: datetime


class AttributeValueUsage(BaseModel):
    """Значение характеристики вместе с числом товаров, которые им помечены.

    Число — единственный способ отобрать словарь, не читая сотни строк: у
    «Стиля» 578 значений, но верхние 20 покрывают 80% товаров, а 139 стоят у
    одного товара каждое. Экран сортирует по нему, решает человек.
    """
    id: int
    display_value: str
    color_hex: str | None = None
    numeric_value: Decimal | None = None
    is_canonical: bool = False
    product_count: int = 0


# --- Color Palette Schemas ---
class ColorPaletteCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=50)
    hex_code: str = Field(..., pattern=r'^#[0-9A-Fa-f]{6}$')
    sort_order: int = 0


class ColorPaletteUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=50)
    hex_code: str | None = Field(None, pattern=r'^#[0-9A-Fa-f]{6}$')
    sort_order: int | None = None


class ColorPaletteResponse(BaseModel):
    id: int
    name: str
    hex_code: str
    sort_order: int
